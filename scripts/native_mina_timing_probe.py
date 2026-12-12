"""Bounded diagnostic of existing mismatch/failure charts. No library writes.

Compare separate timing hypotheses against stored MSD, not live SSR parity.
Never select a production timing policy based on matching the reference.
"""
import argparse
from collections import Counter,defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time

from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_charts import LibraryResolver,local_simfile
from tracker.charts import build_index,normalize as select_variant
from tracker.chart_variant import variant_key
from . import native_mina_library as lib
from .native_mina_timing_provider import prepare as prepare_native_timing
from .native_mina_export import f32
from .native_mina_audit import SKILLS
from .native_mina_desktop_gain import installed_token
from .native_mina_normalizer_audit import ordinal
from .native_mina_export import write_new
from .native_mina_service import NativeMinaService
from .native_mina_library_triage import error_bucket

def stratified(groups,limit):
    # Deterministic round-robin, not an estimate of population prevalence.
    queues=[iter(sorted(v)) for k,v in sorted(groups.items())]
    selected=[]
    while queues and len(selected)<limit:
        remaining=[]
        for q in queues:
            cid=next(q,None)
            if cid is not None:selected.append(cid);remaining.append(q)
            if len(selected)>=limit:break
        queues=remaining
    return selected

def run(db,mismatch_limit,osu_limit,*,native_only=False):
    started=time.monotonic()
    with exclusive(update_lock(db)):
        config,root,engine,sha=lib.config_root(db)
        token=installed_token(root);ns=lib.namespace(root,sha)
        rows=lib.legacy.inventory(root)
        if len(rows)>lib.MAX_CHARTS:raise ValueError("Inventory exceeds diagnostic bound")
        path=lib.db_path(db,root,config)
        if not path.is_file():raise ValueError("Existing native library cache required")
        with closing(lib.open_db(path)) as conn:
            conn.execute("BEGIN");results=lib.load(conn,ns);issues=lib.load_issues(conn,ns)
        if not results and not issues:raise ValueError("No current library records")
        mismatches=defaultdict(list);failed=defaultdict(list)
        for cid,item in rows.items():
            v=results.get(cid);issue=issues.get(cid);fmt=Path(item[0]).suffix.lower()
            if v and v.get("comparison")=="differs_from_cache":
                mismatches[(fmt,error_bucket(v["max_abs_error"]))].append(cid)
            elif fmt==".osu" and issue and issue[0]==lib.identity(item) and issue[2].startswith("Order-dependent osu timing points"):
                failed[issue[2]].append(cid)
        sample=[(cid,"mismatch") for cid in stratified(mismatches,mismatch_limit)]+[(cid,"osu_failure") for cid in stratified(failed,osu_limit)]
        if not sample:raise ValueError("No selected problem charts")
        resolver=LibraryResolver(root);index=build_index(root) if any(k=="osu_failure" for _,k in sample) else {}
        output=[];summary=Counter()
        # Cache disabled for diagnostics: do not evict existing production
        # candidate engine entries or modify library grid records.
        with NativeMinaService(db,dict(config,mina527_cache=False),engine=engine,timeout=30) as service:
            for cid,kind in sample:
                item=rows[cid];rel,raw,key,name,desc=item;source=local_simfile(root,rel)
                row={"chart_id":cid,"chart_key":key,"format":Path(rel).suffix.lower(),"kind":kind,"modes":{}}
                output.append(row)
                try:
                    if source is None:raise ValueError("Chart source unavailable")
                    tokens,proof,hashes=lib.source_snapshot(root,source,strict=True)
                    source_sha=hashes[str(source)]
                    if kind=="mismatch":
                        v=results[cid]
                        if not lib.valid_result(root,source,item,v,strict=True):raise ValueError("Stored grid source changed")
                        idx=ordinal(v);row["original_error"]=v["max_abs_error"];row["original_rows_sha256"]=v["rows_sha256"]
                    else:
                        matches=list(dict.fromkeys(e for e in index.get(key,[]) if not e.index_error and e.stepstype.casefold()=="dance-single"
                            and e.chart_name==(name or "") and e.description==(desc or "") and resolver.source(e.path)==source))
                        if len(matches)!=1:raise ValueError("Chart source/variant unresolved")
                        variant=select_variant(matches[0])
                        if variant["file_sha256"]!=source_sha:raise ValueError("Variant source changed")
                        idx=variant["chart_index"]
                    row["variant_key"]=variant_key(source_sha,idx)
                    for mode in (("simfile","native_cache") if kind=="mismatch" and not native_only else ("native_cache",)):
                        try:
                            if mode=="native_cache":
                                n,evidence,verify=prepare_native_timing(root,rel,key,row["variant_key"])
                                if evidence["source_digest"]!=proof:raise ValueError("Source snapshot differs")
                            else:
                                n=lib.normalize(source,idx,use_lifts=False,emulate_cache=False)
                                evidence=None;verify=None
                        except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,NotImplementedError) as exc:
                            row["modes"][mode]={"reason":str(exc)[:250]};summary[kind+":"+mode+":normalization_failed"]+=1;continue
                        if lib.source_snapshot(root,source,strict=True)[:2]!=(tokens,proof):raise ValueError("Source changed during normalization")
                        # Engine failures are fatal; they are not chart incompatibility.
                        result=service.calculate_rows(n["rows"],[{"command":"msd","rates":lib.GRID}])
                        if lib.source_snapshot(root,source,strict=True)[:2]!=(tokens,proof):raise ValueError("Source changed during calculation")
                        if verify is not None:verify()
                        grid=lib.grid_payload(result,raw)
                        row["modes"][mode]={k:grid[k] for k in ("comparison","max_abs_error","rows_sha256","row_count")}
                        if native_only:
                            reference=lib.parse_msd_grid(raw)
                            row["msd_reference_grid"]=[dict(zip(SKILLS,map(f32,r))) for r in reference] if reference is not None else None
                            row["modes"][mode].update(geometry_evidence=evidence,computed_msd_grid=grid["grid"],
                                                     computed_full_msd_grid=grid["full_grid"])
                        summary[kind+":"+mode+":"+grid["comparison"]]+=1
                except (OSError,KeyError,IndexError,NotImplementedError) as exc:
                    row["reason"]=str(exc)[:250];summary[kind+":source_failed"]+=1
                # Other validation/engine errors fail closed rather than imply a
                # successful complete sample; the CLI reports the reason.
        if installed_token(root)!=token or lib.namespace(root,sha)!=ns:raise ValueError("Inventory or policy changed")
    return {"kind":"native527_timing_probe_v1","passed":True,"production_rating_changed":False,
            "library_cache_changed":False,"engine_cache_changed":False,"engine_sha256":sha,"namespace":ns,
            "mismatch_population":sum(map(len,mismatches.values())),"osu_failure_population":sum(map(len,failed.values())),
            "selected":len(sample),"summary":dict(summary),"rows":output,"native_only":native_only,
            "elapsed_seconds":time.monotonic()-started,"live_parity_proven":False}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--db",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--mismatches",type=int,default=24);p.add_argument("--osu-failures",type=int,default=16)
    p.add_argument("--native-only",action="store_true",help="Fixed cache timing policy, independent MSD reference and geometry evidence")
    p.add_argument("--all",action="store_true",help="Evaluate all current mismatch and osu failure records; implies native-only")
    a=p.parse_args()
    if a.all:a.mismatches=a.osu_failures=lib.MAX_CHARTS;a.native_only=True
    if not a.all and (not 0<=a.mismatches<=465 or not 0<=a.osu_failures<=239 or not (a.mismatches or a.osu_failures)):p.error("Invalid sample limits")
    try:report=run(a.db,a.mismatches,a.osu_failures,native_only=a.native_only)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,sqlite3.Error,NotImplementedError) as exc:
        report={"kind":"native527_timing_probe_v1","passed":False,"reason":str(exc),"production_rating_changed":False}
    write_new(a.output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in report.items() if k!="rows"},indent=2))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
