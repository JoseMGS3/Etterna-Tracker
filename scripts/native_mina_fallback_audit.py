"""Compare unchanged v3 Expected Gain, opt-in Continuous and a fallback-only control."""
import argparse
from collections import Counter
import json
from pathlib import Path
from tracker.desktop_api import readonly
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_charts import recommend_options
from tracker.incremental_store import file_hash
from .native_mina_expected_adaptive import run_locked
from .native_mina_export import write_new

EVIDENCE=("profile_sha256","engine_sha256","coverage_sha256","grid_fingerprint","baseline",
          "grid_charts","inventory_charts","history_cutoff","prior_score_keys","excluded_execution_scores",
          "calibration_residuals","calibration_keys")

def summarize(report,budget):
    rows=[];errors=[]
    for e in report["candidates"]:
        m=e["models"]["logit"];v=m["levels"].get("19")
        if not v or m["errors"]:
            errors.append(e["chart"]["chart_id"]);continue
        rows.append({"chart_id":e["chart"]["chart_id"],"chart_key":e["chart"]["chart_key"],
            "rate":e["chart"]["analysis_rate"],"title":e["chart"].get("title"),
            "dominant":e["chart"]["dominant"],"source":e.get("accuracy_source","v3"),
            "target":e["goal"],"distribution":m["distribution"],"gain":v["expected_gain"],
            "mass":v["unresolved_mass"],"scenarios":v["scenarios"]})
    rows.sort(key=lambda r:(-r["gain"],r["chart_id"],r["rate"]))
    seen=set();top=[]
    for r in rows:
        if r["chart_key"] in seen:continue
        seen.add(r["chart_key"]);top.append(r)
    return {"passed":report["passed"] and not report["time_truncated"] and len(rows)==budget and not errors,
        "budget":budget,"seconds":report["elapsed_seconds"],"sources":dict(Counter(r["source"] for r in rows)),
        "positive":dict(Counter(r["source"] for r in rows if r["gain"]>0)),
        "shortlist_diagnostics":report["shortlist_diagnostics"],"calibration":report.get("accuracy_support"),
        "preliminary":report["preliminary_rows"],"errors":errors,"rows":rows,
        "top10":[{k:v for k,v in r.items() if k not in ("distribution","scenarios")} for r in top[:10]]}

def compare(base,other):
    key=lambda r:(r["chart_id"],r["rate"])
    a={key(r):r for r in base["rows"]};b={key(r):r for r in other["rows"]}
    common=a.keys()&b.keys()
    changed=[list(k) for k in sorted(common) if a[k]!=b[k]]
    best=base["rows"][0]["gain"] if a else None
    return {"common":len(common),"changed_common":changed,
        "new_candidates":len(b.keys()-a.keys()),"new_top10":[r for r in other["top10"] if key(r) not in a],
        "new_above_baseline_best":[{k:v for k,v in r.items() if k not in ("distribution","scenarios")} for r in other["rows"] if best is not None and key(r) not in a and r["gain"]>best],
        "best_gain_change":other["rows"][0]["gain"]-best if b and best is not None else None}

def audit(dbpath,coverage,budget):
    before=file_hash(dbpath);out={"kind":"native527_fallback_audit_v1","passed":False,
        "production_rating_changed":False,"default_model_changed":False,"cases":{}}
    a=recommend_options({"tab":"ssr_gain","mode":"native","pool":"Overall","min_rate":95,"max_rate":105,"played":"all","gain_model":"expected"})
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN");evidence=None
        for name in ("v3","combined","continuous_only"):
            print("Expected Gain audit:",name,flush=True)
            r=run_locked(dbpath,db,dict(a,expected_accuracy="v3" if name=="v3" else "continuous"),coverage,
                         ("logit",),"deep",budget,seconds=480,audit_grid_identity=True,fallback_only=name=="continuous_only")
            ev={k:r[k] for k in EVIDENCE}
            if evidence is None:evidence=ev;out["evidence"]=ev
            elif ev!=evidence:raise ValueError("Audit evidence changed")
            out["cases"][name]=summarize(r,budget)
        out["comparisons"]={k:compare(out["cases"]["v3"],out["cases"][k]) for k in ("combined","continuous_only")}
        out["db_unchanged"]=file_hash(dbpath)==before
        out["passed"]=out["db_unchanged"] and all(c["passed"] for c in out["cases"].values()) and all(not c["changed_common"] for c in out["comparisons"].values())
    out["notes"]="Equal final budgets; fixed 19 scenarios, bounded search. Continuous-only is a diagnostic additional search, not a UI policy. Compare known contributions, not realized gains or complete expectations. Default v3 calibration and common candidate scores must remain identical."
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","coverage","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--budget",type=int,choices=(24,48,96),default=48)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a.db,a.coverage,a.budget)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as e:r={"kind":"native527_fallback_audit_v1","passed":False,"reason":str(e)}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print("Audit passed:",r["passed"],flush=True)
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
