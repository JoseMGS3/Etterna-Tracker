"""6O.8.1/2: isolated native calculation service for development desktop.

No production caller is migrated. Only an explicitly pinned local executable
may run. The service accepts exact native rows or an explicitly selected
candidate normalization; no legacy conversion or automatic fallback.
"""
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import subprocess

from .native_mina_audit import DEFAULT_ENGINE,SCHEMA,request,verify_info
from .native_mina_export import digest,serialize_native
from .native_mina_normalizer import normalize,POLICY,MAX_BYTES
from .native_mina_normalizer_audit import geometry,ordinal
from .native_mina_perf import EngineCache,APP_ID,MAX_ENTRIES,MAX_PAYLOAD,MAX_COMMAND_BYTES,MAX_BATCH_BYTES,encode,validate
from tracker.incremental_store import file_hash
from tracker.desktop_charts import LibraryResolver
from tracker.replay_geometry import osu_lifts_disabled

ENGINE_MODE="native527"
CACHE_DIR="native-mina-527-v1"
CACHE_NAME="engine-results.sqlite3"
MAX_ENGINE_BYTES=256*1024*1024
MAX_COMMANDS=8
MAX_SIBLINGS=64
MAX_SIBLING_BYTES=128*1024*1024

def engine_identity(engine):
    p=Path(engine).resolve(strict=True)
    if not p.is_file() or not 0<p.stat().st_size<=MAX_ENGINE_BYTES:raise ValueError("Invalid native executable")
    return p,file_hash(p)

def configured_engine():
    # Not a webview-supplied path. Packaging is a separate 6O.8.7 gate.
    target=DEFAULT_ENGINE.parent.resolve()
    p=DEFAULT_ENGINE.resolve(strict=True)
    if not p.is_relative_to(target) or p.name!=DEFAULT_ENGINE.name:raise ValueError("Native executable escaped expected location")
    return p

def cache_path(db,config,*,create=False):
    parent=Path(db).resolve().parent
    folder=parent/CACHE_DIR
    protected=[Path(config[k]).resolve() for k in ("root","upstream") if config.get(k)]
    if any(folder.is_relative_to(p) for p in protected):raise ValueError("Native cache must be outside protected installations")
    if folder.is_symlink() or (folder.exists() and (not folder.is_dir() or folder.resolve()!=folder)):
        raise ValueError("Invalid native cache directory")
    if create:folder.mkdir(exist_ok=True)
    path=folder/CACHE_NAME
    if path.is_symlink() or (path.exists() and not path.is_file()):raise ValueError("Invalid native cache path")
    if path.resolve() in {Path(p).resolve() for p in [db,*[config[k] for k in ("index","state") if config.get(k)]]}:
        raise ValueError("Native cache overlaps existing database")
    if path.exists() and path.stat().st_nlink!=1:raise ValueError("Native cache must not be hard linked")
    for suffix in (".lock","-wal","-shm","-journal"):
        side=Path(str(path)+suffix)
        if side.is_symlink() or (side.exists() and (not side.is_file() or side.stat().st_nlink!=1)):
            raise ValueError("Invalid native cache sidecar")
    return path

def status(db,config,*,engine=None):
    info={"selected":config.get("mina_engine","legacy"),"effective_production_engine":"legacy",
          "experimental":True,"production_enabled":False,"available":False,"trusted":False,
          "engine_path":str(DEFAULT_ENGINE),"engine_sha256":None,"pinned_sha256":config.get("mina527_sha256",""),
          "cache_enabled":config.get("mina527_cache",True),"cache_max_entries":MAX_ENTRIES,
          "cache_max_payload_bytes":MAX_PAYLOAD,"cache_file_bytes":0,"protocol":SCHEMA,"normalizer":POLICY}
    try:
        p,sha=engine_identity(engine if engine is not None else configured_engine())
        info.update(available=True,engine_path=str(p),engine_sha256=sha,trusted=sha==info["pinned_sha256"])
    except (OSError,ValueError) as exc:info["engine_error"]=str(exc)
    try:
        path=cache_path(db,config)
        info.update(cache_path=str(path),cache_file_bytes=path.stat().st_size if path.exists() else 0)
    except (OSError,ValueError) as exc:info["cache_error"]=str(exc)
    return info

def scalar(value,lo,hi):
    return type(value) in (int,float) and math.isfinite(value) and lo<=value<=hi

def commands_for(rows,specs):
    if not isinstance(rows,(list,tuple)) or not 1<=len(rows)<=250000:raise ValueError("Invalid native row count")
    clean=[];last=-1.
    for row in rows:
        if not isinstance(row,(list,tuple)) or len(row)!=2:raise ValueError("Invalid native row")
        mask,t=row
        if type(mask) is not int or not 1<=mask<=15 or not scalar(t,0,3600) or t<last:
            raise ValueError("Invalid native row mask or timing")
        last=t;clean.append([mask,t])
    if not isinstance(specs,(list,tuple)) or not 1<=len(specs)<=MAX_COMMANDS:raise ValueError("Invalid native batch size")
    commands=[];total=0
    for spec in specs:
        if not isinstance(spec,dict):raise ValueError("Invalid native request")
        mode=spec.get("command")
        if mode=="msd" and set(spec)=={"command","rates"}:
            values=spec["rates"]
            if not isinstance(values,list) or not 1<=len(values)<=64 or any(not scalar(v,.7,2.) for v in values):raise ValueError("Invalid MSD rates")
        elif mode=="ssr" and set(spec)=={"command","rate","goals"}:
            values=spec["goals"]
            if not scalar(spec["rate"],.7,2.) or not isinstance(values,list) or not 1<=len(values)<=64 or any(not scalar(v,1e-8,1.) for v in values):raise ValueError("Invalid SSR rate or goals")
        else:raise ValueError("Unsupported native request")
        cmd=dict(spec,rows=clean);n=len(encode(cmd))+1
        if n>MAX_COMMAND_BYTES or total+n>MAX_BATCH_BYTES:raise ValueError("Native batch exceeds byte budget")
        total+=n;commands.append(cmd)
    return commands

def hidden_transport(engine,commands,timeout=180):
    raw="".join(json.dumps(c,separators=(",",":"),allow_nan=False)+"\n" for c in commands)
    flags={"creationflags":0x08000000} if os.name=="nt" else {}
    try:
        r=subprocess.run([str(engine)],input=raw,text=True,encoding="utf-8",capture_output=True,timeout=timeout,check=True,**flags)
    except subprocess.SubprocessError as exc:raise ValueError("Native engine failed or timed out") from exc
    answers=[json.loads(line) for line in r.stdout.splitlines()]
    if len(answers)!=len(commands):raise ValueError("Incomplete native engine response")
    return answers

class NativeMinaService:
    def __init__(self,db,config,*,engine=None,transport=hidden_transport,timeout=180,evict=False):
        self.db=Path(db);self.config=dict(config);self.engine_override=engine
        self.transport=transport;self.timeout=timeout;self.evict=evict;self.stack=None;self.backend=None
    def __enter__(self):
        if self.config.get("mina_engine")!=ENGINE_MODE:raise ValueError("MinaCalc 527 is not selected")
        self.engine,self.sha=engine_identity(self.engine_override if self.engine_override is not None else configured_engine())
        if self.config.get("mina527_sha256")!=self.sha:raise ValueError("Native engine SHA-256 is not explicitly pinned or has changed")
        from tracker.desktop_runtime import exclusive
        self.stack=ExitStack()
        try:
            path=cache_path(self.db,self.config,create=True)
            self.stack.enter_context(exclusive(str(path)+".lock"))
            # Recheck after acquiring the lock.
            path=cache_path(self.db,self.config)
            if self.config.get("mina527_cache",True):
                self.backend=self.stack.enter_context(EngineCache(path,self.engine,create=not path.exists(),
                    transport=self._transport,evict=self.evict))
            return self
        except BaseException:
            self.stack.close();self.stack=None;raise
    def __exit__(self,*exc):
        if self.stack is not None:self.stack.close();self.stack=None
    def _check(self):
        if self.stack is None:raise ValueError("Open native service before calculating")
        if file_hash(self.engine)!=self.sha:raise ValueError("Native executable changed")
    def _transport(self,engine,commands,timeout=180):
        self._check()
        answers=self.transport(engine,commands,timeout=min(timeout,self.timeout))
        self._check()
        return answers
    def calculate_rows(self,rows,specs):
        """Caller owns native row identity. Outputs are not a parity claim."""
        self._check();commands=commands_for(rows,specs)
        before=self.backend.summary() if self.backend is not None else None
        if self.backend is not None:
            info,*answers=self.backend.request(self.engine,[{"command":"info"}]+commands)
        else:
            info,*answers=self._transport(self.engine,[{"command":"info"}]+commands)
        verify_info(info)
        if len(answers)!=len(commands):raise ValueError("Incomplete native batch")
        for c,a in zip(commands,answers):validate(c,a)
        self._check()
        after=self.backend.summary() if self.backend is not None else None
        stats={k:after[k]-before[k] for k in ("requests","hits","misses","processes")} if after is not None else None
        return {"engine":"native527","engine_sha256":self.sha,"info":info,"policy":POLICY,
                "experimental":True,"production_enabled":False,"native_parity_proven":False,
                "rows_sha256":digest(encode(commands[0]["rows"])),"row_count":len(rows),"results":answers,
                "cache":stats,"cache_state":after}
    def calculate_chart(self,root,source,variant_key,specs,*,timing,native_raw=None):
        """Exact current file/ordinal, explicit timing, optional external
        reference rows. Never promote unsupported variants automatically.
        """
        if timing not in ("simfile","emulated_cache"):raise ValueError("Explicit supported timing representation required")
        root=Path(root).resolve(strict=True);path=LibraryResolver(root).source(source)
        if path is None or path.suffix.lower() not in (".sm",".ssc",".osu"):raise ValueError("Source outside installed Songs or unsupported format")
        if path.stat().st_size>MAX_BYTES:raise ValueError("Simfile too large")
        sha=file_hash(path);index=ordinal({"variant_key":variant_key,"source_sha256":sha})
        def snapshot():
            # The OSU loader can depend on sibling timing and preference.
            if path.suffix.lower()!=".osu":return {str(path):file_hash(path)}
            if not osu_lifts_disabled(root):raise ValueError("Native candidate requires LiftsOnOsuHolds disabled")
            siblings=sorted(p for p in path.parent.iterdir() if p.suffix.lower() in (".osu",".sm",".ssc") and p.is_file())
            if len(siblings)>MAX_SIBLINGS or any(p.is_symlink() or p.stat().st_size>MAX_BYTES for p in siblings) or sum(p.stat().st_size for p in siblings)>MAX_SIBLING_BYTES:
                raise ValueError("Unsupported or excessive sibling timing sources")
            return {str(p):file_hash(p) for p in siblings}
        inputs=snapshot()
        if inputs.get(str(path))!=sha:raise ValueError("Source changed before normalization")
        n=normalize(path,index,emulate_cache=timing=="emulated_cache",use_lifts=False)
        evidence="candidate_only"
        if native_raw is not None:
            if not geometry(native_raw,n["raw_rows"])["absolute_times_exact"] or serialize_native(native_raw)!=n["rows"]:
                raise ValueError("Reference geometry differs")
            evidence="matches_supplied_reference_rows"
        if snapshot()!=inputs:raise ValueError("Source timing dependencies changed")
        result=self.calculate_rows(n["rows"],specs)
        if snapshot()!=inputs:raise ValueError("Source timing dependencies changed during calculation")
        return dict(result,variant_key=variant_key,source_sha256=sha,timing=timing,source_evidence=evidence,
                    timing_dependencies_sha256=digest(encode(inputs)))

def clear_cache(db,config):
    """Explicit maintenance of this cache only. Never adopt/delete an
    unrelated database, nor silently discard a corrupt cache."""
    from tracker.desktop_runtime import exclusive
    path=cache_path(db,config)
    if not path.exists():return {"cleared":True,"entries_removed":0}
    with exclusive(str(path)+".lock"):
        path=cache_path(db,config)
        from contextlib import closing
        with closing(sqlite3.connect(path.resolve(strict=True).as_uri()+"?mode=rw",uri=True,timeout=5)) as con:
            if (con.execute("PRAGMA application_id").fetchone()[0]!=APP_ID or
                con.execute("PRAGMA user_version").fetchone()[0]!=1 or
                con.execute("PRAGMA quick_check").fetchone()[0]!="ok" or
                {x[0] for x in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}!={"results"}):
                raise ValueError("Not a healthy dedicated native cache; inspect manually")
            with con:
                n=con.execute("SELECT count(*) FROM results").fetchone()[0]
                con.execute("DELETE FROM results")
            con.execute("VACUUM")
            return {"cleared":True,"entries_removed":n}

def probe(db,config,*,engine=None,transport=hidden_transport):
    # Fixed synthetic input only. No user-controlled command or executable.
    rows=[[1<<(i%4),i*.09] for i in range(400)]
    specs=[{"command":"msd","rates":[.7,1.,2.]},{"command":"ssr","rate":1.,"goals":[.93,.965,.98]}]
    with NativeMinaService(db,config,engine=engine,transport=transport,timeout=10) as service:
        result=service.calculate_rows(rows,specs)
        msd,ssr=result["results"]
        if ssr["rows"][1]["values"]!=ssr["rows"][2]["values"] or ssr["rows"][0]["values"]["Overall"]<=0:
            raise ValueError("Native synthetic probe failed")
        return dict(result,kind="synthetic_connection_probe",passed=True)
