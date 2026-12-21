"""R27 strict R26 snapshot reuse; experimental exact empirical gain on R23 candidates."""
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
from .native_mina_leoblack_audit import analyze_cell,bound_json,FEEDBACK
from .native_mina_pattern_features import analyze
from .native_mina_temporal_model import fatigue
from .native_mina_execution_envelope import fit,predict,policy,admissible,backtest
from .native_mina_expected_adaptive import project_points,domain_partition
from .native_mina_service import NativeMinaService
from .native_mina_rating import rate_key
from .native_mina_export import digest,write_new,SKILLS

KIND="native527_execution_envelope_v1"
R26_SHA="878c9f643e32e848004a3caa8e9087e053bd1738eb7d2cb8bee06d30c557e15c"
R26_CACHE_SHA="dc669e18e384678eba3e9728473a1e8bb3e1be42c543e0fa2af527e14d91eb01"
R23_SHA="bffdcd6915037326b34b49837fe972ee62c525bcf3b957ba86016a0bb4f4f46d"

def feature(temporal,payload):
    return {"temporal":temporal,"leo_vector":payload["vector"],"leo":payload}

def gain(service,root,grids,prepared,chart,pb,dist,cache,checks):
    known,unknown=domain_partition(dist,pb)
    if not known:return {"unresolved_mass":unknown,"expected_gain":None,"complete_domain":False}
    # All <=24 empirical outcomes, not quadrature. No discarded tail is
    # assigned a zero. Exact native counterfactual for each improving goal.
    points=[{"accuracy":v,"probability":w} for v,w in known]
    result=project_points(service,root,grids,prepared,{"chart":chart,"pb":pb},points,cache,checks)
    result["conditional_expected_gain"]=result["expected_gain"]
    for k in ("expected_gain","positive_gain_mass","negative_gain_mass"):result[k]*=1-unknown
    for p in result["scenarios"]:p["probability"]*=1-unknown
    result.update(unresolved_mass=unknown,complete_domain=unknown<1e-12)
    return result

def candidate_audit(a,root,config,engine,sha,grids,prepared,scores,history,features,replays,analyzer,old,leo,pid,checks,r23):
    candidates=r23["cases"]["hybrid_both"]["recommendations"]
    held={r["chart_key"] for r in candidates};train=[p for p in history if p["chart_key"] not in held]
    limits=policy(train,features,replays);m=fit(train,features,replays)
    pbs={(s["chart_key"],rate_key(s["rate"])):s["goal"] for s in scores if s["pb"]}
    out=[];cache={};counts=Counter()
    # No persistent engine-cache writes in this experimental projection.
    with NativeMinaService(a.db,dict(config,mina527_cache=False),engine=engine,timeout=60) as service:
        for r in candidates:
            cid=r["chart_id"];result={"chart_id":cid,"chart_key":r["chart_key"],"title":r["title"],
                    "original_rate":r["rate"],"feedback":FEEDBACK.get(r["title"]),"rates":[]}
            for rate in sorted({.70,.75,.80,.85,.90,.95,1.,1.05,rate_key(r["rate"])/10000}):
                row={"rate":rate,"status":"unavailable"}
                try:
                    item,v=grids[cid];msds=grid_at(v,rate)
                    if msds is None:raise ValueError("MSD unavailable")
                    if rate_key(rate)==rate_key(r["rate"]) and msds!=r["msds"]:raise ValueError("Original R23 MSD differs")
                    commands,check=prepare_group(root,item,v,[({"analysis_rate":rate},.93)])
                    rows=commands[0]["rows"];check();ck=cache_key(cid,v,rate,sha,pid)
                    if ck in old:f=old[ck]["features"]
                    else:
                        f,series,_=analyze(rows,rate);f["fatigue"]=fatigue(rows,rate,series);f.pop("seconds",None)
                    if ck in leo:payload=leo[ck]["payload"]
                    else:
                        report,iv,vec=analyze_cell(analyzer,rows,rate)
                        payload={"report":report,"vector":vec,"interval_groups":[{"pattern":k[0],"bpm_bin":k[1],"mixed":k[2],"intervals":xs} for k,xs in iv.items()]}
                    p={"chart_key":r["chart_key"],"rate":rate,"msds":msds,"dominant":max(SKILLS[1:],key=msds.get)}
                    pred,risk=predict(m,p,feature(f,payload))
                    gates={k:admissible(pred,risk,limits,k) for k in pred}
                    gates["strain_risk_gate"]=admissible(pred,risk,limits,"msd_strain",True)
                    chart={"chart_id":cid,"chart_key":p["chart_key"],"analysis_rate":rate}
                    pb=pbs.get((p["chart_key"],rate_key(rate)));gains={}
                    # Same cells for both accuracy models, independent of
                    # admission. Gate changes selection only, not gain.
                    for arm in ("msd_strain","presence_context"):
                        gains[arm]=gain(service,root,grids,prepared,chart,pb,pred[arm]["distribution"],cache,checks)
                    check();checks.append(check)
                    row.update(status="ok",msds=msds,pb=pb,risk=risk,models=pred,gates=gates,gains=gains)
                    counts["ok"]+=1
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError,RuntimeError,NotImplementedError,IndexError) as e:
                    row={"rate":rate,"status":"unavailable","reason":str(e)};counts["unavailable"]+=1
                result["rates"].append(row)
            result["selection"]={}
            for name,arm in (("strain","msd_strain"),("strain_risk_gate","msd_strain"),("presence_context","presence_context")):
                gate="msd_strain" if name=="strain" else name
                ready=[x for x in result["rates"] if x["status"]=="ok" and x["gates"][gate]
                       and x["gains"][arm]["expected_gain"] is not None and x["gains"][arm]["expected_gain"]>0]
                best=max(ready,key=lambda x:(x["gains"][arm]["expected_gain"],-x["gains"][arm]["unresolved_mass"],x["rate"])) if ready else None
                result["selection"][name]=None if best is None else {"rate":best["rate"],"known_expected_contribution":best["gains"][arm]["expected_gain"],
                    "unresolved_mass":best["gains"][arm]["unresolved_mass"],"point":best["models"][arm]["point"]}
            out.append(result);print("Envelope gain:",result["title"],flush=True)
    return {"counts":dict(counts),"excluded_candidate_keys":len(held),"policy":limits,"charts":out,
            "notes":"Current reconciled baseline; exact weighted empirical native gain on 10 historical R23 charts only. Ranking by known contribution, not full expectation when unresolved mass >0. No completion probability or prospective validation."}

def audit(a):
    tick=perf_counter();before=file_hash(a.db);pid=feature_identity();analyzer=Analyzer(a.analyzer)
    original=bound_json(a.r26_report,R26_SHA);raw=bound_json(a.r26_cache,R26_CACHE_SHA)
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
    if len(replays)!=len(replay_rows):raise ValueError("Duplicate replay keys")
    checks=[];hashes={};features={}
    with exclusive(update_lock(a.db)),readonly(a.db,check=True) as db:
        db.execute("BEGIN");config,root,engine,sha=lib.config_root(a.db);token=installed_token(root);native=cache_metadata(root)
        scores,prepared,proof,path,token,verify_rating=reconcile(db,root,config,sha,a.rating_folder,native=native,inventory_token=token)
        if proof["profile_sha256"]!=original["rating"]["profile_sha256"] or prepared.before!=original["rating"]["reconstructed"]:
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
            _,check=prepare_group(root,item,v,[({"analysis_rate":rate},.93)]);checks.append(check);matched.add(ck)
            for p in plays:
                sk=p["score_key"];features[sk]=feature(o["features"],e["payload"])
                if sk in replays:
                    rp=safe_path(root,"ReplaysV2",sk);h=file_hash(rp)
                    if h!=replays[sk]["replay_sha256"] or p["chart_key"]!=replays[sk]["chart_key"]:raise ValueError("Replay evidence changed")
                    hashes[rp]=h
            if i%200==0 or i==len(groups):print("Verified cached cells",i,"/",len(groups),flush=True)
        if matched!=set(leo) or len(history)!=original["history_rows"] or not set(replays)<=features.keys():
            raise ValueError("R26 history differs")
        print("Paired chronological envelope backtest",flush=True)
        result=backtest(history,features,replays,original)
        rec=candidate_audit(a,root,config,engine,sha,grids,prepared,scores,history,features,replays,analyzer,old,leo,pid,checks,r23)
        for check in checks:check()
        verify_primary_records(snap["path"],snap["ns"],snap["primary"],snap["token"])
        if overlay.load(a.db,root,config,sha)!=snap["recovered"] or live.load(a.db,root,config,sha)!=snap["live"]:raise ValueError("Geometry changed")
        for x in excluded.values():
            if file_hash(Path(x["source_identity"]["source"]))!=x["source_identity"]["source_sha256"]:raise ValueError("Execution source changed")
        if any(file_hash(p)!=h for p,h in hashes.items()):raise ValueError("Replay changed")
        analyzer.verify();verify_rating()
        if (installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"] or file_hash(a.db)!=before or file_hash(a.coverage)!=ch
            or file_hash(a.r25_cache)!=original["r25_cache_sha256"] or file_hash(a.r25_report)!=original["r25_report_sha256"]
            or file_hash(a.r26_report)!=R26_SHA or file_hash(a.r26_cache)!=R26_CACHE_SHA or file_hash(a.recommendations)!=R23_SHA):
            raise ValueError("Evidence changed")
    return {"kind":KIND,"passed":bool(result["rows"]) and rec["counts"].get("unavailable",0)==0,
            "production_rating_changed":False,"default_model_changed":False,"rating":proof,
            "history_rows":len(history),"replay_rows":len(replays),"verified_cells":len(matched),"r26_report_sha256":R26_SHA,"r26_cache_sha256":R26_CACHE_SHA,
            "backtest":result,"candidate_gain":rec,"seconds":perf_counter()-tick,
            "notes":"Retrospective research; no full-library recommendation search. Context uses chart-level strain and duration, not local strain. Risk and accuracy models do not estimate completion."}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","coverage","rating-folder","r25-report","r25-cache","r26-report","r26-cache","analyzer","recommendations","output"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError,ImportError) as e:r={"kind":KIND,"passed":False,"reason":str(e)}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode());print("Execution envelope:",r["passed"],flush=True)
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
