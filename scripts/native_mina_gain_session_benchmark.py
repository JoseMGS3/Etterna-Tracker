"""Measure repeated native SSR Gain calls in one process, with fresh DB readers."""
import argparse
import json
from pathlib import Path
from statistics import median
from tracker.desktop_api import readonly
from tracker.desktop_charts import recommend_options
from .native_mina_desktop_gain import recommend
from .native_mina_export import write_new
from .native_mina_audit import SKILLS

def run(db,*,repeats,skill,min_rate,max_rate,budget,impact_v2=False,ab=False,impact_v3=False,scan_mode="incremental",use_live_geometry=False,ab_rounds=1,projection_memo=True,ab_interpolation=False,ab_resolver=False):
    a=recommend_options({"tab":"ssr_gain","mode":"native","pool":skill,
                         "min_rate":min_rate,"max_rate":max_rate,"limit":24})
    results=[]
    # Equal warm-up for each implementation, then ABBA ordering.
    if sum((ab,ab_interpolation,ab_resolver))>1:raise ValueError("Choose one A/B comparison")
    order=["legacy","incremental"]+["legacy","incremental","incremental","legacy"]*ab_rounds if ab else [scan_mode]*repeats
    if ab_interpolation:order=["legacy","planned"]+["legacy","planned","planned","legacy"]*ab_rounds
    if ab_resolver:order=["legacy","directory"]+["legacy","directory","directory","legacy"]*ab_rounds
    for mode in order:
        with readonly(db,check=True) as conn:
            conn.execute("BEGIN")
            results.append(recommend(db,conn,a,candidate_budget=budget,multichart=True,
                                     impact=not (impact_v2 or impact_v3),impact_v2=impact_v2,impact_v3=impact_v3,scan_mode=scan_mode if ab_interpolation or ab_resolver else mode,audit_grids=ab or ab_interpolation or ab_resolver,use_live_geometry=use_live_geometry,projection_memo=projection_memo,legacy_interpolation=ab_interpolation and mode=="legacy",resolver_mode=mode if ab_resolver else "legacy"))
    first=results[0]
    keys=("items","total","gain_baseline","gain_saved","gain_grid_charts","gain_inventory_charts",
          "gain_unique_grid_keys","gain_candidates","gain_evaluated","gain_skipped","gain_grid_fingerprint","gain_diagnostics")
    same=all(all(r.get(k)==first.get(k) for k in keys) for r in results)
    passed=same and all(not r.get("gain_blocked",False) and bool(r["items"]) for r in results)
    metrics=[{"elapsed_seconds":r["gain_elapsed_seconds"],"stage_seconds":r["gain_stage_seconds"],
              "baseline_session_hit":r.get("gain_baseline_proof",{}).get("session_hit"),
              "grid_session_hit":r.get("gain_grid_diagnostics",{}).get("session_records_hit"),
              "model_session_hit":r.get("gain_model_session_hit"),"library_session_hit":r.get("gain_library_session_hit"),
              "scan_detail_seconds":r.get("gain_scan_detail_seconds",{}),"interpolation_mode":r.get("gain_interpolation_mode"),"projection_detail_seconds":r.get("gain_projection_detail_seconds",{}),"projection_cache":r.get("gain_projection_cache",{}),"reason":r.get("reason"),"evaluated":r["gain_evaluated"],"scan_mode":scan_mode if ab_interpolation or ab_resolver else mode,"resolver_mode":r.get("gain_resolver_mode"),
              "grid_diagnostics":r.get("gain_grid_diagnostics",{}),"diagnostics":r.get("gain_diagnostics",{}),
              "warmup":(ab or ab_interpolation or ab_resolver) and i<2,"blocked":r.get("gain_blocked",False)} for i,(mode,r) in enumerate(zip(order,results))]
    report={"kind":"native527_gain_session_benchmark_v2","passed":passed,
            "production_rating_changed":False,"same_results":same,
            "cold_seconds":metrics[0]["elapsed_seconds"],
            "warm_median_seconds":median(m["elapsed_seconds"] for m in metrics[1:]),
            "runs":metrics,"first_result":first,"results":results}
    if ab:
        report["ab"]={mode:{"median_elapsed_seconds":median(m["elapsed_seconds"] for m in metrics[2:] if m["scan_mode"]==mode),
            "median_grid_seconds":median(m["stage_seconds"]["grid_scan"] for m in metrics[2:] if m["scan_mode"]==mode)}
            for mode in ("legacy","incremental") if all("grid_scan" in m["stage_seconds"] for m in metrics[2:] if m["scan_mode"]==mode)}
    if ab_interpolation:
        report["interpolation_ab"]={mode:{"median_elapsed_seconds":median(m["elapsed_seconds"] for m in metrics[2:] if m["interpolation_mode"]==mode),
            "median_shortlist_seconds":median(m["stage_seconds"]["shortlist"] for m in metrics[2:] if m["interpolation_mode"]==mode)}
            for mode in ("legacy","planned") if all("shortlist" in m["stage_seconds"] for m in metrics[2:] if m["interpolation_mode"]==mode) and any(m["interpolation_mode"]==mode for m in metrics[2:])}
    if ab_resolver:
        report["resolver_ab"]={mode:{"median_elapsed_seconds":median(m["elapsed_seconds"] for m in metrics[2:] if m["resolver_mode"]==mode),
            "median_grid_seconds":median(m["stage_seconds"]["grid_scan"] for m in metrics[2:] if m["resolver_mode"]==mode),
            "median_path_seconds":median(m["scan_detail_seconds"]["inventory_path_resolution"] for m in metrics[2:] if m["resolver_mode"]==mode)}
            for mode in ("legacy","directory") if any(m["resolver_mode"]==mode for m in metrics[2:]) and all("grid_scan" in m["stage_seconds"] and "inventory_path_resolution" in m["scan_detail_seconds"] for m in metrics[2:] if m["resolver_mode"]==mode)}
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True);p.add_argument("--output",type=Path,required=True)
    p.add_argument("--repeats",type=int,choices=range(2,6),default=3)
    p.add_argument("--skill",choices=SKILLS,default="Overall")
    p.add_argument("--min-rate",type=int,default=95);p.add_argument("--max-rate",type=int,default=105)
    p.add_argument("--candidate-budget",type=int,choices=(24,96),default=24)
    models=p.add_mutually_exclusive_group()
    models.add_argument("--impact-v2",action="store_true")
    models.add_argument("--impact-v3",action="store_true")
    p.add_argument("--scan-mode",choices=("legacy","incremental"),default="incremental")
    p.add_argument("--ab",action="store_true",help="Two warmups then legacy/incremental/incremental/legacy; ignores repeats")
    p.add_argument("--ab-resolver",action="store_true",help="Compare fresh directory resolver to legacy path resolution")
    p.add_argument("--ab-interpolation",action="store_true",help="Compare legacy and planned interpolation in ABBA order")
    p.add_argument("--live-geometry",action="store_true")
    p.add_argument("--ab-rounds",type=int,choices=range(1,4),default=1)
    p.add_argument("--no-projection-memo",action="store_true",help="Disable counterfactual result reuse for comparison")
    a=p.parse_args()
    report=run(a.db,repeats=a.repeats,skill=a.skill,min_rate=a.min_rate,max_rate=a.max_rate,
               budget=a.candidate_budget,impact_v2=a.impact_v2,ab=a.ab,impact_v3=a.impact_v3,scan_mode=a.scan_mode,use_live_geometry=a.live_geometry,ab_rounds=a.ab_rounds,projection_memo=not a.no_projection_memo,ab_interpolation=a.ab_interpolation,ab_resolver=a.ab_resolver)
    write_new(a.output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in report.items() if k not in ("first_result","results")},indent=2))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
