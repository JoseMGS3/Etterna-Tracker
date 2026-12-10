"""Descriptive follow-up to an already completed R23 allocation audit.

This is NOT the frozen prospective-gain protocol: prior installed score keys,
distribution hashes and sampled scenarios are not a full frozen XML inventory,
forecast distribution, or prior rating reconstruction. Report all matched saved
scores and first eligible observed accuracy per exact chart/rate.
"""
import argparse
from collections import Counter,defaultdict
import json
from pathlib import Path
from statistics import mean
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_insights import timestamp,clean_model_score
from tracker.desktop_charts import local_simfile
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from . import native_mina_live_geometry as live
from . import native_mina_legacy_overlay as overlay
from .native_mina_desktop_gain import (prepare_baseline,read_baseline_scores,current_grids,
    personal_rows,installed_token,verify_primary_records)
from .native_mina_execution_filter import exclusions
from .native_mina_rating import rate_key
from .native_mina_export import digest,write_new

def audit(dbpath,report_path,sha256,coverage,after):
    before=file_hash(report_path);db_before=file_hash(dbpath)
    if before!=sha256.lower():raise ValueError("Original allocation report SHA-256 differs")
    report=json.loads(report_path.read_text(encoding="utf-8"))
    if report.get("kind")!="native527_allocation_audit_v1" or report.get("passed") is not True:
        raise ValueError("Successful original allocation report required")
    ev=report["evidence"];prior=set(ev["prior_score_keys"])
    if len(prior)!=len(ev["prior_score_keys"]):raise ValueError("Duplicate prior keys")
    cut=timestamp(after)
    if cut is None or cut<=timestamp(ev["history_cutoff"]):raise ValueError("Invalid local after time")
    forecasts=defaultdict(dict)
    for name,case in report["cases"].items():
        for r in case["rows"]:
            k=(r["chart_key"],rate_key(r["rate"]))
            if name in forecasts[k]:raise ValueError("Duplicate forecast cell")
            forecasts[k][name]=r
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=lib.config_root(dbpath);token=installed_token(root);native=cache_metadata(root)
        scores,prepared,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token)
        if sha!=ev["engine_sha256"]:raise ValueError("Engine changed")
        if proof["profile_sha256"]==ev["profile_sha256"]:raise ValueError("Profile unchanged; save Etterna and Reload")
        current={s["score_key"]:s for s in scores}
        if len(current)!=len(scores) or not prior<=set(current):raise ValueError("Prior installed score inventory differs")
        xml,_=read_baseline_scores(path)
        excluded,h=exclusions(db,root,path,proof["profile_sha256"],scores,coverage)
        snap={};grids,_,_,_=current_grids(dbpath,root,config,sha,native=native,snapshot=snap,use_live_geometry=True)
        fingerprint=digest(lib.encode(sorted((cid,v) for cid,(_,v) in grids.items())))
        linked={p["score_key"]:p for p in personal_rows(db,grids,scores)}
        counts=Counter();rows=[];checks={}
        for s in xml:
            if s.score_key in prior:continue
            when=timestamp(s.date_time)
            if when is None or when<=cut:continue
            counts["saved_scores_after_cutoff_not_in_prior"]+=1
            k=(s.chart_key,rate_key(s.rate))
            if k not in forecasts:counts["not_recommended_cell"]+=1;continue
            srow=current.get(s.score_key);p=linked.get(s.score_key)
            models=forecasts[k];first=next(iter(models.values()))
            row={"score_key":s.score_key,"chart_key":s.chart_key,"rate":s.rate,
                 "date_time":s.date_time,"title":first["title"],"pack":first["pack"],
                 "current_ssr":srow["values"] if srow else None,"actual":srow["goal"] if srow else None,
                 "failed":srow["failed"] if srow else None,"eligible":False,"reason":None,
                 "models":{}}
            if not srow or p is None:row["reason"]="not_linked_or_ineligible_or_geometry_missing"
            elif s.score_key in excluded or not clean_model_score(p):row["reason"]="execution_or_clean_score_exclusion"
            else:
                cid=p["library_id"];item,v=grids[cid]
                source=local_simfile(root,item[0])
                if source is None or not lib.valid_result(root,source,item,v,strict=True):raise ValueError("Current source changed")
                checks[cid]=(item,v,source)
                for name,e in models.items():
                    if cid!=e["chart_id"] or p["msds"]!=e["msds"]:continue
                    row["models"][name]={"target":e["target"],"point_error_pp":100*(p["wife"]-e["target"]),
                        "expected_known_contribution":e["gain"],"unresolved_mass":e["mass"],
                        "msd":e["msds"],"distribution_sha256":e["distribution_sha256"]}
                row["eligible"]=bool(row["models"])
                if not row["eligible"]:row["reason"]="chart_variant_or_msd_differs"
            row["recommended_by"]=sorted(models)
            counts["eligible" if row["eligible"] else row["reason"]]+=1
            rows.append(row)
        rows.sort(key=lambda r:(r["date_time"],r["score_key"]))
        summaries={}
        for name in report["cases"]:
            groups=defaultdict(list)
            for r in rows:
                if name in r["models"]:groups[(r["chart_key"],rate_key(r["rate"]))].append(r)
            first=[];ambiguous=0;retries=0
            for group in groups.values():
                group.sort(key=lambda r:(timestamp(r["date_time"]),r["score_key"]))
                retries+=len(group)-1
                if len(group)>1 and timestamp(group[0]["date_time"])==timestamp(group[1]["date_time"]):
                    ambiguous+=1;continue
                first.append(group[0])
            errors=[r["models"][name]["point_error_pp"] for r in first]
            summaries[name]={"n":len(first),"additional_eligible_retries":retries,
                "ambiguous_first_cells":ambiguous,"first_score_keys":[r["score_key"] for r in first],
                "point_mae_pp":mean(map(abs,errors)) if errors else None,
                "actual_minus_prediction_pp":mean(errors) if errors else None}
        verify_primary_records(snap["path"],snap["ns"],snap["primary"],snap["token"])
        if overlay.load(dbpath,root,config,sha)!=snap["recovered"] or live.load(dbpath,root,config,sha)!=snap["live"]:raise ValueError("Overlay changed")
        for item,v,source in checks.values():
            if not lib.valid_result(root,source,item,v,strict=True):raise ValueError("Current source changed")
        for x in excluded.values():
            if file_hash(Path(x["source_identity"]["source"]))!=x["source_identity"]["source_sha256"]:raise ValueError("Execution source changed")
        if (file_hash(path)!=proof["profile_sha256"] or installed_token(root)!=token or
            file_hash(coverage)!=h or file_hash(report_path)!=before or file_hash(dbpath)!=db_before):
            raise ValueError("Evidence changed")
    return {"kind":"native527_allocation_observed_v1","passed":True,"informative":any(r["eligible"] for r in rows),
        "original_report_sha256":before,"previous_profile_sha256":ev["profile_sha256"],
        "current_profile_sha256":proof["profile_sha256"],"coverage_sha256":h,
        "after_local":after,"grid_fingerprint_matches":fingerprint==ev["grid_fingerprint"],
        "grid_charts":len(grids),"old_reconstructed_rating":ev["baseline"],"current_reconstructed_rating":prepared.before,
        "session_delta_not_attributed":{k:prepared.before[k]-ev["baseline"][k] for k in ev["baseline"]},
        "counts":dict(counts),"summaries":summaries,"rows":rows,
        "notes":"Descriptive saved-score follow-up. Local cutoff is supplied by user, not independently timestamped. Exact current ChartID/rate/MSD agreement is not frozen per-chart geometry proof. Prior keys cover installed score rows, not all prior XML. Missing/aborted attempts not observable. No full CRPS or realized marginal gain claim. Session delta includes all intervening plays."}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","report","coverage","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--report-sha256",required=True);p.add_argument("--after",required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a.db,a.report,a.report_sha256,a.coverage,a.after)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as e:r={"kind":"native527_allocation_observed_v1","passed":False,"reason":str(e)}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print("Observed audit:",r["passed"],"matched:",len(r.get("rows",[])),flush=True)
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
