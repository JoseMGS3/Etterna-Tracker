"""Independent, resumable chart analysis. No player credit or score writes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, ExitStack
import json
import math
from pathlib import Path
import queue
import sqlite3
import threading
import time

from .desktop_charts import LibraryResolver,local_simfile,page_args
from .desktop_api import cache_metadata,msd_at_rate,readonly
from .charts import build_index,normalize
from .dan import DanEngine,CachedDanEngine,DanStateCache,classify_one,cacheable_verdict,VERSION,OD_POLICY,UPSTREAM_REV
from .replay_judge import ReplayJudge,CachedReplayJudge
from .state import digest,file_digest,chart_namespace
from .ssr import SKILLSETS

APP=0x45544c41
DEFAULT={"skill":"Overall","min_msd":25,"max_msd":30,"min_rate":80,"max_rate":150,"step":5,"sample_limit":0}
def options(a):
    if not isinstance(a,dict) or set(a)-set(DEFAULT):raise ValueError("Invalid library options")
    c=dict(DEFAULT,**a)
    if c["skill"] not in SKILLSETS:raise ValueError("Invalid skillset")
    if any(type(c[k]) not in (int,float) or not math.isfinite(c[k]) or not 0<=c[k]<=1000 for k in ("min_msd","max_msd")) or c["min_msd"]>c["max_msd"]:raise ValueError("Invalid MSD range")
    if any(type(c[k]) is not int for k in ("min_rate","max_rate","step")) or not 70<=c["min_rate"]<=c["max_rate"]<=200 or c["step"] not in (5,10,25) or c["min_rate"]%5 or c["max_rate"]%5 or (c["max_rate"]-c["min_rate"])%c["step"]:raise ValueError("Use aligned rates 0.70–2.00 and step 0.05, 0.10 or 0.25")
    if type(c["sample_limit"]) is not int or c["sample_limit"] not in (0,12):raise ValueError("Invalid sample size")
    return c

def folder(db):return Path(db).resolve().parent/"library-analysis-v1"
def status_path(db):return folder(db)/"status.json"
def control_path(db):return folder(db)/"control.json"
def job_lock(db):return folder(db)/"job.lock"
RUNNING=("starting","running","pausing","cancelling")
def status(db):
    from .desktop_runtime import read_json,exclusive
    s=read_json(status_path(db),{"state":"idle"}) or {"state":"idle"}
    if s.get("state") in RUNNING:
        if s.get("state")=="starting" and time.time()-s.get("started_epoch",0)<15:return s
        try:
            with exclusive(job_lock(db)):return dict(s,state="interrupted",message="Resume to reuse completed results")
        except RuntimeError:pass
    return s

def config_root(db):
    from .desktop_runtime import settings,published
    c=settings(db);root=Path(c.get("root","")).resolve(strict=True);p=published(db)
    if not p or Path(p.get("native_root") or "").resolve()!=root:raise ValueError("Publish this Etterna installation first")
    if not (root/"Songs").is_dir() or folder(db).is_relative_to(root):raise ValueError("Invalid library location")
    return c,root

def inventory(root):
    resolver=LibraryResolver(root);out={}
    for group in cache_metadata(root).values():
        for row in group:
            ident=resolver.identity(row)
            if ident:
                cid,rel=ident
                item=(rel,row.get("msd"),row["key"],row.get("name"),row.get("description"))
                out[cid]=None if cid in out and out[cid]!=item else item
    return {k:v for k,v in out.items() if v is not None}

def plan(rows,c):
    targets={};unknown=0
    for cid,(_,raw,*_) in rows.items():
        rates=[]
        for r in range(c["min_rate"],c["max_rate"]+1,c["step"]):
            values=msd_at_rate(raw,r/100)
            if values is None:unknown+=1;break
            if c["min_msd"]<=values[c["skill"]]<=c["max_msd"]:rates.append(r)
        else:
            if rates:targets[cid]=rates
    if c.get("sample_limit") and len(targets)>c["sample_limit"]:
        keys=sorted(targets,key=lambda k:(len(targets[k]),k))
        limit=c["sample_limit"]
        selected=[keys[i*(len(keys)-1)//(limit-1)] for i in range(limit)]
        targets={k:targets[k] for k in selected}
    return targets,unknown

def preview(db,args):
    c=options(args);config,root=config_root(db);rows=inventory(root);targets,unknown=plan(rows,c)
    cached=0
    path=folder(db)/"library.db"
    if path.is_file():
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=5)) as conn:
            if conn.execute("PRAGMA application_id").fetchone()[0]!=APP:raise ValueError("Invalid library DB")
            ns=namespace(config)
            for cid,sha,rates in conn.execute("SELECT id,sha,group_concat(rate) FROM results WHERE namespace=? AND json_extract(payload,'$.tile_reason') IS NULL GROUP BY id,sha",(ns,)):
                if cid not in targets:continue
                src=local_simfile(root,rows[cid][0])
                try:
                    if src and file_digest(src)==sha:cached+=len(set(targets[cid])&{int(r) for r in rates.split(",")})
                except OSError:continue
    combinations=sum(map(len,targets.values()))
    return {"charts":len(targets),"combinations":combinations,"cached":cached,"missing":combinations-cached,"inventory":len(rows),"missing_msd":unknown,"options":c}

def connect(db):
    folder(db).mkdir(parents=True,exist_ok=True)
    conn=sqlite3.connect(folder(db)/"library.db",timeout=15)
    try:
        app=conn.execute("PRAGMA application_id").fetchone()[0]
        tables=conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
        if app!=APP and (app or tables):raise ValueError("Unrelated library database")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA application_id="+str(APP))
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS inventory(id TEXT PRIMARY KEY,source TEXT NOT NULL,raw_msd TEXT);
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS results(id TEXT,rate INTEGER,namespace TEXT,sha TEXT,payload TEXT NOT NULL,PRIMARY KEY(id,rate,namespace,sha));
        CREATE TABLE IF NOT EXISTS active(id TEXT PRIMARY KEY,sha TEXT,size INTEGER,mtime INTEGER);
        """)
        return conn
    except BaseException:conn.close();raise

def namespace(c):
    import shutil
    from .bundled_runtime import node_binary
    from .cache_namespace import backend_namespace,script_namespace
    from .desktop_charts import library_analysis_policy_digest
    node=shutil.which(node_binary())
    if not node:raise ValueError("Node runtime unavailable")
    st=Path(node).stat()
    return digest(["library-v1",VERSION,OD_POLICY,UPSTREAM_REV,file_digest(c["engine"]),
                   str(Path(node).resolve()),st.st_size,st.st_mtime_ns,chart_namespace(),backend_namespace(),script_namespace(),library_analysis_policy_digest(__file__)])

def deadline(process,call):
    # The native and Node workers are private to this library slot. A hung
    # pipe must not indefinitely hold the shared update lock.
    expired=threading.Event()
    def abort():
        expired.set()
        try:
            if process.poll() is None:process.kill()
        except OSError:pass
    timer=threading.Timer(90,abort);timer.daemon=True;timer.start()
    try:
        result=call()
        if expired.is_set():raise RuntimeError("Library engine request timed out")
        return result
    finally:
        timer.cancel();timer.join()

class TimedDan(DanEngine):
    def __exit__(self,*exc):
        try:super().__exit__(*exc)
        except BrokenPipeError:
            if self.process is not None:
                self.process.kill() if self.process.poll() is None else None
                self.process.wait();self.process.stdout.close()
    def estimate(self,*args,**kwargs):
        return deadline(self.process,lambda:super(TimedDan,self).estimate(*args,**kwargs))

class TimedJudge(ReplayJudge):
    def __exit__(self,*exc):
        try:super().__exit__(*exc)
        except BrokenPipeError:pass  # base class closes/waits in finally
    def _request(self,request):
        return deadline(self.process,lambda:super(TimedJudge,self)._request(request))

def summarize(v,base,od,reason,judge):
    def half(h):
        return {k:h.get(k) for k in ("family","raw_dan","label","variant","display_name","boundary")} if h else None
    out={"category":v["category"],"rice":half(v.get("rice")),"ln":half(v.get("ln")),"primary":half(v.get("primary")),
         "od":od,"od_source":reason,"msds":v["msd"]["values"],"candidate_sides":v.get("chart_dan_candidate_sides",[]),
         "tiles":[],"tile_reason":None,"player_dan_credit":None}
    if (v.get("primary") or {}).get("family")=="rice" or v.get("category")=="hybrid" and v.get("rice"):
        try:
            tile=judge.rice_tiles(base,v,hybrid_rice_side=v.get("category")=="hybrid")
            out["tiles"]=[tile["primary_tile"],*tile["secondary_tiles"]]
        except (OSError,ValueError,TypeError,KeyError,ArithmeticError) as e:out["tile_reason"]=str(e)[:200]
    return out

def analyze(entry,rates,engine,judge):
    chart=normalize(entry);result=classify_one(chart,[r/100 for r in rates],engine)
    base=result["rate_verdicts"]["1"];od=result["reference_od"];good={};bad={}
    for r in rates:
        label=format(r/100,".15g");v=result["rate_verdicts"].get(label)
        if not cacheable_verdict(v,od,r/100):bad[r]=result["rate_errors"].get(label,"Unsupported or incomplete verdict");continue
        good[r]=summarize(v,base,od,result["od_source"],judge)
    if file_digest(entry.path)!=chart["file_sha256"]:raise ValueError("Source changed during analysis")
    return good,bad

def run(db,c):
    from .desktop_runtime import exclusive,update_lock,atomic_json,read_json
    from .desktop_resources import UpdateResources
    started=time.perf_counter();s={"state":"running","options":c,"done":0,"total":0,"cached":0,"calculated":0,"failed":0}
    def emit(**kw):
        s.update(kw);s["elapsed_seconds"]=round(time.perf_counter()-started,2);atomic_json(status_path(db),s)
    def control():return (read_json(control_path(db),{}) or {}).get("action")
    try:
        with exclusive(job_lock(db)),exclusive(update_lock(db)),ExitStack() as stack:
            config,root=config_root(db)
            resource=UpdateResources(config["cpu_limit"],config["process_priority"]);stack.callback(resource.close)
            emit(message="Scanning installed charts")
            from .bundled_runtime import reference_tree
            reference_tree(config["upstream"])
            ns=namespace(config);rows=inventory(root);targets,unknown=plan(rows,c)
            resolver=LibraryResolver(root);entries={};index=build_index(root)
            for cid in targets:
                rel,raw,key,name,desc=rows[cid]
                source=local_simfile(root,rel)
                matches=[]
                for e in index.get(key,[]):
                    if e.index_error or e.stepstype.casefold()!="dance-single":continue
                    if e.chart_name!=(name or "") or e.description!=(desc or ""):continue
                    if source is not None and resolver.source(e.path)==source:matches.append(e)
                unique=list(dict.fromkeys(matches))
                if len(unique)==1:entries[cid]=unique[0]
            conn=stack.enter_context(closing(connect(db)))
            with conn:
                old=conn.execute("SELECT value FROM meta WHERE key='root'").fetchone()
                if not old or old[0]!=str(root):conn.execute("DELETE FROM active")
                conn.execute("DELETE FROM inventory")
                conn.executemany("INSERT INTO inventory VALUES(?,?,?)",[(cid,v[0],v[1]) for cid,v in rows.items()])
                conn.executemany("INSERT OR REPLACE INTO meta VALUES(?,?)",[("root",str(root)),("namespace",ns)])
            emit(total=sum(map(len,targets.values())),charts=len(targets),missing_msd=unknown,message="Checking cached combinations")
            jobs=queue.Queue();output=queue.Queue();halt=threading.Event()
            # Workers own their subprocesses and SQLite connections for the
            # entire session; only the coordinator writes published chart results.
            for cid,rates in targets.items():
                if control():break
                try:
                    entry=entries.get(cid);path=local_simfile(root,rows[cid][0])
                    if entry is None or path is None or Path(entry.path).resolve()!=path:raise ValueError("Chart source unresolved")
                    stat=path.stat();sha=file_digest(path)
                    if (path.stat().st_size,path.stat().st_mtime_ns)!=(stat.st_size,stat.st_mtime_ns):raise ValueError("Source changed during scan")
                    existing={r for (r,) in conn.execute("SELECT rate FROM results WHERE id=? AND namespace=? AND sha=? AND json_extract(payload,'$.tile_reason') IS NULL",(cid,ns,sha))}
                    missing=[r for r in rates if r not in existing]
                    s["cached"]+=len(rates)-len(missing);s["done"]+=len(rates)-len(missing)
                    with conn:conn.execute("INSERT OR REPLACE INTO active VALUES(?,?,?,?)",(cid,sha,stat.st_size,stat.st_mtime_ns))
                    if missing:jobs.put((cid,entry,path,sha,stat,missing))
                except (OSError,ValueError,KeyError,TypeError) as e:
                    s["failed"]+=len(rates);s["done"]+=len(rates);s["last_error"]=str(e)[:300]
                if s["done"]%100==0:emit()
            emit(message="Calculating missing rates")
            compute_started=time.perf_counter()
            def worker(slot):
                with DanStateCache(folder(db)/("raw-"+ns[:20]+"-"+str(slot)+".db")) as raw:
                    while not halt.is_set() and not control():
                        # Reuse healthy subprocesses across charts; recreate a
                        # terminated session before accepting more work.
                        with ExitStack() as ctx:
                            native=ctx.enter_context(TimedDan(config["engine"]))
                            node=ctx.enter_context(TimedJudge(config["upstream"]))
                            engine=CachedDanEngine(native,raw)
                            judge=CachedReplayJudge(node,raw)
                            while not halt.is_set() and not control():
                                try:job=jobs.get_nowait()
                                except queue.Empty:return
                                cid,entry,path,sha,stat,rates=job
                                try:
                                    good,bad=analyze(entry,rates,engine,judge)
                                    if file_digest(path)!=sha:raise ValueError("Source changed after analysis")
                                except Exception as e:good={};bad={r:str(e) for r in rates}
                                output.put((job,good,bad))
                                if native.process.poll() is not None or node.process.poll() is not None:break
            with ThreadPoolExecutor(max_workers=config["workers"]) as pool:
                futures=[pool.submit(worker,i) for i in range(config["workers"])] if not jobs.empty() and not control() else []
                try:
                    while any(not f.done() for f in futures) or not output.empty():
                        try:job,good,bad=output.get(timeout=.5)
                        except queue.Empty:continue
                        cid,entry,path,sha,stat,rates=job
                        with conn:
                            conn.executemany("INSERT OR REPLACE INTO results VALUES(?,?,?,?,?)",
                                [(cid,r,ns,sha,json.dumps(v,allow_nan=False,separators=(",",":"))) for r,v in good.items()])
                        s["done"]+=len(rates);s["calculated"]+=len(good);s["failed"]+=len(bad)
                        if bad:s["last_error"]=str(next(iter(bad.values())))[:300]
                        emit(message="Finishing active charts" if control() else "Calculating Dan")
                    for f in futures:f.result()
                finally:halt.set()
            action=control()
            emit(state="cancelled" if action=="cancel" else "paused" if action=="pause" else "complete",
                 message="Completed results retained",compute_seconds=round(time.perf_counter()-compute_started,2),evaluations_per_second=round(s["calculated"]/max(.001,time.perf_counter()-compute_started),3),resources=resource.metrics(),resource_warning=resource.warning)
        return 0
    except Exception as e:
        emit(state="error",message=str(e)[:500]);return 1

def chart_page(db,args):
    limit,offset=page_args(args);rate=args.get("rate",100);category=args.get("category","all");tile=args.get("tile","all")
    sort=args.get("sort","msd");direction=args.get("direction","desc");played=args.get("played","all")
    skill=args.get("skill","Overall");query=args.get("query","")
    if type(rate) is not int or not 70<=rate<=200 or rate%5 or category not in ("all","rice","ln","hybrid","unrated","analyzed","missing") or tile not in ("all","speed","stamina","jack","tech") or sort not in ("msd","title","plays","rice","ln") or direction not in ("asc","desc") or played not in ("all","played","unplayed") or skill not in SKILLSETS or not isinstance(query,str) or len(query)>300:raise ValueError("Invalid chart filter")
    from .desktop_charts import msd_bounds,within_msd
    bounds=msd_bounds(args)
    config,root=config_root(db);path=folder(db)/"library.db";data={};results={}
    if path.is_file():
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=5)) as conn:
            if conn.execute("PRAGMA application_id").fetchone()[0]!=APP:raise ValueError("Invalid library DB")
            meta=dict(conn.execute("SELECT key,value FROM meta"))
            if meta.get("root")==str(root):
                data=dict(conn.execute("SELECT id,raw_msd FROM inventory"))
                try:ns=namespace(config)
                except (OSError,ValueError,KeyError):ns=None
                if meta.get("namespace")==ns:
                    for cid,source,size,mtime,payload in conn.execute("SELECT r.id,i.source,a.size,a.mtime,r.payload FROM results r JOIN active a ON a.id=r.id AND a.sha=r.sha JOIN inventory i ON i.id=r.id WHERE r.rate=? AND r.namespace=?",(rate,ns)):
                        try:
                            p=local_simfile(root,source)
                            if p is None:continue
                            st=p.stat()
                            if (st.st_size,st.st_mtime_ns)==(size,mtime):results[cid]=json.loads(payload)
                        except (OSError,ValueError):continue
    items=[]
    with readonly(db,check=True) as conn:
        for payload,search,plays in conn.execute("SELECT c.payload,c.search,(SELECT count(*) FROM play_charts pc WHERE pc.chart_id=c.chart_id) FROM library c"):
            if any(q not in search for q in query.casefold().split()) or (played=="played" and not plays) or (played=="unplayed" and plays):continue
            c=json.loads(payload);cid=c["chart_id"];v=results.get(cid)
            if category!="all" and (category=="analyzed" and v is None or category=="missing" and v is not None or category not in ("analyzed","missing") and (v or {}).get("category")!=category):continue
            if tile!="all" and tile not in (v or {}).get("tiles",[]):continue
            values=msd_at_rate(data.get(cid),rate/100) if cid in data else c.get("msds") if rate==100 else None
            axes={k:x for k,x in (values or {}).items() if k!="Overall" and x is not None};dominant=max(axes,key=axes.get) if axes and max(axes.values())>0 else None
            if skill!="Overall" and dominant!=skill:continue
            overall=values.get("Overall") if values else None
            if not within_msd(overall,bounds):continue
            c.update(msd=overall,msds=values,dominant=dominant,plays=plays,analysis_rate=rate/100,analysis=v)
            items.append(c)
    def field(c):
        if sort=="title":return c["title"].casefold()
        if sort in ("rice","ln"):return (((c.get("analysis") or {}).get(sort)) or {}).get("raw_dan")
        return c.get(sort)
    items.sort(key=lambda c:c["chart_id"])
    known=[c for c in items if field(c) is not None];unknown=[c for c in items if field(c) is None]
    known.sort(key=field,reverse=direction=="desc");items=known+unknown
    return {"items":items[offset:offset+limit],"total":len(items),"limit":limit,"offset":offset,"inventory_ready":bool(data)}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--db",type=Path,required=True);p.add_argument("--options",required=True)
    a=p.parse_args();return run(a.db,options(json.loads(a.options)))
if __name__=="__main__":raise SystemExit(main())
