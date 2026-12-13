"""Experimental Expected Gain reranking of a fixed positive Impact v3 shortlist.

Real MinaCalc multi-goal projections with native PB/top-two re-selection.
No extrapolation below the supported gain domain, no score/rating writes.
5/9/19 results are quadrature approximations, not calibrated PB odds.
"""
import argparse
from datetime import timedelta
import json
import math
from pathlib import Path
from statistics import mean
from time import perf_counter
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_charts import recommend_options,local_simfile
from tracker.desktop_insights import timestamp,build_personal_model
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from . import native_mina_live_geometry as live
from . import native_mina_legacy_overlay as overlay
from .native_mina_desktop_gain import (recommend,prepare_baseline,current_grids,personal_rows,installed_token,
    verify_primary_records,cached_counterfactual)
from .native_mina_gain_batch import prepare_group,run_commands
from .native_mina_service import NativeMinaService,commands_for
from .native_mina_export import f32,digest,write_new
from .native_mina_rating import rate_key
from .native_mina_probability_v2 import calibration,support,forecast,scenario_points,quantile
from .native_mina_offset_backtest import hybrid
from .native_mina_accuracy_hybrid import target
from .native_mina_execution_filter import exclusions

COUNTS=(5,9,19)
def aggregate(points,answers):
    if len(points)!=len(answers) or not points or abs(sum(p["probability"] for p in points)-1)>1e-9:
        raise ValueError("Incomplete weighted gain")
    if any(not math.isfinite(x["gain"]) for x in answers):raise ValueError("Non-finite gain")
    scenarios=[dict(p,**v) for p,v in zip(points,answers)]
    return {"expected_gain":math.fsum(p["probability"]*p["gain"] for p in scenarios),
        "positive_gain_mass":math.fsum(p["probability"] for p in scenarios if p["gain"]>0),
        "negative_gain_mass":math.fsum(p["probability"] for p in scenarios if p["gain"]<0),
        "min_sampled_gain":min(p["gain"] for p in scenarios),"max_sampled_gain":max(p["gain"] for p in scenarios),
        "scenarios":scenarios}

def scenario_projection(service,root,item,v,chart,dist,prepared,pb):
    # Prepare exact source once. Every batch still receives pre/post source
    # validation. Multi-goal command preserves each original goal for PB
    # selection even when effective MinaCalc accuracy caps at .965.
    points={n:scenario_points(dist,n) for n in COUNTS}
    unsupported=[p for group in points.values() for p in group if f32(p["accuracy"])<=f32(.8) and (pb is None or f32(p["accuracy"])>pb)]
    if unsupported:raise ValueError("Positive-PB scenario outside supported gain domain; mass not discarded")
    t=perf_counter()
    base,check=prepare_group(root,item,v,[(chart,.93)],session=True)
    prep=perf_counter()-t
    out={}
    # Retain separately measured multi-goal commands for each size. Their
    # cache keys differ, and timing is sequential, not a controlled A/B.
    for n,group in points.items():
        t=perf_counter();check()
        goals=sorted({f32(p["accuracy"]) for p in group if pb is None or f32(p["accuracy"])>pb})
        projected={}
        engine_seconds=0.
        if goals:
            commands=commands_for(base[0]["rows"],[{"command":"ssr","rate":chart["analysis_rate"],"goals":goals}])
            t0=perf_counter()
            answers=run_commands(service,commands)[0]["rows"]
            engine_seconds=perf_counter()-t0
            for goal,row in zip(goals,answers):
                p,_=cached_counterfactual(prepared,chart,goal,row["values"],enabled=True)
                if p["status"]!="projected":raise ValueError("Unexpected PB projection result")
                # Preserve negative rating changes and unselected replacement
                # consequences; do not clamp gains or discard low outcomes.
                projected[goal]={"gain":p["delta"]["Overall"],"effective_goal":row["effective_goal"],
                                 "selected":p["selected"],"status":p["status"],"potential_ssr":row["values"]["Overall"]}
        check()
        values=[projected[f32(p["accuracy"])] if f32(p["accuracy"]) in projected else
                {"gain":0.,"status":"not_pb_improvement","selected":False,"effective_goal":None,"potential_ssr":None} for p in group]
        out[str(n)]=dict(aggregate(group,values),unique_projected_goals=len(goals),
                         engine_seconds=engine_seconds,elapsed_seconds=perf_counter()-t)
    return out,prep,check

def audit(dbpath,coverage,limit,budget,mode):
    start=perf_counter()
    options=recommend_options({"tab":"ssr_gain","mode":"native","pool":"Overall","min_rate":95,"max_rate":105,"limit":24})
    with readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        shortlist=recommend(dbpath,db,options,candidate_budget=budget,multichart=True,impact_v3=True,use_live_geometry=True,audit_grids=True)
    if shortlist.get("gain_blocked") or not shortlist.get("items"):raise ValueError(shortlist.get("reason") or "No positive v3 candidates")
    shortlist_time=perf_counter()-start
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=lib.config_root(dbpath);token=installed_token(root);native=cache_metadata(root)
        scores,prepared,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token)
        if shortlist["gain_baseline_proof"]["profile_sha256"]!=proof["profile_sha256"]:raise ValueError("Shortlist profile changed")
        excluded,coverage_hash=exclusions(db,root,path,proof["profile_sha256"],scores,coverage)
        snapshot={}
        grids,_,equivalent,_=current_grids(dbpath,root,config,sha,native=native,use_live_geometry=True,snapshot=snapshot)
        if digest(lib.encode(sorted((cid,v) for cid,(_,v) in grids.items())))!=shortlist["gain_grid_fingerprint"]:raise ValueError("Shortlist geometry changed")
        history=[p for p in personal_rows(db,grids,scores) if p["score_key"] not in excluded]
        cutoff=max(t for p in history if (t:=timestamp(p.get("date_time"))) is not None)+timedelta(microseconds=1)
        cal,inner=calibration(history,cutoff)
        if not support(cal,50,30):raise ValueError("Insufficient probability calibration support")
        model=build_personal_model(history)["native"]
        pbs={(s["chart_key"],rate_key(s["rate"])):s["goal"] for s in scores if s["pb"]}
        candidates=[];checks=[];prepare_seconds=0.
        with NativeMinaService(dbpath,config,engine=engine,timeout=30,evict=True) as service:
            for candidate in shortlist["items"][:limit]:
                chart=candidate["chart"];item,v=grids[chart["chart_id"]]
                entry={"chart":chart,"point_v3_target":candidate["target_accuracy"],"point_v3_gain":candidate["rating_gain"]}
                try:
                    p=dict(chart,rate=chart["analysis_rate"]);goal=target(hybrid(model,p))
                    if goal is None:raise ValueError("No supported filtered v3 estimate")
                    dist,diag=forecast(goal,p,cal,cutoff,mode)
                    results,prep,check=scenario_projection(service,root,item,v,chart,dist,prepared,pbs.get((chart["chart_key"],rate_key(chart["analysis_rate"]))))
                    checks.append(check);prepare_seconds+=prep
                    entry.update(status="projected",filtered_v3_target=goal,distribution=diag,
                                 p10=quantile(dist,.1),p90=quantile(dist,.9),results=results)
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:
                    entry.update(status="unavailable",reason=str(exc)[:300])
                    if "engine" in str(exc).lower() or "cache" in str(exc).lower():raise
                candidates.append(entry)
            service._check()
        for check in checks:check()
        verify_primary_records(snapshot["path"],snapshot["ns"],snapshot["primary"],snapshot["token"])
        if overlay.load(dbpath,root,config,sha)!=snapshot["recovered"] or live.load(dbpath,root,config,sha)!=snapshot["live"]:raise ValueError("Overlay changed")
        for members in equivalent.values():
            for cid in members:
                item,v=grids[cid];source=local_simfile(root,item[0])
                if source is None or not lib.valid_result(root,source,item,v,strict=True):raise ValueError("Equivalent source changed")
        for x in excluded.values():
            if file_hash(Path(x["source_identity"]["source"]))!=x["source_identity"]["source_sha256"]:raise ValueError("Excluded execution source changed")
        if file_hash(path)!=proof["profile_sha256"] or installed_token(root)!=token or file_hash(coverage)!=coverage_hash:raise ValueError("Profile, inventory or coverage changed")
    valid=[c for c in candidates if c["status"]=="projected"]
    rankings={str(n):[c["chart"]["chart_id"] for c in sorted(valid,key=lambda c:(-c["results"][str(n)]["expected_gain"],c["chart"]["chart_id"]))] for n in COUNTS}
    metrics={}
    for n in COUNTS:
        k=str(n);err=[abs(c["results"][k]["expected_gain"]-c["results"]["19"]["expected_gain"]) for c in valid]
        metrics[k]={"mean_abs_difference_vs_19":mean(err) if err else None,"max_abs_difference_vs_19":max(err) if err else None,
            "engine_seconds":sum(c["results"][k]["engine_seconds"] for c in valid),
            "elapsed_seconds":sum(c["results"][k]["elapsed_seconds"] for c in valid),
            "unique_projected_goals":sum(c["results"][k]["unique_projected_goals"] for c in valid),
            "top5_overlap_vs_19":len(set(rankings[k][:5])&set(rankings["19"][:5]))}
    return {"kind":"native527_expected_gain_experiment_v1","passed":bool(valid),"all_candidates_projected":len(valid)==len(candidates),
        "production_rating_changed":False,"model_changed":False,"profile_sha256":proof["profile_sha256"],"engine_sha256":sha,
        "coverage_sha256":coverage_hash,"grid_fingerprint":shortlist["gain_grid_fingerprint"],"baseline":prepared.before,
        "mode":mode,"calibration_residuals":len(cal),"calibration_keys":len({r["chart_key"] for r in cal}),"inner":inner,
        "excluded_execution_scores":list(excluded),"shortlist_seconds":shortlist_time,"prepare_seconds":prepare_seconds,
        "point_shortlist_candidates":shortlist["gain_candidates"],"point_shortlist_evaluated":shortlist["gain_evaluated"],
        "point_shortlist_truncated":shortlist["gain_truncated"],"projected_candidates":len(valid),"requested_candidates":len(candidates),
        "metrics":metrics,"rankings":rankings,"candidates":candidates,"elapsed_seconds":perf_counter()-start,
        "notes":"Fixed positive v3 shortlist only; missed candidates may have positive expected gain. Global residual default; other v2 modes are exploratory. Equal-weight quadrature, conditional on eligible observed scores, not a probability of starting/finishing a song or obtaining a PB. 19 points is a comparison, not ground truth. Unsupported scenarios invalidate a candidate instead of renormalizing."}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("db","coverage","output"):p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--limit",type=int,choices=range(1,25),default=12)
    p.add_argument("--candidate-budget",type=int,choices=(24,96),default=96)
    p.add_argument("--mode",choices=("global","skill","local","recent","local_recent","logit"),default="global")
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a.db,a.coverage,a.limit,a.candidate_budget,a.mode)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:r={"kind":"native527_expected_gain_experiment_v1","passed":False,"reason":str(exc),"production_rating_changed":False}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in r.items() if k!="candidates"},indent=2))
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
