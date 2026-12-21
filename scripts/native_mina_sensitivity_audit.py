"""Audit bounded Wife3 sensitivity grids on a chronological sample of real replays."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import mean,median
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.incremental_store import file_hash
from tracker.replay_evidence import safe_path,read_text,wife_sensitivity
from .native_mina_library import config_root
from .native_mina_desktop_gain import prepare_baseline,installed_token
from .native_mina_export import write_new

def sample_rows(rows,limit):
    rows=sorted(rows,key=lambda r:(r.get("date_time") or "",r["score_key"]))
    if not limit or len(rows)<=limit:return rows
    # Deterministic midpoints of equal chronological strata.
    return [rows[(2*i+1)*len(rows)//(2*limit)] for i in range(limit)]

def audit(dbpath,coverage,limit):
    sha_report=file_hash(coverage);report=json.loads(coverage.read_text(encoding="utf-8"))
    if report.get("kind")!="native527_offset_coverage_v3" or report.get("passed") is not True or report.get("sampled")!=report.get("eligible"):
        raise ValueError("Full reconciled coverage v3 required")
    rows=report["rows"]
    if len({r["score_key"] for r in rows})!=len(rows):raise ValueError("Duplicate ScoreKey in coverage")
    candidates=[r for r in rows if r.get("status") in ("complete_recorded_totals","compatible_recorded_totals")
                and r.get("wife3_j4",{}).get("within_0_01_pp") is True]
    chosen=sample_rows(candidates,limit);out=[];counts=Counter()
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=config_root(dbpath);token=installed_token(root)
        scores,_,proof,path,token=prepare_baseline(db,root,config,native=cache_metadata(root),inventory_token=token)
        if report["profile_sha256"]!=proof["profile_sha256"]:raise ValueError("Coverage profile differs")
        by_key={s["score_key"]:s for s in scores}
        for r in chosen:
            item={"score_key":r["score_key"],"chart_key":r["chart_key"],"date_time":r.get("date_time"),"evidence":r["status"]}
            try:
                s=by_key[r["score_key"]]
                if (s["chart_key"],s["rate"],s["goal"])!=(r["chart_key"],r["rate"],r["accuracy"]):raise ValueError("Coverage score identity differs")
                p=safe_path(root,"ReplaysV2",r["score_key"]);before=file_hash(p)
                if before!=r["replay_sha256"]:raise ValueError("Coverage replay hash differs")
                c=r["judgment_comparison"];w=r["wife3_j4"]
                result=wife_sensitivity(read_text(p),w["head_count"],c["saved_let_go"]+c["saved_missed_hold"],c["saved_mines"],
                                      s["goal"],r["offsets"]["median_ms"])
                if file_hash(p)!=before or result["reconstructed_j4"]!=w["reconstructed_j4"]:raise ValueError("Replay or reconstruction changed")
                if "sensitivity" not in result:raise ValueError(result.get("sensitivity_unavailable","Wife3 discrepancy"))
                q=result["sensitivity"]
                item.update(status="sampled_grid",best=q["best_grid"],refined=q["best_refined"],median_center=q["median_center"],
                            at_search_boundary=q["at_search_boundary"],saved_ssr_norm_percent=s["goal"])
            except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as exc:item.update(status="unavailable",reason=str(exc)[:200])
            counts[item["status"]]+=1;out.append(item)
        if installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"] or file_hash(coverage)!=sha_report:raise ValueError("Profile, inventory or coverage changed")
    valid=[r for r in out if r["status"]=="sampled_grid"]
    best=[r["best"]["delta_pp"] for r in valid];center=[r["median_center"]["delta_pp"] for r in valid]
    return {"kind":"native527_sensitivity_grid_v1","passed":bool(valid) and len(valid)==len(chosen),
            "production_rating_changed":False,"profile_sha256":proof["profile_sha256"],"coverage_sha256":sha_report,
            "eligible":len(candidates),"sampled":len(chosen),"counts":dict(counts),
            "mean_refined_delta_pp":mean(r["refined"]["delta_pp"] for r in valid) if valid else None,
            "mean_best_delta_pp":mean(best) if best else None,"median_best_delta_pp":median(best) if best else None,
            "mean_center_delta_pp":mean(center) if center else None,"median_center_delta_pp":median(center) if center else None,
            "boundary_optima":sum(r["at_search_boundary"] for r in valid),"rows":out,
            "notes":"Deterministic chronological sample, fixed recorded hits/penalties. Best sampled grid point within +/-20 ms, not physical calibration or global optimum."}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("db","coverage","output"):p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--limit",type=int,default=120,help="0 runs all eligible replays");a=p.parse_args()
    if a.limit<0:p.error("Invalid limit")
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a.db,a.coverage,a.limit)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:r={"kind":"native527_sensitivity_grid_v1","passed":False,"reason":str(exc),"production_rating_changed":False}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in r.items() if k!="rows"},indent=2))
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
