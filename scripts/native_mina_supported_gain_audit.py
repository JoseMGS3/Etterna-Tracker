"""R29 strict reuse of R28 cache; support-aware search and additive replay audit."""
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
from .native_mina_supported_model import backtest
from .native_mina_local_execution import decode_counts
from .native_mina_supported_search import search
from .native_mina_pattern_audit import raw_mapping
from tracker.desktop_judgments import parse_v2
from tracker.replay_audit import read_text
import gzip
from .native_mina_rating import rate_key
from .native_mina_export import digest,write_new,SKILLS

KIND="native527_supported_gain_v1"
R28_SHA="b0dfb3287955123d69ec9a58e20907eb213f54fcb869d2785987c02a12c06cbf"
R28_CACHE_SHA="26cacf99e3b470bb57f49b0ae0334e0b8cfc0cee98f6f8604a068d74bc559e58"
R26_SHA="878c9f643e32e848004a3caa8e9087e053bd1738eb7d2cb8bee06d30c557e15c"
R26_CACHE_SHA="dc669e18e384678eba3e9728473a1e8bb3e1be42c543e0fa2af527e14d91eb01"
R23_SHA="bffdcd6915037326b34b49837fe972ee62c525bcf3b957ba86016a0bb4f4f46d"
R27_SHA="060fb931727cf2c0ba2510e4d36002a73adfbf0443be0caeb855bdbc8394e126"

def audit(a):
    tick=perf_counter();before=file_hash(a.db);pid=feature_identity();analyzer=Analyzer(a.analyzer)
    original=bound_json(a.r26_report,R26_SHA);raw=bound_json(a.r26_cache,R26_CACHE_SHA)
    r27=bound_json(a.r27_report,R27_SHA)
    r28=bound_json(a.r28_report,R28_SHA)
    if (r28["kind"]!="native527_local_execution_v1" or not r28["passed"] or not r28["backtest"]["control_parity"]
        or r28["r27_report_sha256"]!=R27_SHA or r28["local_cache_sha256"]!=R28_CACHE_SHA
        or file_hash(a.local_cache)!=R28_CACHE_SHA):raise ValueError("R28 report/cache binding differs")
    # Bind every original producer file; never use an incompatible cache.
    for name,h in r28["implementation_sha256"].items():
        if file_hash(Path(__file__).resolve().parent/name)!=h:raise ValueError("R28 implementation differs: "+name)
    frozen={}
    with gzip.open(a.local_cache,"rt",encoding="utf-8") as z:
        header=json.loads(next(z))
        if (header["kind"]!=r28["kind"] or header["r27_sha256"]!=R27_SHA or header["r26_cache_sha256"]!=R26_CACHE_SHA
            or header["profile_sha256"]!=r28["rating"]["profile_sha256"] or header["analyzer"]!=analyzer.proof
            or header["implementation_sha256"]!=r28["implementation_sha256"] or header["temporal_feature_identity"]!=pid
            or header["cells"]!=r28["verified_cells"] or header["replays"]!=r28["replay_rows"]):raise ValueError("R28 cache header differs")
        for line in z:
            e=json.loads(line)
            if e["cell"] in frozen:raise ValueError("Duplicate local cache cell")
            frozen[e["cell"]]=e
    if len(frozen)!=header["cells"]:raise ValueError("R28 cache cell count differs")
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
    checks=[];hashes={};features={};cells={};local_replays={};local_by_cell={}
    with exclusive(update_lock(a.db)),readonly(a.db,check=True) as db:
        db.execute("BEGIN");config,root,engine,sha=lib.config_root(a.db);token=installed_token(root);native=cache_metadata(root)
        scores,prepared,proof,path,token,verify_rating=reconcile(db,root,config,sha,a.rating_folder,native=native,inventory_token=token)
        if proof["profile_sha256"]!=original["rating"]["profile_sha256"] or prepared.before!=original["rating"]["reconstructed"] or prepared.before!=r27["rating"]["reconstructed"]:
            raise ValueError("Current profile/rating differs")
        excluded,ch=exclusions(db,root,path,proof["profile_sha256"],scores,a.coverage)
        if ch!=r25["coverage_sha256"]:raise ValueError("Coverage differs")
        snap={};grids,_,_,_=current_grids(a.db,root,config,sha,native=native,snapshot=snap,use_live_geometry=True)
        grid=digest(lib.encode(sorted((cid,v) for cid,(_,v) in grids.items())))
        if grid!=original["grid_fingerprint"] or grid!=header["grid_fingerprint"]:raise ValueError("Current geometry differs")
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
            ce=frozen[ck]
            if ce["chart_id"]!=cid or ce["rate"]!=rate or ce["geometry_sha256"]!=v["rows_sha256"]:raise ValueError("Local cache cell identity differs")
            bins=decode_counts(ce["bins"])
            if any(m!=0 for n,m in bins.values()) or ce["heads"]!=sum(n for n,m in bins.values()) or ce["heads"]!=sum(m.bit_count() for m,t in rows):
                raise ValueError("Cached head counts differ")
            # Sorted bin order is the R28 sparse replay-index contract.
            keys=list(bins)
            if keys!=sorted(keys):raise ValueError("Local cache bin order differs")
            local_by_cell[ck]=bins;checks.append(check);matched.add(ck)
            rs={r["score_key"]:r for r in ce["replays"]}
            if len(rs)!=len(ce["replays"]) or set(rs)!={p["score_key"] for p in plays if p["score_key"] in replays}:raise ValueError("Cached replay cell differs")
            for p in plays:
                sk=p["score_key"];features[sk]=o["features"];cells[sk]=bins
                if sk in rs:
                    rp=safe_path(root,"ReplaysV2",sk);h=file_hash(rp);r=rs[sk];prior=previous[sk]
                    if h!=r["replay_sha256"] or h!=replays[sk]["replay_sha256"] or h!=prior["replay_sha256"] or p["chart_key"]!=replays[sk]["chart_key"]:
                        raise ValueError("Replay bytes or identity differ")
                    misses={}
                    for j,m in r["misses"]:
                        if type(j) is not int or type(m) is not int or not 0<=j<len(keys) or j in misses or not 0<m<=bins[keys[j]][0]:
                            raise ValueError("Invalid sparse replay count")
                        misses[j]=m
                    if sum(misses.values())!=sum(q["misses"] for q in prior["quartiles"]) or ce["heads"]!=prior["heads"]:raise ValueError("Replay totals differ")
                    local_replays[sk]={k:(bins[k][0],misses.get(j,0)) for j,k in enumerate(keys)}
                    hashes[rp]=h
            check()
            if i%200==0 or i==len(groups):print("Verified local cache",i,"/",len(groups),flush=True)
        if matched!=set(leo) or matched!=set(frozen) or len(history)!=r28["history_rows"] or set(local_replays)!=set(replays):
            raise ValueError("R28 history or replay inventory differs")
        if sum(sum(n for n,m in v.values()) for v in local_replays.values())!=r28["replay_heads"] or sum(sum(m for n,m in v.values()) for v in local_replays.values())!=r28["replay_misses"]:
            raise ValueError("R28 full replay totals differ")
        print("Paired support and additive risk backtest",flush=True)
        result=backtest(history,features,cells,local_replays,r28)
        rec=search(a,db,root,config,engine,sha,grids,prepared,scores,history,features,cells,local_replays,analyzer,old,leo,pid,checks,r23,local_by_cell)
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
            or file_hash(a.r26_report)!=R26_SHA or file_hash(a.r26_cache)!=R26_CACHE_SHA or file_hash(a.recommendations)!=R23_SHA or file_hash(a.r27_report)!=R27_SHA or file_hash(a.r28_report)!=R28_SHA or file_hash(a.local_cache)!=R28_CACHE_SHA):
            raise ValueError("Evidence changed")
    return {"kind":KIND,"passed":bool(result["rows"]) and all(v["counts"].get("unavailable",0)==0 for v in rec["cohorts"].values()),
            "production_rating_changed":False,"default_model_changed":False,"rating":proof,
            "history_rows":len(history),"replay_rows":len(local_replays),"verified_cells":len(matched),
            "replay_heads":r28["replay_heads"],"replay_misses":r28["replay_misses"],"r28_report_sha256":R28_SHA,
            "local_cache_sha256":R28_CACHE_SHA,"grid_fingerprint":grid,
            "backtest":result,"search":rec,"seconds":perf_counter()-tick,
            "notes":"R28 compressed cache verified, no history strain recomputation. Experimental support, additive binned risk, nested shortlist budgets. No production activation."}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","coverage","rating-folder","r25-report","r25-cache","r26-report","r26-cache","r27-report","r28-report","analyzer","recommendations","output","local-cache"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if a.output.exists() or a.output.resolve()==a.local_cache.resolve():raise FileExistsError("New distinct output required")
    try:r=audit(a)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError,ImportError) as e:r={"kind":KIND,"passed":False,"reason":str(e)}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode());print("Supported gain:",r["passed"],flush=True)
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
