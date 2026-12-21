"""R28 synchronized local execution, calibration and bounded library gain audit."""
import argparse
from collections import Counter,defaultdict
import json
import math
from pathlib import Path
from time import perf_counter
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_insights import clean_model_score,timestamp
from tracker.incremental_store import file_hash
from tracker.replay_evidence import safe_path
from . import native_mina_library as lib
from . import native_mina_live_geometry as live
from . import native_mina_legacy_overlay as overlay
from .native_mina_desktop_gain import current_grids,personal_rows,installed_token,verify_primary_records,grid_at
from .native_mina_reconciled_baseline import reconcile
from .native_mina_execution_filter import exclusions
from .native_mina_gain_batch import prepare_group
from .native_mina_temporal_audit import feature_identity,cache_key
from .native_mina_leoblack import Analyzer,canonical
from .native_mina_leoblack_features import load_r25
from .native_mina_leoblack_audit import bound_json
from .native_mina_pattern_features import analyze
from .native_mina_temporal_model import fatigue
from .native_mina_local_accuracy import backtest
from .native_mina_local_execution import local_bins,replay_counts,encode_counts
from .native_mina_local_search import search
from .native_mina_pattern_audit import raw_mapping
from tracker.desktop_judgments import parse_v2
from tracker.replay_audit import read_text
import gzip
from .native_mina_rating import rate_key
from .native_mina_export import digest,write_new,SKILLS

KIND="native527_local_execution_v1"
R26_SHA="878c9f643e32e848004a3caa8e9087e053bd1738eb7d2cb8bee06d30c557e15c"
R26_CACHE_SHA="dc669e18e384678eba3e9728473a1e8bb3e1be42c543e0fa2af527e14d91eb01"
R23_SHA="bffdcd6915037326b34b49837fe972ee62c525bcf3b957ba86016a0bb4f4f46d"
R27_SHA="060fb931727cf2c0ba2510e4d36002a73adfbf0443be0caeb855bdbc8394e126"

def audit(a):
    tick=perf_counter();before=file_hash(a.db);pid=feature_identity();analyzer=Analyzer(a.analyzer)
    original=bound_json(a.r26_report,R26_SHA);raw=bound_json(a.r26_cache,R26_CACHE_SHA)
    r27=bound_json(a.r27_report,R27_SHA)
    if r27["kind"]!="native527_execution_envelope_v1" or not r27["passed"] or not r27["backtest"]["control_parity"] or r27["r26_report_sha256"]!=R26_SHA or r27["r26_cache_sha256"]!=R26_CACHE_SHA:raise ValueError("R27 evidence differs")
    if (original["kind"]!="native527_leoblack_history_v1" or not original["passed"] or not original["control_parity"]["same_cohort"]
        or original["control_parity"]["changed_common"] or raw["kind"]!=original["kind"] or not raw["passed"]
        or original["leo_cache_sha256"]!=R26_CACHE_SHA or raw["analyzer"]!=original["analyzer"]
        or analyzer.proof!=original["analyzer"] or raw["grid_fingerprint"]!=original["grid_fingerprint"]):
        raise ValueError("R26 evidence differs")
    r25=bound_json(a.r25_report,original["r25_report_sha256"])
    old,_=load_r25(a.r25_cache,original["r25_cache_sha256"],pid);leo=raw["cells"]
    if set(old)!=set(leo):raise ValueError("R25/R26 cell inventory differs")
    for k,e in leo.items():
        o=old[k]
        if (digest(canonical(e["payload"]))!=e["payload_sha256"] or e["r25_payload_sha256"]!=o["payload_sha256"]
            or any(e[f]!=o[f] for f in ("chart_id","chart_key","rate","geometry_sha256"))):raise ValueError("Cell payload differs")
    r23=bound_json(a.recommendations,R23_SHA)
    if r23["kind"]!="native527_allocation_audit_v1" or not r23["passed"]:raise ValueError("Invalid R23 evidence")
    replay_rows=original["replay_rows"];replays={r["score_key"]:r for r in replay_rows}
    previous={r["score_key"]:r for r in r25["replays"] if r["status"]=="exact_current_heads_and_recorded_totals"}
    if set(previous)!=set(replays):raise ValueError("R25/R26 exact replay cohort differs")
    if len(replays)!=len(replay_rows):raise ValueError("Duplicate replay keys")
    checks=[];hashes={};features={};cells={};local_replays={};cache_rows=[]
    with exclusive(update_lock(a.db)),readonly(a.db,check=True) as db:
        db.execute("BEGIN");config,root,engine,sha=lib.config_root(a.db);token=installed_token(root);native=cache_metadata(root)
        scores,prepared,proof,path,token,verify_rating=reconcile(db,root,config,sha,a.rating_folder,native=native,inventory_token=token)
        if proof["profile_sha256"]!=original["rating"]["profile_sha256"] or prepared.before!=original["rating"]["reconstructed"] or prepared.before!=r27["rating"]["reconstructed"]:
            raise ValueError("Current profile/rating differs")
        excluded,ch=exclusions(db,root,path,proof["profile_sha256"],scores,a.coverage)
        if ch!=r25["coverage_sha256"]:raise ValueError("Coverage differs")
        snap={};grids,_,_,_=current_grids(a.db,root,config,sha,native=native,snapshot=snap,use_live_geometry=True)
        grid=digest(lib.encode(sorted((cid,v) for cid,(_,v) in grids.items())))
        if grid!=original["grid_fingerprint"]:raise ValueError("Current geometry differs")
        history=[p for p in personal_rows(db,grids,scores) if p["score_key"] not in excluded and clean_model_score(p)
                 and timestamp(p.get("date_time")) is not None and 0<=p["wife"]<=1]
        groups=defaultdict(list)
        for p in history:groups[(p["library_id"],rate_key(p["rate"]))].append(p)
        matched=set()
        for i,((cid,key),plays) in enumerate(sorted(groups.items()),1):
            rate=key/10000;item,v=grids[cid];ck=cache_key(cid,v,rate,sha,pid)
            o,e=old[ck],leo[ck]
            if e["geometry_sha256"]!=v["rows_sha256"] or e["chart_id"]!=cid or e["rate"]!=rate or e["chart_key"]!=plays[0]["chart_key"]:
                raise ValueError("Cached geometry mismatch")
            commands,check=prepare_group(root,item,v,[({"analysis_rate":rate},.93)])
            rows=commands[0]["rows"];check()
            f,series,_=analyze(rows,rate);f["fatigue"]=fatigue(rows,rate,series);f.pop("seconds",None)
            if json.loads(json.dumps(f))!=o["features"]:raise ValueError("Recomputed Ethan summary differs from R25")
            at,counts=local_bins(rows,rate,series,e["payload"]["interval_groups"])
            bins={k:(n,0) for k,n in counts.items()}
            checks.append(check);matched.add(ck)
            eligible=[p for p in plays if p["score_key"] in replays]
            anchors=raw_mapping(root,item,v,rows) if eligible else None
            cell_entry={"cell":ck,"chart_id":cid,"rate":rate,"geometry_sha256":v["rows_sha256"],
                        "heads":sum(counts.values()),"bins":encode_counts(counts),"replays":[]}
            for p in plays:
                sk=p["score_key"];features[sk]=o["features"];cells[sk]=bins
                if sk in replays:
                    rp=safe_path(root,"ReplaysV2",sk);h=file_hash(rp)
                    if h!=replays[sk]["replay_sha256"] or p["chart_key"]!=replays[sk]["chart_key"]:raise ValueError("Replay evidence changed")
                    events,_,_,_=parse_v2(read_text(rp));head_events=[x for x in events if x[3]<=5]
                    heads={(x[0],x[2]):x for x in head_events}
                    if len(heads)!=len(head_events) or len(heads)!=replays[sk]["heads"]:raise ValueError("Replay head inventory changed")
                    misses=replay_counts(heads,anchors,at,rate,counts)
                    prior=previous[sk]
                    if prior["replay_sha256"]!=h or prior["heads"]!=len(heads) or sum(misses.values())!=sum(q["misses"] for q in prior["quartiles"]):
                        raise ValueError("R25 recorded replay totals differ")
                    if file_hash(rp)!=h:raise ValueError("Replay bytes changed")
                    local_replays[sk]={k:(n,misses[k]) for k,n in counts.items()}
                    hashes[rp]=h
                    # Only nonzero miss counts need serialization; bins are
                    # ordered identically for every score on this cell.
                    cell_entry["replays"].append({"score_key":sk,"replay_sha256":h,"misses":[[j,misses[k]] for j,k in enumerate(sorted(counts)) if misses[k]]})
            check()
            cache_rows.append(cell_entry)
            if i%100==0 or i==len(groups):print("Local execution cells",i,"/",len(groups),flush=True)
        if matched!=set(leo) or len(history)!=original["history_rows"] or set(local_replays)!=set(replays):
            raise ValueError("R26 history or replay inventory differs")
        print("Paired local risk and accuracy backtest",flush=True)
        result=backtest(history,features,cells,local_replays,r27)
        rec=search(a,db,root,config,engine,sha,grids,prepared,scores,history,features,cells,local_replays,analyzer,old,leo,pid,checks,r23)
        for check in checks:check()
        verify_primary_records(snap["path"],snap["ns"],snap["primary"],snap["token"])
        if overlay.load(a.db,root,config,sha)!=snap["recovered"] or live.load(a.db,root,config,sha)!=snap["live"]:raise ValueError("Geometry changed")
        for x in excluded.values():
            if file_hash(Path(x["source_identity"]["source"]))!=x["source_identity"]["source_sha256"]:raise ValueError("Execution source changed")
        if any(file_hash(p)!=h for p,h in hashes.items()):raise ValueError("Replay changed")
        final_grids,_,_,_=current_grids(a.db,root,config,sha,native=native,use_live_geometry=True)
        if digest(lib.encode(sorted((cid,v) for cid,(_,v) in final_grids.items())))!=grid:raise ValueError("Admitted library grid snapshot changed")
        analyzer.verify();verify_rating()
        if (installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"] or file_hash(a.db)!=before or file_hash(a.coverage)!=ch
            or file_hash(a.r25_cache)!=original["r25_cache_sha256"] or file_hash(a.r25_report)!=original["r25_report_sha256"]
            or file_hash(a.r26_report)!=R26_SHA or file_hash(a.r26_cache)!=R26_CACHE_SHA or file_hash(a.recommendations)!=R23_SHA or file_hash(a.r27_report)!=R27_SHA):
            raise ValueError("Evidence changed")
    # Persist a separate compressed snapshot, never modify the R25/R26
    # caches. It is for future research; no cache reuse is authorized yet.
    implementations=("native_mina_local_execution.py","native_mina_local_accuracy.py","native_mina_local_search.py","native_mina_local_execution_audit.py")
    code={p:file_hash(Path(__file__).resolve().parent/p) for p in implementations}
    with a.local_cache.open("xb") as output:
        with gzip.GzipFile(fileobj=output,mode="wb",mtime=0) as z:
            z.write(canonical({"kind":KIND,"r27_sha256":R27_SHA,"r26_cache_sha256":R26_CACHE_SHA,
                               "profile_sha256":proof["profile_sha256"],"grid_fingerprint":grid,
                               "cells":len(cache_rows),"replays":len(local_replays),"implementation_sha256":code,
                               "analyzer":analyzer.proof,"temporal_feature_identity":pid})+b"\n")
            for cell in cache_rows:z.write(canonical(cell)+b"\n")
    return {"kind":KIND,"passed":bool(result["rows"]) and all(v["counts"].get("unavailable",0)==0 for v in rec["cohorts"].values()),
            "production_rating_changed":False,"default_model_changed":False,"rating":proof,
            "history_rows":len(history),"replay_rows":len(local_replays),"verified_cells":len(matched),
            "replay_heads":sum(sum(n for n,m in v.values()) for v in local_replays.values()),
            "replay_misses":sum(sum(m for n,m in v.values()) for v in local_replays.values()),
            "r27_report_sha256":R27_SHA,"local_cache_sha256":file_hash(a.local_cache),"implementation_sha256":code,
            "backtest":result,"search":rec,"seconds":perf_counter()-tick,
            "notes":"Fixed local bins, no physiological claim. Head-level risk with equal label attribution, chart-balanced training. Bounded library search. Experimental only."}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","coverage","rating-folder","r25-report","r25-cache","r26-report","r26-cache","r27-report","analyzer","recommendations","output","local-cache"):
        p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--budget",type=int,choices=(48,96,192),default=96)
    a=p.parse_args()
    if a.output.exists() or a.local_cache.exists() or a.output.resolve()==a.local_cache.resolve():raise FileExistsError("New distinct outputs required")
    try:r=audit(a)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError,ImportError) as e:r={"kind":KIND,"passed":False,"reason":str(e)}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode());print("Local execution:",r["passed"],flush=True)
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
