"""R26 paired LeoBlack head-projection audit on the exact R25 snapshot."""
import argparse
from collections import Counter,defaultdict
import json
from pathlib import Path
from time import perf_counter
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_insights import clean_model_score,timestamp
from tracker.desktop_judgments import parse_v2
from tracker.replay_audit import read_text
from tracker.replay_evidence import safe_path
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from . import native_mina_live_geometry as live
from . import native_mina_legacy_overlay as overlay
from .native_mina_desktop_gain import personal_rows,current_grids,installed_token,verify_primary_records,grid_at
from .native_mina_reconciled_baseline import reconcile
from .native_mina_execution_filter import exclusions
from .native_mina_gain_batch import prepare_group
from .native_mina_pattern_audit import raw_mapping
from .native_mina_pattern_features import analyze as temporal
from .native_mina_temporal_model import fatigue
from .native_mina_temporal_audit import feature_identity,cache_key
from .native_mina_leoblack import Analyzer,canonical,REV
from .native_mina_leoblack_features import load_r25,interval_groups,vector,replay_bins,curves
from .native_mina_leoblack_model import ARMS,fit,predict,selection,backtest
from .native_mina_rating import rate_key
from .native_mina_export import digest,write_new

KIND="native527_leoblack_history_v1"
FEEDBACK={"Houkago Stride":"very_difficult","We Luv Lama":"very_difficult","We Hate Lama":"very_difficult","Mousou Express":"far_above_skill"}

def bound_json(path,sha):
    if file_hash(path)!=sha:raise ValueError("Evidence hash differs: "+str(path))
    return json.loads(path.read_text(encoding="utf-8"))

def analyze_cell(analyzer,rows,rate):
    report,found=analyzer.analyze(rows,rate)
    groups=interval_groups(found,report["duration_ms"])
    return report,groups,vector(report,groups)

def current_replay(root,p,old,anchors,groups,first,rate):
    # R25 already checked recorded totals for these exact replay bytes,
    # same profile and same geometry; recheck current head coordinates.
    path=safe_path(root,"ReplaysV2",p["score_key"]);h=file_hash(path)
    if h!=old["replay_sha256"]:raise ValueError("Replay differs from R25")
    events,_,_,_=parse_v2(read_text(path))
    head_events=[e for e in events if e[3]<=5]
    heads={(e[0],e[2]):e for e in head_events}
    if len(heads)!=len(head_events) or set(heads)!=set(anchors) or len(heads)!=old["heads"]:
        raise ValueError("Duplicate or nonmatching replay heads")
    result={"score_key":p["score_key"],"chart_key":p["chart_key"],"replay_sha256":h,"heads":len(heads),
            "bins":replay_bins(heads,anchors,groups,first,rate)}
    if file_hash(path)!=h:raise ValueError("Replay changed")
    return result,path

def recommendations(root,grids,history,features,analyzer,report,checks,engine,old,policy_id):
    candidates=report["cases"]["hybrid_both"]["recommendations"]
    held={r["chart_key"] for r in candidates}
    # No candidate ChartKey in selection, scaling, or model fit.
    train=[p for p in history if p["chart_key"] not in held]
    policy=selection(train,features);model=fit(train,features)
    out=[]
    for r in candidates:
        cid=r["chart_id"];result={"chart_id":cid,"chart_key":r["chart_key"],"title":r["title"],
                 "original_rate":r["rate"],"feedback":FEEDBACK.get(r["title"]),"rates":[]}
        for rate in sorted({.70,.75,.80,.85,.90,.95,1.,1.05,rate_key(r["rate"])/10000}):
            row={"rate":rate,"status":"unavailable"}
            try:
                item,v=grids[cid];msds=grid_at(v,rate)
                if msds is None:raise ValueError("No MSD grid")
                if rate_key(rate)==rate_key(r["rate"]) and msds!=r["msds"]:raise ValueError("R23 original MSD differs")
                commands,check=prepare_group(root,item,v,[({"analysis_rate":rate},.93)])
                rows=commands[0]["rows"];check()
                ck=cache_key(cid,v,rate,engine,policy_id);prior=old.get(ck)
                if prior is None:
                    f,series,_=temporal(rows,rate);f["fatigue"]=fatigue(rows,rate,series);f.pop("seconds",None)
                else:f=prior["features"]
                leo,groups,vec=analyze_cell(analyzer,rows,rate)
                dominant=max((k for k in msds if k!="Overall"),key=msds.get)
                p={"chart_key":r["chart_key"],"rate":rate,"msds":msds,"dominant":dominant}
                models=predict(model,p,{"temporal":f,"leo_vector":vec})
                a=policy["global"];b=policy["skills"].get(dominant,{}).get("arm",a)
                models["nested_global"]=dict(models[a],selected_arm=a)
                models["nested_skill"]=dict(models[b],selected_arm=b)
                for k,m in models.items():
                    arm=m.get("selected_arm",k)
                    m["supported"]=m["nearest_distance"]<=policy["distance_p95"][arm]
                    m["passes_rate_rule"]=m["supported"] and m["probabilities"]["0.9"]>=.7 and m["probabilities"]["0.93"]>=.5
                row.update(status="ok",msds=msds,dominant=dominant,models=models,leo=leo["top_five"],
                           ethan_sr=f["strain"]["sr"],strain_p95=f["strain"]["raw"]["p95"])
                check();checks.append(check)
            except (OSError,ValueError,KeyError,TypeError,ArithmeticError,RuntimeError,NotImplementedError,IndexError) as e:
                row={"rate":rate,"status":"unavailable","reason":str(e)}
            result["rates"].append(row)
        result["selected_rates"]={}
        for a in (*ARMS,"nested_global","nested_skill"):
            ready=[x["rate"] for x in result["rates"] if x["status"]=="ok" and x["models"][a]["passes_rate_rule"]]
            result["selected_rates"][a]=max(ready) if ready else None
        out.append(result)
    return {"excluded_candidate_keys":len(held),"selection":policy,"charts":out,
            "notes":"Same R23 recommendations as case study. Candidate ChartKeys excluded from all training. Highest tested rate with predicted P90>=.7/P93>=.5 and inner distance P95 support. Fixed heuristic, no rating gain or causal counterfactual claim. Feedback not used to fit."}

def audit(a):
    tick=perf_counter();before=file_hash(a.db);analyzer=Analyzer(a.analyzer);pid=feature_identity()
    original=bound_json(a.r25_report,a.r25_report_sha256)
    if original["kind"]!="native527_temporal_history_v1" or original["passed"] is not True or original["feature_identity"]!=pid:
        raise ValueError("Exact successful R25 report required")
    if original["coverage_sha256"]!=file_hash(a.coverage):raise ValueError("Coverage differs from R25")
    cache_sha=original["feature_cache_sha256"]
    old,corrected=load_r25(a.r25_cache,cache_sha,pid)
    r23=bound_json(a.recommendations,a.recommendations_sha256) if a.recommendations else None
    if r23 and (r23["kind"]!="native527_allocation_audit_v1" or r23["passed"] is not True):raise ValueError("Successful R23 allocation report required")
    old_replays={r["score_key"]:r for r in original["replays"] if r["status"]=="exact_current_heads_and_recorded_totals"}
    counts=Counter();replay_counts=Counter();failures=[];replay_failures=[];features={};cells={};checks=[];replay_rows=[];replay_hashes={}
    with exclusive(update_lock(a.db)),readonly(a.db,check=True) as db:
        db.execute("BEGIN");config,root,engine,sha=lib.config_root(a.db);token=installed_token(root);native=cache_metadata(root)
        scores,prepared,proof,path,token,verify_rating=reconcile(db,root,config,sha,a.rating_folder,native=native,inventory_token=token)
        if proof["profile_sha256"]!=original["rating"]["profile_sha256"] or prepared.before!=original["rating"]["reconstructed"]:
            raise ValueError("Profile or rating differs from R25")
        excluded,ch=exclusions(db,root,path,proof["profile_sha256"],scores,a.coverage)
        snap={};grids,_,_,_=current_grids(a.db,root,config,sha,native=native,snapshot=snap,use_live_geometry=True)
        grid=digest(lib.encode(sorted((cid,v) for cid,(_,v) in grids.items())))
        if grid!=original["grid_fingerprint"]:raise ValueError("Geometry snapshot differs from R25")
        history=[p for p in personal_rows(db,grids,scores) if p["score_key"] not in excluded and clean_model_score(p)
                 and timestamp(p.get("date_time")) is not None and 0<=p["wife"]<=1]
        groups=defaultdict(list)
        for p in history:groups[(p["library_id"],rate_key(p["rate"]))].append(p)
        if len(history)!=original["history_rows"] or len(groups)!=original["requested_cells"] or len(old)!=len(groups):
            raise ValueError("History/feature cohort differs from R25")
        matched=set()
        for i,((cid,key),plays) in enumerate(sorted(groups.items()),1):
            rate=key/10000;item,v=grids[cid]
            ck=cache_key(cid,v,rate,sha,pid);cached=old.get(ck)
            if (cached is None or cached["chart_id"]!=cid or cached["rate"]!=rate or cached["geometry_sha256"]!=v["rows_sha256"]
                or cached["chart_key"]!=plays[0]["chart_key"]):raise ValueError("R25 cached geometry identity differs")
            matched.add(ck);counts["r25_cache_hits"]+=1
            try:
                commands,check=prepare_group(root,item,v,[({"analysis_rate":rate},.93)])
                rows=commands[0]["rows"];check()
                report,iv,vec=analyze_cell(analyzer,rows,rate)
                payload={"report":report,"vector":vec,"interval_groups":[{"pattern":k[0],"bpm_bin":k[1],"mixed":k[2],"intervals":xs} for k,xs in iv.items()]}
                cell={"chart_id":cid,"chart_key":plays[0]["chart_key"],"rate":rate,"geometry_sha256":v["rows_sha256"],
                      "r25_payload_sha256":cached["payload_sha256"],"payload":payload,"payload_sha256":digest(canonical(payload))}
                local_replays=[]
                if a.replays:
                    eligible=[p for p in plays if p["score_key"] in old_replays]
                    if eligible:
                        try:anchors=raw_mapping(root,item,v,rows)
                        except (OSError,ValueError,KeyError,TypeError,ArithmeticError,NotImplementedError) as e:
                            anchors=None;mapping_reason=str(e)
                        for p in eligible:
                            try:
                                if anchors is None:raise ValueError(mapping_reason)
                                result,rp=current_replay(root,p,old_replays[p["score_key"]],anchors,iv,rows[0][1]*1000/rate,rate)
                                local_replays.append(result);replay_hashes[rp]=result["replay_sha256"]
                            except (OSError,ValueError,KeyError,TypeError,ArithmeticError,NotImplementedError) as e:
                                replay_failures.append({"score_key":p["score_key"],"reason":str(e)});replay_counts["unavailable"]+=1
                check();checks.append(check);cells[ck]=cell
                for p in plays:features[p["score_key"]]={"temporal":cached["features"],"leo_vector":vec}
                replay_rows+=local_replays;replay_counts["ok"]+=len(local_replays)
                counts["ok"]+=1;counts["empty_clusters"]+=not bool(report["clusters"])
            except (OSError,ValueError,KeyError,TypeError,ArithmeticError,RuntimeError,NotImplementedError,IndexError) as e:
                failures.append({"chart_id":cid,"rate":rate,"reason":str(e),"scores":len(plays)});counts["unavailable"]+=1
            if i%100==0 or i==len(groups):print("LeoBlack cells",i,"/",len(groups),"ok",len(cells),flush=True)
        if matched!=set(old):raise ValueError("Incomplete R25 cache inventory")
        result=backtest(history,features)
        old_rows={r["score_key"]:r for r in original["backtest"]["rows"]}
        new_rows={r["score_key"]:r for r in result["rows"]}
        shared=old_rows.keys()&new_rows.keys()
        mismatch=[{"score_key":k,"arm":arm} for k in sorted(shared) for arm in ("msd","msd_bpm","msd_strain","msd_strain_fatigue","combined")
                  if old_rows[k]["models"][arm]!=new_rows[k]["models"][arm]]
        same_cohort=len(features)==len(history) and shared==old_rows.keys()==new_rows.keys()
        if same_cohort and mismatch:raise ValueError("Original R25 control forecasts changed on identical cohort")
        rec=recommendations(root,grids,history,features,analyzer,r23,checks,sha,old,pid) if r23 else None
        for check in checks:check()
        verify_primary_records(snap["path"],snap["ns"],snap["primary"],snap["token"])
        if overlay.load(a.db,root,config,sha)!=snap["recovered"] or live.load(a.db,root,config,sha)!=snap["live"]:raise ValueError("Geometry changed")
        for x in excluded.values():
            if file_hash(Path(x["source_identity"]["source"]))!=x["source_identity"]["source_sha256"]:raise ValueError("Execution source changed")
        if any(file_hash(p)!=h for p,h in replay_hashes.items()):raise ValueError("Replay changed")
        analyzer.verify();verify_rating()
        if (installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"] or file_hash(a.db)!=before
            or file_hash(a.coverage)!=ch or file_hash(a.r25_cache)!=cache_sha or file_hash(a.r25_report)!=a.r25_report_sha256
            or (r23 and file_hash(a.recommendations)!=a.recommendations_sha256)):
            raise ValueError("Evidence changed")
    out={"kind":KIND,"passed":bool(result["rows"]),"production_rating_changed":False,"default_model_changed":False,
         "analyzer":analyzer.proof,"r25_cache_sha256":cache_sha,"r25_histogram_hashes_corrected":corrected,
         "r25_report_sha256":a.r25_report_sha256,"rating":proof,"grid_fingerprint":grid,"grid_charts":len(grids),
         "history_rows":len(history),"feature_complete_scores":len(features),"feature_cells":len(cells),
         "counts":dict(counts),"failures":failures,"backtest":result,
         "control_parity":{"same_cohort":same_cohort,"shared_observations":len(shared),"changed_common":mismatch},
         "replay_counts":dict(replay_counts),"r25_eligible_replays":len(old_replays),"replay_failures":replay_failures,
         "replay_curves":curves(replay_rows),"replay_rows":replay_rows,"recommendation_rates":rec,
         "seconds":perf_counter()-tick,"notes":"Original LeoBlack source, head-only projection of verified Etterna timing. LN tails/bodies/SV omitted. Actual-rate clustering recomputed; not full website parity. Overlapping pattern bins are not disjoint; replay curves are descriptive. No gain computation, no production activation."}
    cache={"kind":KIND,"passed":out["passed"],"analyzer":analyzer.proof,"r25_cache_sha256":cache_sha,"grid_fingerprint":grid,"cells":cells}
    return out,cache

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","coverage","rating-folder","r25-report","r25-cache","analyzer","output","leo-cache"):
        p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--r25-report-sha256",required=True)
    p.add_argument("--recommendations",type=Path);p.add_argument("--recommendations-sha256")
    p.add_argument("--replays",action="store_true");a=p.parse_args()
    if bool(a.recommendations)!=bool(a.recommendations_sha256):p.error("Recommendation report and SHA required together")
    if a.output.exists() or a.leo_cache.exists() or a.output.resolve()==a.leo_cache.resolve():raise FileExistsError("New distinct output paths required")
    try:
        r,c=audit(a);write_new(a.leo_cache,canonical(c));r["leo_cache_sha256"]=file_hash(a.leo_cache)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError,ImportError) as e:r={"kind":KIND,"passed":False,"reason":str(e)}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode());print("LeoBlack audit:",r["passed"],flush=True)
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
