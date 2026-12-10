"""Freeze opt-in Expected Gain before play; evaluate eligible new scores after Reload.

Per-score marginal gain uses the frozen rating inventory and actual saved SSRs.
Session-wide saved rating change is reported separately, never attributed to a chart.
"""
import argparse
from collections import defaultdict
import json
from time import perf_counter
from pathlib import Path
from statistics import mean
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_charts import recommend_options
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from .native_mina_desktop_gain import prepare_baseline,installed_token
from .native_mina_expected_adaptive import run_locked
from .native_mina_expected_prospective import audit as accuracy_audit
from .native_mina_rating import selection_variants,rate_key
from .native_mina_prepared_rating import PreparedGain
from .native_mina_low_counterfactual import compare
from .native_mina_export import SKILLS,f32,write_new

def freeze(dbpath,coverage,policy,budget):
    start=perf_counter();before=file_hash(dbpath)
    a=recommend_options({"tab":"ssr_gain","mode":"native","pool":"Overall","min_rate":95,"max_rate":105,"played":"all","gain_model":"expected"})
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        r=run_locked(dbpath,db,dict(a,expected_accuracy=policy),coverage,("logit",),"deep",budget,seconds=480,freeze=True,audit_grid_identity=True)
        if not r["passed"] or r["time_truncated"] or len(r["rankings"]["logit"])!=budget or len(r["candidates"])!=budget:
            raise ValueError("Incomplete freeze; no prospective cohort admitted")
        config,root,_,sha=lib.config_root(dbpath)
        scores,prepared,proof,path,token=prepare_baseline(db,root,config,native=cache_metadata(root),inventory_token=installed_token(root))
        if (proof["profile_sha256"]!=r["profile_sha256"] or sha!=r["engine_sha256"] or prepared.before!=r["baseline"]
                or sorted(s["score_key"] for s in scores)!=r["prior_score_keys"] or file_hash(coverage)!=r["coverage_sha256"]
                or file_hash(dbpath)!=before):raise ValueError("Freeze evidence changed")
        r["prospective_gain"]={"version":1,"accuracy_policy":policy,"scores":scores,"saved_rating":proof["saved"],
                               "db_sha256":before,"scope":"Frozen installed rating inventory; local SHA-256, not independent timestamp"}
        r["prospective_gain"]["freeze_seconds"]=perf_counter()-start
        return r

def unchanged_prior(old,current):
    by={s["score_key"]:s for s in current}
    if len(by)!=len(current) or len({s["score_key"] for s in old})!=len(old):raise ValueError("Duplicate score identity")
    for s in old:
        t=by.get(s["score_key"])
        if t is None or {k:v for k,v in s.items() if k!="pb"}!={k:v for k,v in t.items() if k!="pb"}:
            raise ValueError("Prior rating score changed or missing: "+s["score_key"])

def marginal(scores,prepared,s,e):
    if s["chart_key"]!=e["chart"]["chart_key"] or rate_key(s["rate"])!=rate_key(e["chart"]["analysis_rate"]):
        raise ValueError("Outcome identity differs")
    if not s["valid"] or s["failed"] or not s["no_cc"] or s["calc_version"]!=527 or s.get("ssr_source")=="xml_loader_default_zero":
        raise ValueError("Ineligible realized score")
    m=e["models"]["logit"];v=m["levels"][str(m["adaptive_level"])]
    out={"predicted_known_gain":v["expected_gain"],"unresolved_mass":v["unresolved_mass"],
         "predicted_complete_gain":v["expected_gain"] if v["complete_domain"] else None}
    if f32(s["goal"])<f32(.5):
        return dict(out,status="outside_experimental_realized_domain")
    try:r=compare(scores,prepared,s["chart_key"],s["rate"],s["goal"],s["values"])
    except NotImplementedError as exc:return dict(out,status="ambiguous",reason=str(exc))
    if not r["passed"]:raise ValueError("Frozen marginal reference mismatch")
    actual=r["delta"]["Overall"]
    return dict(out,status="compared",actual_isolated_gain=actual,actual_axes=r["delta"],
                pb_status=r["local"]["status"],selected=r["local"]["selected"],
                signed_error=None if out["predicted_complete_gain"] is None else out["predicted_complete_gain"]-actual)

def evaluate(dbpath,forecast_path,expected_hash,coverage):
    start=perf_counter()
    a=accuracy_audit(dbpath,forecast_path,expected_hash,coverage)
    if file_hash(forecast_path)!=expected_hash.lower():raise ValueError("Frozen forecast changed")
    report=json.loads(forecast_path.read_text(encoding="utf-8"));f=report["prospective_gain"]
    if f["version"]!=1:raise ValueError("Unsupported prospective snapshot")
    old=f["scores"];prepared=PreparedGain(old,selection_variants(old))
    if prepared.before!=report["baseline"] or sorted(s["score_key"] for s in old)!=report["prior_score_keys"]:raise ValueError("Frozen rating inventory mismatch")
    forecasts={(e["chart"]["chart_key"],rate_key(e["chart"]["analysis_rate"])):e for e in report["candidates"]}
    before=file_hash(dbpath)
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,_,sha=lib.config_root(dbpath)
        scores,now,proof,path,token=prepare_baseline(db,root,config,native=cache_metadata(root),inventory_token=installed_token(root))
        if proof["profile_sha256"]!=a["current_profile_sha256"] or sha!=report["engine_sha256"]:raise ValueError("Outcome profile changed")
        unchanged_prior(old,scores);by={s["score_key"]:s for s in scores}
        for r in a["rows"]:
            e=forecasts[(r["chart_key"],rate_key(r["rate"]))];s=by[r["score_key"]]
            if f32(r["actual"])!=s["goal"]:raise ValueError("Outcome accuracy changed")
            r.update(source=e.get("accuracy_source","v3"),title=e["chart"].get("title"),gain=marginal(old,prepared,s,e))
        if file_hash(dbpath)!=before or file_hash(path)!=proof["profile_sha256"] or file_hash(forecast_path)!=expected_hash.lower() or installed_token(root)!=token:raise ValueError("Outcome evidence changed")
    groups=defaultdict(list)
    for r in a["rows"]:groups[r["source"]].append(r)
    def stats(rows):
        compared=[r["gain"] for r in rows if r["gain"]["status"]=="compared"]
        complete=[r for r in compared if r["signed_error"] is not None]
        return {"n":len(rows),"distinct_chart_keys":len({r["chart_key"] for r in rows}),
                "accuracy_mae_pp":100*mean(abs(r["actual"]-r["point_goal"]) for r in rows) if rows else None,
                "crps_pp":mean(r["models"]["logit"]["crps_pp"] for r in rows) if rows else None,
                "gain_compared":len(compared),"complete_expectation_pairs":len(complete),
                "mean_realized_isolated_gain":mean(r["actual_isolated_gain"] for r in compared) if compared else None,
                "mean_predicted_gain_complete":mean(r["predicted_complete_gain"] for r in complete) if complete else None,
                "mean_realized_gain_complete":mean(r["actual_isolated_gain"] for r in complete) if complete else None,
                "gain_mae_complete":mean(abs(r["signed_error"]) for r in complete) if complete else None}
    return dict(a,kind="native527_prospective_gain_v1",elapsed_seconds=perf_counter()-start,summary=stats(a["rows"]),by_source={k:stats(v) for k,v in groups.items()},
                session_saved_rating_delta={k:proof["saved"][k]-f["saved_rating"][k] for k in SKILLS},
                session_reconstructed_delta={k:now.before[k]-prepared.before[k] for k in SKILLS},
                notes="First eligible linked recorded score per exact cell; local freeze, self-selected outcomes. Actual isolated gain uses saved SSR precision on frozen inventory, not cumulative or causal gain. Incomplete expectations are not compared as full predictions. Session delta includes all intervening scores. No production promotion.")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="action",required=True)
    for action in ("freeze","evaluate"):
        q=sub.add_parser(action)
        for k in ("db","coverage","output"):q.add_argument("--"+k,type=Path,required=True)
        if action=="freeze":
            q.add_argument("--policy",choices=("v3","continuous"),default="continuous")
            q.add_argument("--budget",type=int,choices=(24,48,96),default=48)
        else:
            q.add_argument("--forecast",type=Path,required=True);q.add_argument("--forecast-sha256",required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:r=freeze(a.db,a.coverage,a.policy,a.budget) if a.action=="freeze" else evaluate(a.db,a.forecast,a.forecast_sha256,a.coverage)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:
        r={"kind":"native527_prospective_gain_v1","passed":False,"reason":str(exc)}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print("Passed:",r["passed"],"SHA256:",file_hash(a.output),flush=True)
    if r["passed"] and a.action=="freeze":
        seen=set()
        for e in sorted(r["candidates"],key=lambda e:-e["models"]["logit"]["levels"]["19"]["expected_gain"]):
            c=e["chart"]
            if c["chart_key"] in seen:continue
            seen.add(c["chart_key"]);print(c.get("title"),c["analysis_rate"],e.get("accuracy_source","v3"),e["goal"],e["models"]["logit"]["levels"]["19"]["expected_gain"])
    elif a.action=="evaluate":print(json.dumps({k:v for k,v in r.items() if k!="rows"},indent=2))
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
