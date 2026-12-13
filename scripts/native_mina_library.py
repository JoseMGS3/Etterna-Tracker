"""6O.8.3: explicit native527 library candidate analysis.

Independent chart-only database. One fixed timing/quantization policy;
never select a representation by closeness to a saved MSD. No Dan,
score, rating or native-installation writes.
"""
import argparse
from contextlib import closing, ExitStack
import json
import math
import platform
from pathlib import Path
import sqlite3
import sys
import time

from tracker import desktop_library_analysis as legacy
from tracker.desktop_api import parse_msd_grid,readonly
from tracker.desktop_charts import LibraryResolver,local_simfile,page_args,msd_bounds,within_msd
from tracker.charts import build_index,normalize as select_variant
from tracker.chart_variant import variant_key
from tracker.incremental_store import file_hash,stat_token
from tracker.replay_geometry import osu_lifts_disabled
from .native_mina_service import NativeMinaService,configured_engine,engine_identity,MAX_SIBLINGS,MAX_SIBLING_BYTES
from .native_mina_normalizer import normalize,POLICY,MAX_BYTES,f32
from .native_mina_matrix import GRID,msd_cache_value,msd_interpolate
from .native_mina_audit import SKILLS,numbers
from .native_mina_perf import encode
from .native_mina_export import digest

APP=0x4d354c42
POLICY_ID="library-native527-emulated-cache-quantized-grid-v1"
MAX_CHARTS=25000
MAX_RECORD_BYTES=16384
TIMING="emulated_cache"

def options(args):
    if not isinstance(args,dict) or args.get("engine")!="native527":raise ValueError("Select native527 library mode")
    return dict(legacy.options({k:v for k,v in args.items() if k!="engine"}),engine="native527")

def config_root(db):
    from tracker.bundled_runtime import bundle_root
    if bundle_root():raise ValueError("Native library analysis requires development runtime (6O.8.7 pending)")
    c,root=legacy.config_root(db)
    if c.get("mina_engine")!="native527":raise ValueError("Enable experimental MinaCalc 527 in Settings first")
    engine,sha=engine_identity(configured_engine())
    if sha!=c.get("mina527_sha256"):raise ValueError("Native executable SHA-256 changed or not pinned")
    return c,root,engine,sha

def namespace(root,sha):
    base=Path(__file__).resolve().parent
    deps=[base/n for n in ("native_mina_library.py","native_mina_normalizer.py","native_mina_matrix.py","native_mina_service.py","native_mina_audit.py","native_mina_perf.py")]
    tracker=base.parent/"tracker"
    deps += [tracker/"charts.py",tracker/"chart_variant.py",tracker/"replay_geometry.py"]
    deps += sorted((tracker/"vendor").glob("*.py"))
    return digest(encode([POLICY_ID,POLICY,str(root),sha,platform.platform(),platform.machine(),
                          platform.processor(),platform.node(),sys.version,sys.byteorder,
                          [(p.name,file_hash(p)) for p in deps]]))

def db_path(db,root,config,*,create=False):
    parent=Path(db).resolve().parent;folder=parent/"library-native527-v1"
    protected=[root]+[Path(config[k]).resolve() for k in ("upstream",) if config.get(k)]
    if any(folder.is_relative_to(p) for p in protected):raise ValueError("Native library cache inside protected installation")
    if folder.is_symlink() or (folder.exists() and (not folder.is_dir() or folder.resolve()!=folder)):
        raise ValueError("Invalid native library directory")
    if create:folder.mkdir(exist_ok=True)
    path=folder/"charts.sqlite3"
    if path.resolve() in {Path(p).resolve() for p in [db,*[config[k] for k in ("index","state") if config.get(k)]]}:
        raise ValueError("Native library database overlaps existing database")
    for p in (path,*[Path(str(path)+s) for s in ("-wal","-shm","-journal")]):
        if p.is_symlink() or (p.exists() and (not p.is_file() or p.stat().st_nlink!=1)):
            raise ValueError("Invalid native library database path")
    return path

def open_db(path,write=False):
    existed=path.exists()
    conn=sqlite3.connect(path if write else path.as_uri()+"?mode=ro",uri=not write,timeout=5)
    try:
        if not existed and write:
            with conn:
                conn.execute("PRAGMA application_id="+str(APP));conn.execute("PRAGMA user_version=1")
                conn.execute("CREATE TABLE results(id TEXT PRIMARY KEY,namespace TEXT NOT NULL,payload BLOB NOT NULL,checksum TEXT NOT NULL)")
        if (conn.execute("PRAGMA application_id").fetchone()[0]!=APP or conn.execute("PRAGMA user_version").fetchone()[0]!=1):
            raise ValueError("Unrelated native library database")
        if write:
            if conn.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise ValueError("Corrupt native library database")
            conn.execute("PRAGMA journal_mode=WAL")
            with conn:conn.execute("CREATE TABLE IF NOT EXISTS issues(id TEXT PRIMARY KEY,namespace TEXT NOT NULL,inventory_identity TEXT NOT NULL,state TEXT NOT NULL,reason TEXT NOT NULL)")
        return conn
    except BaseException:conn.close();raise

def source_snapshot(root,path,*,strict):
    if path.suffix.lower() not in (".sm",".ssc",".osu"):raise NotImplementedError("Unsupported native source format")
    sources=[path]
    if path.suffix.lower()==".osu":
        if not osu_lifts_disabled(root):raise NotImplementedError("LiftsOnOsuHolds must be disabled")
        sources=sorted(p for p in path.parent.iterdir() if p.suffix.lower() in (".osu",".sm",".ssc") and p.is_file())
    if len(sources)>MAX_SIBLINGS or any(p.is_symlink() or p.stat().st_size>MAX_BYTES for p in sources) or sum(p.stat().st_size for p in sources)>MAX_SIBLING_BYTES:
        raise NotImplementedError("Unsupported source size or sibling timing sources")
    tokens={str(p):stat_token(p) for p in sources}
    hashes={str(p):file_hash(p) for p in sources} if strict else None
    if strict and any(stat_token(p)!=tokens[str(p)] for p in sources):raise ValueError("Source changed during scan")
    return digest(encode(tokens)),digest(encode(hashes)) if strict else None,hashes

def identity(item):
    return digest(encode(list(item)))

def grid_payload(result,raw):
    rows=result["results"][0]["rows"]
    if len(rows)!=len(GRID):raise ValueError("Invalid native MSD grid")
    full=[numbers(x["values"]) for x in rows]
    quantized=[{k:msd_cache_value(v[k]) for k in SKILLS} for v in full]
    reference=parse_msd_grid(raw)
    expected=[dict(zip(SKILLS,map(f32,row))) for row in reference] if reference is not None else None
    err=max(abs(a[k]-b[k]) for a,b in zip(quantized,expected) for k in SKILLS) if expected is not None else None
    return {"full_grid":full,"grid":quantized,"comparison":"missing_reference" if err is None else "exact_cache_match" if err==0 else "differs_from_cache",
            "max_abs_error":err,"rows_sha256":result["rows_sha256"],"row_count":result["row_count"]}

def values_at(payload,rate):
    return msd_interpolate(rate/100,dict(zip(GRID,payload["grid"])))

def matching_rates(payload,c):
    return sum(c["min_msd"]<=values_at(payload,r)[c["skill"]]<=c["max_msd"] for r in range(c["min_rate"],c["max_rate"]+1,c["step"]))

def load(conn,ns):
    out={}
    for cid,payload,checksum in conn.execute("SELECT id,payload,checksum FROM results WHERE namespace=?",(ns,)):
        if digest(payload)!=checksum:raise ValueError("Native library result checksum mismatch")
        out[cid]=json.loads(payload)
    return out

def save(conn,cid,ns,payload):
    raw=encode(payload)
    if len(raw)>MAX_RECORD_BYTES:raise ValueError("Native library record exceeds bound")
    with conn:
        conn.execute("INSERT OR REPLACE INTO results VALUES(?,?,?,?)",(cid,ns,raw,digest(raw)))
        conn.execute("DELETE FROM issues WHERE id=?",(cid,))

def record_issue(conn,cid,ns,item,state,reason):
    with conn:
        conn.execute("DELETE FROM results WHERE id=?",(cid,))
        conn.execute("INSERT OR REPLACE INTO issues VALUES(?,?,?,?,?)",(cid,ns,identity(item),state,str(reason)[:300]))

def load_issues(conn,ns):
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='issues'").fetchone() is None:return {}
    return {cid:(ident,state,reason) for cid,ident,state,reason in conn.execute("SELECT id,inventory_identity,state,reason FROM issues WHERE namespace=?",(ns,))}

def valid_result(root,path,item,payload,*,strict=False):
    if payload.get("inventory_identity")!=identity(item):return False
    try:
        tokens,hashes,_=source_snapshot(root,path,strict=strict)
        return tokens==payload.get("stat_digest") and (not strict or hashes==payload.get("source_digest"))
    except (OSError,ValueError,NotImplementedError):return False

def selected(rows,c):
    # No legacy MSD prefilter. The benchmark spans the entire inventory.
    ids=sorted(rows)
    if c.get("sample_limit") and len(ids)>12:ids=[ids[i*(len(ids)-1)//11] for i in range(12)]
    return ids

def preview(db,args):
    c=options(args);config,root,engine,sha=config_root(db);rows=legacy.inventory(root)
    path=db_path(db,root,config);ns=namespace(root,sha);existing={}
    if path.is_file():
        with closing(open_db(path)) as conn:existing=load(conn,ns)
    cached=matches=0
    for cid in selected(rows,c):
        item=rows[cid];p=local_simfile(root,item[0]);v=existing.get(cid)
        if p and v and valid_result(root,p,item,v):
            cached+=1;matches+=matching_rates(v,c)
    n=len(selected(rows,c))
    return {"charts":n,"combinations":n*len(GRID),"cached":cached*len(GRID),"missing":(n-cached)*len(GRID),
            "inventory":len(rows),"missing_msd":sum(parse_msd_grid(v[1]) is None for v in rows.values()),
            "matching_rates":matches,"cached_charts":cached,"options":c}

def run(db,c):
    from tracker.desktop_runtime import exclusive,update_lock,atomic_json,read_json
    from tracker.desktop_resources import UpdateResources
    started=time.perf_counter();s={"state":"running","options":c,"done":0,"total":0,"cached":0,"calculated":0,"failed":0,
        "matching_rates":0,"exact_cache_match":0,"differs_from_cache":0,"missing_reference":0,"engine_cache_hits":0,"engine_cache_misses":0}
    last_emit=0.
    def emit(force=False,**kw):
        nonlocal last_emit
        s.update(kw);now=time.perf_counter()
        if force or now-last_emit>=.4:
            s["elapsed_seconds"]=round(now-started,2);atomic_json(legacy.status_path(db),s);last_emit=now
    def control():return (read_json(legacy.control_path(db),{}) or {}).get("action")
    try:
        with exclusive(legacy.job_lock(db)),exclusive(update_lock(db)),ExitStack() as stack:
            config,root,engine,sha=config_root(db)
            resource=UpdateResources(config["cpu_limit"],config["process_priority"]);stack.callback(resource.close)
            emit(True,message="Scanning installed charts for MinaCalc 527")
            rows=legacy.inventory(root);ids=selected(rows,c)
            if len(rows)>MAX_CHARTS:raise ValueError("Native library exceeds supported inventory bound")
            ns=namespace(root,sha);path=db_path(db,root,config,create=True)
            conn=stack.enter_context(closing(open_db(path,True)))
            # One current result per chart; prune absent/old namespace records
            # only from this dedicated chart-only DB after a complete scan.
            with conn:
                conn.execute("DELETE FROM results WHERE namespace<>?",(ns,))
                conn.executemany("DELETE FROM results WHERE id=?",[(k,) for (k,) in conn.execute("SELECT id FROM results") if k not in rows])
                conn.execute("DELETE FROM issues WHERE namespace<>?",(ns,))
                conn.executemany("DELETE FROM issues WHERE id=?",[(k,) for (k,) in conn.execute("SELECT id FROM issues") if k not in rows])
            existing=load(conn,ns);index=build_index(root);resolver=LibraryResolver(root)
            service=stack.enter_context(NativeMinaService(db,config,engine=engine,timeout=90,evict=True))
            emit(True,total=len(ids),charts=len(ids),message="Calculating full 14-rate native MSD grids")
            compute_started=time.perf_counter()
            for cid in ids:
                if control():break
                item=rows[cid];rel,raw,key,name,desc=item;source=local_simfile(root,rel)
                try:
                    if source is None:raise ValueError("Chart source unavailable")
                    matches=list(dict.fromkeys(e for e in index.get(key,[]) if not e.index_error and e.stepstype.casefold()=="dance-single"
                        and e.chart_name==(name or "") and e.description==(desc or "") and resolver.source(e.path)==source))
                    if len(matches)!=1:raise ValueError("Chart source/variant unresolved")
                    tokens,proof,hashes=source_snapshot(root,source,strict=True)
                    old=existing.get(cid)
                    if old and old.get("inventory_identity")==identity(item) and old.get("source_digest")==proof and old.get("stat_digest")==tokens:
                        payload=old;s["cached"]+=1
                    else:
                        # The old parser selects a unique difficulty only.
                        # Its integer-ms note geometry is never used by 527.
                        variant=select_variant(matches[0]);source_sha=hashes[str(source)]
                        if variant["file_sha256"]!=source_sha:raise ValueError("Variant source changed")
                        n=normalize(source,variant["chart_index"],emulate_cache=True,use_lifts=False)
                        if source_snapshot(root,source,strict=True)[:2]!=(tokens,proof):raise ValueError("Source changed during normalization")
                        payload=None
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,NotImplementedError) as exc:
                    record_issue(conn,cid,ns,item,"unsupported" if isinstance(exc,NotImplementedError) else "unresolved",exc)
                    s["failed"]+=1;s["done"]+=1;s["last_error"]=str(exc)[:300];emit();continue
                if payload is None:
                    # Engine/cache errors stop the run rather than silently
                    # converting thousands of failures into unsupported maps.
                    result=service.calculate_rows(n["rows"],[{"command":"msd","rates":GRID}])
                    if source_snapshot(root,source,strict=True)[:2]!=(tokens,proof):
                        record_issue(conn,cid,ns,item,"unresolved","Source changed during calculation")
                        s["failed"]+=1;s["done"]+=1;s["last_error"]="Source changed during calculation";emit();continue
                    payload=dict(grid_payload(result,raw),inventory_identity=identity(item),stat_digest=tokens,source_digest=proof,
                        source_sha256=source_sha,variant_key=variant_key(source_sha,variant["chart_index"]),timing=TIMING,
                        policy=POLICY_ID,source_evidence="current_source_candidate",engine_sha256=sha,cache_origin_proven=False)
                    save(conn,cid,ns,payload);s["calculated"]+=1
                    s["engine_cache_hits"]+=(result["cache"] or {}).get("hits",0)
                    s["engine_cache_misses"]+=(result["cache"] or {}).get("misses",0)
                s[payload["comparison"]]+=1;s["matching_rates"]+=matching_rates(payload,c);s["done"]+=1
                emit()
            action=control()
            emit(True,state="cancelled" if action=="cancel" else "paused" if action=="pause" else "complete",
                message="Native candidate grids retained; no production results changed",
                compute_seconds=round(time.perf_counter()-compute_started,2),
                evaluations_per_second=round(s["calculated"]*len(GRID)/max(.001,time.perf_counter()-compute_started),3),
                resources=resource.metrics(),resource_warning=resource.warning)
        return 0
    except Exception as exc:
        emit(True,state="error",message=str(exc)[:500]);return 1

def chart_page(db,args):
    limit,offset=page_args(args);rate=args.get("rate",100);skill=args.get("skill","Overall")
    sort=args.get("sort","msd");direction=args.get("direction","desc");played=args.get("played","all")
    query=args.get("query","");category=args.get("category","all")
    if type(rate) is not int or not 70<=rate<=200 or rate%5 or skill not in SKILLS or sort not in ("msd","title","plays") or direction not in ("asc","desc") or played not in ("all","played","unplayed") or category not in ("all","analyzed","missing","exact_cache_match","differs_from_cache","missing_reference","unsupported","unresolved","stale","not_analyzed") or args.get("tile","all")!="all" or not isinstance(query,str) or len(query)>300:
        raise ValueError("Invalid native chart filter")
    config,root,engine,sha=config_root(db);rows=legacy.inventory(root);path=db_path(db,root,config)
    ns=namespace(root,sha);results={};issues={}
    if path.is_file():
        with closing(open_db(path)) as conn:
            conn.execute("BEGIN");results=load(conn,ns);issues=load_issues(conn,ns)
    items=[];bounds=msd_bounds(args)
    with readonly(db,check=True) as conn:
        for payload,search,plays in conn.execute("SELECT c.payload,c.search,(SELECT count(*) FROM play_charts pc WHERE pc.chart_id=c.chart_id) FROM library c"):
            if any(q not in search for q in query.casefold().split()) or (played=="played" and not plays) or (played=="unplayed" and plays):continue
            chart=json.loads(payload);cid=chart["chart_id"];item=rows.get(cid);v=results.get(cid)
            state="not_analyzed";reason=None
            if v:
                p=local_simfile(root,item[0]) if item else None
                if not p or not valid_result(root,p,item,v):v=None;state="stale"
            if v:state=v["comparison"]
            elif cid in issues and item and issues[cid][0]==identity(item):
                _,state,reason=issues[cid]
            if category=="analyzed" and v is None or category=="missing" and v is not None or category not in ("all","analyzed","missing") and state!=category:continue
            values=values_at(v,rate) if v else None
            axes={k:x for k,x in (values or {}).items() if k!="Overall"}
            dominant=max(axes,key=axes.get) if axes and max(axes.values())>0 else None
            if skill!="Overall" and dominant!=skill:continue
            overall=values["Overall"] if values else None
            if not within_msd(overall,bounds):continue
            chart.update(msd=overall,msds=values,dominant=dominant,plays=plays,analysis_rate=rate/100,analysis=None,
                msd_engine="native527",msd_comparison=state,msd_timing=TIMING if v else None,
                msd_max_abs_error=v["max_abs_error"] if v else None,msd_reason=reason)
            items.append(chart)
    def field(c):return c["title"].casefold() if sort=="title" else c[sort]
    items.sort(key=lambda c:c["chart_id"])
    known=[c for c in items if field(c) is not None];unknown=[c for c in items if field(c) is None]
    known.sort(key=field,reverse=direction=="desc");items=known+unknown
    return {"items":items[offset:offset+limit],"total":len(items),"limit":limit,"offset":offset,"inventory_ready":bool(results or issues)}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--db",type=Path,required=True);p.add_argument("--options",required=True)
    a=p.parse_args();return run(a.db,options(json.loads(a.options)))

if __name__=="__main__":raise SystemExit(main())
