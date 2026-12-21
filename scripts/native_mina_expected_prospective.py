"""Evaluate a frozen, locally preserved Expected Gain forecast after Reload.

First new eligible linked score per predicted ChartKey/exact rate. This is
conditional accuracy validation, not all attempts and not realized gain.
"""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
from statistics import mean
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_charts import local_simfile
from tracker.desktop_insights import timestamp,clean_model_score
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from . import native_mina_live_geometry as live
from . import native_mina_legacy_overlay as overlay
from .native_mina_desktop_gain import prepare_baseline,read_baseline_scores,current_grids,personal_rows,installed_token,verify_primary_records
from .native_mina_execution_filter import exclusions
from .native_mina_expected_adaptive import POLICY,pb_mass
from .native_mina_probability_v2 import crps,quantile
from .native_mina_rating import rate_key
from .native_mina_export import f32,write_new

def evaluate_distribution(dist,actual,pb):
    if not dist or any(not (0<=x<=1 and w>=0 and math.isfinite(w)) for x,w in dist) or abs(math.fsum(w for _,w in dist)-1)>1e-8:
        raise ValueError("Invalid frozen distribution")
    dist=sorted(dist)
    p=pb_mass(dist,pb)
    outcome=None if pb is None else f32(actual)>pb
    return {"crps_pp":100*crps(dist,actual),"median_error_pp":100*(quantile(dist,.5)-actual),
        "inside_80_interval":quantile(dist,.1)<=actual<=quantile(dist,.9),
        "pb_threshold_mass":p,"exceeded_frozen_pb":outcome,"pb_brier":None if p is None else (p-outcome)**2}

def audit(dbpath,forecast_path,expected_hash,coverage):
    before=file_hash(forecast_path)
    if before!=expected_hash.lower():raise ValueError("Frozen forecast SHA-256 differs")
    report=json.loads(forecast_path.read_text(encoding="utf-8"))
    frozen=report.get("frozen")
    if report.get("kind")!=POLICY or report.get("passed") is not True or not isinstance(frozen,dict):
        raise ValueError("Successful frozen Expected Gain CLI report required")
    cut=timestamp(frozen["created_local"])
    if cut is None:raise ValueError("Missing local freeze time")
    old=frozen["all_prior_score_keys"]
    if len(old)!=len(set(old)):raise ValueError("Duplicate prior score identities")
    prior=set(old)
    forecasts={}
    for e in report["candidates"]:
        k=(e["chart"]["chart_key"],rate_key(e["chart"]["analysis_rate"]))
        if k in forecasts:raise ValueError("Duplicate forecast cell")
        forecasts[k]=e
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=lib.config_root(dbpath);token=installed_token(root);native=cache_metadata(root)
        scores,_,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token)
        if (str(root)!=frozen["root"] or str(path)!=frozen["profile_path"] or sha!=frozen["engine_sha256"]
            or sha!=report["engine_sha256"] or proof["profile_sha256"]==report["profile_sha256"]):
            raise ValueError("Expected same installation, profile path and engine with updated profile")
        xml,_=read_baseline_scores(path);current={s.score_key:s for s in xml}
        if len(current)!=len(xml) or not prior<=set(current):raise ValueError("Prior XML score inventory no longer present")
        excluded,coverage_hash=exclusions(db,root,path,proof["profile_sha256"],scores,coverage)
        snap={};grids,_,_,_=current_grids(dbpath,root,config,sha,native=native,use_live_geometry=True,snapshot=snap)
        linked={p["score_key"]:p for p in personal_rows(db,grids,scores)}
        new=[s for k,s in current.items() if k not in prior];counts=Counter();observed={};checks={}
        for s in new:
            when=timestamp(s.date_time)
            if when is None or when<=cut:counts["not_after_local_freeze"]+=1;continue
            k=(s.chart_key,rate_key(s.rate))
            if k not in forecasts:counts["not_forecast_cell"]+=1;continue
            p=linked.get(s.score_key);e=forecasts[k]
            if p is None or not clean_model_score(p) or s.score_key in excluded:
                counts["forecast_cell_not_eligible_or_linked"]+=1;continue
            if p.get("variant_key")!=e["geometry"]["variant_key"] or p.get("library_id")!=e["chart"]["chart_id"]:
                counts["variant_differs"]+=1;continue
            item,v=grids[p["library_id"]]
            if {x:v.get(x) for x in e["geometry"]}!=e["geometry"]:
                counts["geometry_differs"]+=1;continue
            source=local_simfile(root,item[0])
            if source is None or not lib.valid_result(root,source,item,v,strict=True):raise ValueError("Forecast source changed")
            checks[p["library_id"]]=(item,v,source)
            # Exclude cells with same earliest timestamp, because true order
            # is not recoverable from the saved wall clock.
            observed.setdefault(k,[]).append((when,s.score_key,p))
        rows=[]
        for k,group in sorted(observed.items()):
            group.sort(key=lambda x:(x[0],x[1]))
            if len(group)>1 and group[0][0]==group[1][0]:
                counts["ambiguous_first_eligible_timestamp"]+=1;continue
            _,_,p=group[0];e=forecasts[k];actual=p["wife"]
            models={m:evaluate_distribution(v["distribution"],actual,e["pb"]) for m,v in e["models"].items()
                    if v.get("adaptive_level",0)>0 and not v.get("errors")}
            if not models:counts["no_projected_forecast"]+=1;continue
            rows.append({"score_key":p["score_key"],"chart_key":p["chart_key"],"rate":p["rate"],"actual":actual,
                        "frozen_pb":e["pb"],"point_goal":e["goal"],"models":models})
            counts["additional_eligible_retries"]+=len(group)-1
        verify_primary_records(snap["path"],snap["ns"],snap["primary"],snap["token"])
        if overlay.load(dbpath,root,config,sha)!=snap["recovered"] or live.load(dbpath,root,config,sha)!=snap["live"]:raise ValueError("Overlay changed")
        for item,v,source in checks.values():
            if not lib.valid_result(root,source,item,v,strict=True):raise ValueError("Forecast source changed")
        if file_hash(path)!=proof["profile_sha256"] or installed_token(root)!=token or file_hash(coverage)!=coverage_hash or file_hash(forecast_path)!=before:
            raise ValueError("Profile or evidence changed")
    summaries={}
    for mode in report["modes"]:
        sample=[r for r in rows if mode in r["models"]];m=[r["models"][mode] for r in sample]
        pb=[x["pb_brier"] for x in m if x["pb_brier"] is not None]
        summaries[mode]={"n":len(m),"crps_pp":mean(x["crps_pp"] for x in m) if m else None,
            "point_mae_pp":100*mean(abs(r["actual"]-r["point_goal"]) for r in sample) if sample else None,
            "interval_80_coverage":mean(x["inside_80_interval"] for x in m) if m else None,
            "pb_threshold_n":len(pb),"pb_brier":mean(pb) if pb else None}
    return {"kind":"native527_expected_prospective_v1","passed":True,"informative":bool(rows),"production_rating_changed":False,
        "forecast_sha256":before,"previous_profile_sha256":report["profile_sha256"],"current_profile_sha256":proof["profile_sha256"],
        "new_xml_scores":len(new),"counts":dict(counts),"matched_cells":len(rows),"summaries":summaries,"rows":rows,
        "notes":"Local wall-clock and preserved SHA are not an independent timestamp. First observed eligible linked score per exact forecast cell, not first started attempt. PB event is exceeding the frozen threshold, not necessarily acquisition of a new PB after intervening plays. No causal claim of realized rating gain."}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("db","forecast","coverage","output"):p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--forecast-sha256",required=True);a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a.db,a.forecast,a.forecast_sha256,a.coverage)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:
        r={"kind":"native527_expected_prospective_v1","passed":False,"reason":str(exc)}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print(json.dumps(r,indent=2,allow_nan=False))
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
