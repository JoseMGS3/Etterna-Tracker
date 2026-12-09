"""6O.7 isolated, bounded engine-result cache and prepared rating pools.

No normalizer/profile/production DB caching. Exact serialized inputs are
the cache identity; verify source geometry before calling this layer.
"""
from bisect import bisect_left,bisect_right,insort
from functools import lru_cache
from collections import Counter,OrderedDict,defaultdict
import json
import math
import platform
import sqlite3
import sys
import time
from pathlib import Path

if __package__:
    from .native_mina_export import digest,f32,request,verify_info,numbers,SCHEMA
    from .native_mina_normalizer import POLICY,add,sub,mul,div
    from .native_mina_rating import AXES,aggregate_skill
else:
    from native_mina_export import digest,f32,request,verify_info,numbers,SCHEMA
    from native_mina_normalizer import POLICY,add,sub,mul,div
    from native_mina_rating import AXES,aggregate_skill

CACHE_POLICY="native-527-exact-command-cache-v1"
APP_ID=0x4d353237
MAX_ENTRIES=10000
MAX_PAYLOAD=64*1024*1024
MAX_BATCH_BYTES=32*1024*1024
MAX_COMMAND_BYTES=16*1024*1024-1

def encode(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")

def validate(command,answer):
    mode=command["command"]
    if mode=="info":verify_info(answer);return
    if (mode not in ("ssr","msd") or answer.get("schema")!=SCHEMA
        or answer.get("calc_version")!=527 or answer.get("mode")!=mode or "error" in answer):
        raise ValueError("Invalid cached/native engine response")
    args=command["goals" if mode=="ssr" else "rates"]
    if not 1<=len(args)<=64 or len(answer.get("rows",[]))!=len(args):raise ValueError("Unexpected response length")
    if mode=="ssr" and answer.get("rate")!=f32(command["rate"]):raise ValueError("SSR rate echo differs")
    for arg,row in zip(args,answer["rows"]):
        numbers(row["values"])
        if mode=="ssr":
            if row["goal"]!=f32(arg) or row["effective_goal"]!=min(f32(arg),f32(.965)):raise ValueError("SSR goal echo differs")
            v=row["grind_scaler"]
            if type(v) not in (float,int) or not math.isfinite(v) or v<0:raise ValueError("Invalid grind scaler")
        elif row["rate"]!=f32(arg):raise ValueError("MSD rate echo differs")

class EngineCache:
    """Dedicated local database, no arbitrary DB adoption or silent fallback.

    A hash is an integrity check, not authentication against malicious local
    edits. Only validated responses from this executable are written.
    """
    def __init__(self,path,engine,*,create=False,batch_size=8,transport=request,evict=False):
        self.path=Path(path);self.engine=Path(engine).resolve(strict=True)
        self.engine_hash=digest(self.engine.read_bytes())
        self.namespace=digest(encode({"cache":CACHE_POLICY,"normalizer":POLICY,"schema":SCHEMA,
            "engine":self.engine_hash,"path":str(self.engine),"host":platform.node(),
            "os":platform.platform(),"machine":platform.machine(),"processor":platform.processor(),
            "python":sys.version,"byteorder":sys.byteorder}))
        if not 1<=batch_size<=8:raise ValueError("Invalid batch size")
        self.batch_size=batch_size;self.transport=transport;self.evict=evict
        self.stats=Counter();self.info=None
        if create:
            with self.path.open("xb"):pass
        self.db=sqlite3.connect(self.path.resolve(strict=True).as_uri()+"?mode=rw",uri=True)
        try:
            if create:
                self.db.execute(f"PRAGMA application_id={APP_ID}")
                self.db.execute("PRAGMA user_version=1")
                self.db.execute("CREATE TABLE results (key TEXT PRIMARY KEY, payload BLOB NOT NULL, checksum TEXT NOT NULL)")
                self.db.commit()
            if (self.db.execute("PRAGMA application_id").fetchone()[0]!=APP_ID or
                self.db.execute("PRAGMA user_version").fetchone()[0]!=1 or
                self.db.execute("PRAGMA quick_check").fetchone()[0]!="ok"):raise ValueError("Not a valid 6O.7 cache")
            n,size=self.db.execute("SELECT count(*),coalesce(sum(length(payload)),0) FROM results").fetchone()
            if n>MAX_ENTRIES or size>MAX_PAYLOAD:raise ValueError("Cache exceeds bounds")
        except BaseException:
            self.db.close();raise

    def __enter__(self):return self
    def __exit__(self,*exc):self.db.close()

    def check_engine(self):
        if digest(self.engine.read_bytes())!=self.engine_hash:raise ValueError("Engine changed during benchmark")

    def launch(self,commands):
        self.check_engine();start=time.perf_counter()
        self.stats["processes"]+=1
        self.stats["engine_commands"]+=len(commands)
        try:answers=self.transport(self.engine,commands,timeout=180)
        finally:self.stats["engine_seconds"]+=time.perf_counter()-start
        self.check_engine()
        if len(answers)!=len(commands):raise ValueError("Incomplete engine batch")
        for c,a in zip(commands,answers):validate(c,a)
        if commands[0]["command"]=="info":
            if self.info is not None and self.info!=answers[0]:raise ValueError("Engine configuration changed")
            self.info=answers[0]
        return answers

    def request(self,engine,commands):
        if Path(engine).resolve(strict=True)!=self.engine or not commands or commands[0]!={"command":"info"}:
            raise ValueError("Unexpected engine or missing info command")
        self.check_engine()
        out=[None]*len(commands);pending={};lengths={}
        for i,c in enumerate(commands[1:],1):
            if c["command"] not in ("ssr","msd"):raise ValueError("Unsupported cache command")
            raw=encode(c)
            if len(raw)>MAX_COMMAND_BYTES:raise ValueError("Command too large")
            key=digest(self.namespace.encode()+b":"+raw)
            self.stats["requests"]+=1
            hit=self.db.execute("SELECT payload,checksum FROM results WHERE key=?",(key,)).fetchone()
            if hit is not None:
                payload,checksum=hit
                if digest(payload)!=checksum:raise ValueError("Cache checksum mismatch")
                answer=json.loads(payload);validate(c,answer);out[i]=answer
                self.stats["hits"]+=1
            elif key in pending:
                pending[key][1].append(i);self.stats["coalesced"]+=1
            else:
                pending[key]=(c,[i]);lengths[key]=len(raw)+1;self.stats["misses"]+=1
        chunk=[];size=0
        def flush():
            nonlocal chunk,size
            if not chunk:return
            answers=self.launch([{"command":"info"}]+[pending[k][0] for k in chunk])[1:]
            items=[]
            for k,a in zip(chunk,answers):
                payload=encode(a);items.append((k,payload,digest(payload)))
                for i in pending[k][1]:out[i]=a
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                n,b=self.db.execute("SELECT count(*),coalesce(sum(length(payload)),0) FROM results").fetchone()
                added=sum(len(x[1]) for x in items)
                if len(items)>MAX_ENTRIES or added>MAX_PAYLOAD:raise ValueError("Native batch exceeds cache capacity")
                while n+len(items)>MAX_ENTRIES or b+added>MAX_PAYLOAD:
                    if not self.evict:raise ValueError("Cache capacity exceeded")
                    # FIFO by insertion rowid. Only disposable exact-command
                    # outputs; library chart results live in a different DB.
                    victims=self.db.execute("SELECT rowid,length(payload) FROM results ORDER BY rowid LIMIT 128").fetchall()
                    if not victims:raise ValueError("Cannot retain native cache batch")
                    for rowid,length in victims:
                        if n+len(items)<=MAX_ENTRIES and b+added<=MAX_PAYLOAD:break
                        self.db.execute("DELETE FROM results WHERE rowid=?",(rowid,))
                        n-=1;b-=length;self.stats["evictions"]+=1
                for k,p,h in items:
                    prior=self.db.execute("SELECT payload,checksum FROM results WHERE key=?",(k,)).fetchone()
                    if prior is not None and prior!=(p,h):raise ValueError("Concurrent cache result mismatch")
                    self.db.execute("INSERT OR IGNORE INTO results VALUES (?,?,?)",(k,p,h))
            chunk=[];size=0
        for key in pending:
            if chunk and (len(chunk)>=self.batch_size or size+lengths[key]>MAX_BATCH_BYTES):flush()
            chunk.append(key);size+=lengths[key]
        flush()
        if self.info is None:self.launch([{"command":"info"}])
        self.check_engine()
        out[0]=dict(self.info)
        if any(a is None for a in out):raise ValueError("Incomplete cache batch")
        return out

    def summary(self):
        n,b=self.db.execute("SELECT count(*),coalesce(sum(length(payload)),0) FROM results").fetchone()
        return {**{k:self.stats[k] for k in ("requests","hits","misses","coalesced","processes","engine_commands","engine_seconds")},
                "entries":n,"payload_bytes":b,"file_bytes":self.path.stat().st_size}

def _rating_term(value,rating):
    den=math.erfc(.1*sub(value,rating))
    return max(0.,2./den-2.) if den else math.inf


def _aggregate_prepared(vector,term):
    """Same search and ordered double addition as aggregate_skill.

    PreparedGain owns sorted Float32 tuples. Skip only the prefix that
    the reference would skip, and reuse exact individual summands.
    Never group equal terms or replace sequential addition with fsum.
    """
    if any(not 0<=v<=100 for v in vector):
        raise ValueError("Rating input outside bounded native range")
    rating=0.;resolution=f32(10.24)
    for _ in range(11):
        for step in range(100000):
            rating=add(rating,resolution)
            total=0.
            for v in vector[bisect_right(vector,rating):]:
                total+=term(v,rating)
            if math.pow(2.,rating*.1)>=total:break
        else:raise ValueError("Rating search did not converge")
        rating=sub(rating,resolution);resolution=div(resolution,2.)
    return min(100.,max(0.,mul(add(rating,mul(resolution,2.)),f32(1.05))))


class PreparedGain:
    """Snapshot-scoped exact rating optimization. No persisted player data."""
    def __init__(self,scores,variants):
        self.groups=defaultdict(list)
        for s in scores:
            if s["score_key"]=="~native-hypothetical":raise ValueError("Synthetic score key collision")
            self.groups[s["chart_key"]].append(s)
        if not variants or sum(sum(map(len,v.values())) for v in variants)*len(AXES)>2_000_000:
            raise ValueError("Prepared rating pool exceeds bounds")
        self.variants=variants;self.vectors=[];self.memo=OrderedDict();self.memo_values=0
        self.stats=Counter()
        self._term=lru_cache(maxsize=32768)(_rating_term)
        for v in variants:
            pool=[s for group in v.values() for s in group]
            self.vectors.append({k:tuple(sorted(f32(s["values"][k]) for s in pool)) for k in AXES})
        self.before=self._invariant([self._ratings(v) for v in self.vectors])

    @staticmethod
    def _invariant(values):
        if any(v!=values[0] for v in values[1:]):raise NotImplementedError("Rating depends on ambiguous score selection")
        return values[0]

    def _axis(self,vector):
        if vector in self.memo:
            self.stats["axis_hits"]+=1;self.memo.move_to_end(vector);return self.memo[vector]
        self.stats["axis_calculations"]+=1
        start=time.perf_counter()
        value=_aggregate_prepared(vector,self._term)
        self.stats["axis_seconds"]+=time.perf_counter()-start
        if len(vector)<=500000:
            while self.memo and (self.memo_values+len(vector)>500000 or len(self.memo)>=256):
                old,_=self.memo.popitem(last=False);self.memo_values-=len(old)
            self.memo[vector]=value;self.memo_values+=len(vector)
        return value

    def metrics(self):
        cache=self._term.cache_info()
        return {**self.stats,"term_hits":cache.hits,"term_misses":cache.misses,
                "term_entries":cache.currsize,"axis_memo_entries":len(self.memo)}

    def _ratings(self,vectors):
        v={k:self._axis(vectors[k]) for k in AXES}
        total=0.
        for k in AXES:total=add(total,v[k])
        v["Overall"]=div(total,len(AXES));return v

    def after(self,key,replacement):
        out=[]
        for variant,vectors in zip(self.variants,self.vectors):
            new={}
            for k in AXES:
                remove=Counter(f32(s["values"][k]) for s in variant.get(key,[]))
                insert=Counter(f32(s["values"][k]) for s in replacement)
                if remove==insert:new[k]=vectors[k];continue
                values=list(vectors[k])
                for x in (remove-insert).elements():
                    i=bisect_left(values,x)
                    if i==len(values) or values[i]!=x:raise ValueError("Prepared contribution missing")
                    values.pop(i)
                for x in (insert-remove).elements():insort(values,x)
                new[k]=tuple(values)
            out.append(self._ratings(new))
        return self._invariant(out)
