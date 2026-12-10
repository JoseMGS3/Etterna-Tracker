"""Opt-in quality audit: expanded bounded search and common-history selector factorial.

No model promotion, no profile writes, no claim of exhaustive search or realized gain.
"""
import argparse
from pathlib import Path
import json
from statistics import mean

from tracker.desktop_api import readonly
from tracker.desktop_charts import recommend_options
from tracker.desktop_runtime import exclusive,update_lock
from tracker.incremental_store import file_hash
from .native_mina_export import write_new

BUDGETS=(24,48,96,192)
EVIDENCE=("profile_sha256","engine_sha256","coverage_sha256","baseline",
          "grid_charts","grid_fingerprint","inventory_charts","history_cutoff",
          "prior_score_keys","excluded_execution_scores","calibration_residuals",
          "calibration_keys")


def identity(e):
    return (e["chart"]["chart_id"],e["chart"]["analysis_rate"])


def row(e,mode):
    m=e["models"][mode]
    v=m["levels"]["19"]
    return {"chart_id":identity(e)[0],"rate":identity(e)[1],
            "chart_key":e["chart"]["chart_key"],"title":e["chart"].get("title"),
            "msd":e["chart"]["msd"],"category":e["category"],"target":e["goal"],
            "known_gain":v["expected_gain"],"unresolved_mass":v["unresolved_mass"],
            "conditional_gain":v["conditional_expected_gain"],
            "point_gain":e.get("point_projection",{}).get("expected_gain")}


def row_id(r):
    return (r["chart_id"],r["rate"])


def ranked(rows,score,group=False):
    ordered=sorted(rows,key=lambda r:(-r[score],row_id(r)))
    if not group:return ordered
    seen=set();out=[]
    for r in ordered:
        if r["chart_key"] not in seen:
            seen.add(r["chart_key"]);out.append(r)
    return out


def complete(e,mode):
    m=e["models"][mode]
    return "19" in m["levels"] and not m["errors"]


def factorial_summary(expected,impact,mode,budget):
    pools={"rating_first":expected,"impact_v3_common_history":impact}
    union={identity(e):e for e in impact+expected}
    missing=[list(k) for k,e in union.items() if not complete(e,mode)
             or "point_projection" not in e or "point_projection_error" in e]
    if missing or any(len(p)!=budget or len({identity(e) for e in p})!=budget for p in pools.values()):
        return {"passed":False,"missing":missing,"selector_sizes":{k:len(v) for k,v in pools.items()}}
    rows={k:row(e,mode) for k,e in union.items()}
    cells={}
    for selector,pool in pools.items():
        pool_rows=[rows[identity(e)] for e in pool]
        for score in ("point_gain","known_gain"):
            top=ranked(pool_rows,score,group=True)[:10]
            cells[selector+":"+score]={"top10":top,
                "top5_mean_known_gain":mean(r["known_gain"] for r in top[:5]),
                "top5_mean_point_gain":mean(r["point_gain"] for r in top[:5]),
                "top5_mean_unresolved_mass":mean(r["unresolved_mass"] for r in top[:5])}
    a,b=({identity(e) for e in p} for p in pools.values())
    return {"passed":True,"selector_sizes":{k:len(v) for k,v in pools.items()},
            "overlap":len(a&b),"union_size":len(union),"cells":cells,
            "rows":[dict(r,selectors=[name for name,p in pools.items() if k in {identity(e) for e in p}]) for k,r in sorted(rows.items())],
            "scope":"Same filtered history and point target; Impact rank with one rate per ChartKey and PB gate on shared Expected-supported domain. Rating-first uses preliminary screens and may evaluate multiple rates per ChartKey. Equal final budget, not equal native work. All union entries receive both point and 19-scenario scores. Top lists grouped by ChartKey. Known contribution only where domain mass unresolved; not realized gain."}


def adaptive_reference(entries,mode):
    """Replay the existing selection heuristic on already computed levels."""
    from .native_mina_expected_adaptive import choose_refinement
    if not entries or any(e["models"][mode]["errors"] or
            not all(str(n) in e["models"][mode]["levels"] for n in (5,9,19)) for e in entries):
        return None
    nine=choose_refinement(entries,mode,5)
    nineteen=choose_refinement(nine,mode,9)
    n9={identity(e) for e in nine};n19={identity(e) for e in nineteen}
    def gain(e,n):return e["models"][mode]["levels"][str(n)]["expected_gain"]
    levels={identity(e):19 if identity(e) in n19 else 9 if identity(e) in n9 else 5 for e in entries}
    def summary(method):
        vals={identity(e):gain(e,levels[identity(e)] if method=="adaptive" else method) for e in entries}
        truth={identity(e):gain(e,19) for e in entries}
        err=[abs(vals[k]-truth[k]) for k in vals]
        top=lambda d:set(sorted(d,key=lambda k:(-d[k],k))[:5])
        return {"mean_abs_error":mean(err),"max_abs_error":max(err),"top5_overlap":len(top(vals)&top(truth))}
    return {"paired":len(entries),"adaptive_levels":{str(n):sum(v==n for v in levels.values()) for n in (5,9,19)},
            "adaptive":summary("adaptive"),"fixed5":summary(5),"fixed9":summary(9),
            "scope":"Offline replay of existing refinement decisions with frozen 5/9/19 scores; not independent forecast validation or measured adaptive runtime."}


def case_summary(report,mode,budget):
    entries=report["candidates"]
    valid=[e for e in entries if complete(e,mode)]
    rows=[row(e,mode) for e in valid]
    passed=(report["passed"] and not report["time_truncated"] and
            len(entries)==len(valid)==budget and len({identity(e) for e in valid})==budget and
            report["grid_fingerprint"] is not None and
            (report.get("factorial") is None or report["factorial"]["passed"]))
    return {"passed":passed,"budget":budget,"preliminary_budget":report["preliminary_budget"],
            "preliminary_evaluated":report["preliminary_evaluated"],"preliminary_counts":report["preliminary_counts"],
            "candidate_count":len(entries),"valid_count":len(valid),
            "distinct_chart_keys":len({r["chart_key"] for r in rows}),
            "time_truncated":report["time_truncated"],"seconds":report["elapsed_seconds"],
            "positive_known_gain":sum(r["known_gain"]>0 for r in rows),
            "incomplete_domain":sum(r["unresolved_mass"]>=1e-12 for r in rows),
            "max_unresolved_mass":max((r["unresolved_mass"] for r in rows),default=None),
            "shortlist_diagnostics":report["shortlist_diagnostics"],
            "rows":ranked(rows,"known_gain"),"top10_grouped":ranked(rows,"known_gain",True)[:10],
            "preliminary_rows":report["preliminary_rows"],
            "factorial":report.get("factorial"),
            "fixed_scenario_comparison":report["fixed_scenario_comparison"],
            "adaptive_reference":adaptive_reference(entries,mode) if report["fixed_scenario_comparison"] else None}


def compare(smaller,larger):
    # Neither shortlist is assumed nested. Compare common identities first.
    a={row_id(r):r for r in smaller["rows"]};b={row_id(r):r for r in larger["rows"]}
    common=a.keys()&b.keys()
    changes=[list(k) for k in sorted(common) if any(a[k][v]!=b[k][v] for v in
              ("target","known_gain","unresolved_mass","conditional_gain","chart_key"))]
    top_a=smaller["top10_grouped"];top_b=larger["top10_grouped"]
    keys_a={r["chart_key"] for r in top_a};keys_b={r["chart_key"] for r in top_b}
    best_a=top_a[0]["known_gain"] if top_a else None
    best_b=top_b[0]["known_gain"] if top_b else None
    # Observed improvement relative to larger bounded search, not regret to a global optimum.
    return {"from_budget":smaller["budget"],"to_budget":larger["budget"],
            "common":len(common),"new_identities":len(b.keys()-a.keys()),
            "dropped_identities":len(a.keys()-b.keys()),"changed_common_scores":changes,
            "top10_chartkey_overlap":len(keys_a&keys_b),
            "new_top10_charts":[r for r in top_b if r["chart_key"] not in keys_a],
            "new_top10_identities":[r for r in top_b if row_id(r) not in a],
            "best_known_gain_change":best_b-best_a if best_a is not None and best_b is not None else None}


def main():
    from .native_mina_expected_adaptive import run_locked,MODES
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","coverage","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--budgets",type=int,nargs="+",choices=BUDGETS,default=list(BUDGETS))
    p.add_argument("--mode",choices=MODES,default="logit")
    p.add_argument("--factorial-budget",type=int,choices=(0,*BUDGETS),default=48)
    p.add_argument("--seconds",type=int,choices=(240,480,900),default=480)
    p.add_argument("--min-rate",type=int,default=95);p.add_argument("--max-rate",type=int,default=105)
    p.add_argument("--played",choices=("all","played","unplayed"),default="all")
    p.add_argument("--query",default="")
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    if a.factorial_budget and a.factorial_budget not in a.budgets:p.error("factorial budget must be included")
    options=recommend_options({"tab":"ssr_gain","mode":"native","pool":"Overall",
        "min_rate":a.min_rate,"max_rate":a.max_rate,"played":a.played,"query":a.query})
    out={"kind":"native527_expanded_search_v1","passed":False,"production_rating_changed":False,
         "model_changed":False,"options":options,"mode":a.mode,"cases":[],"comparisons":[]}
    try:
        before=file_hash(a.db)
        with exclusive(update_lock(a.db)),readonly(a.db,check=True) as db:
            db.execute("BEGIN")
            evidence=None
            for budget in sorted(set(a.budgets)):
                print(f"Evaluating {budget*2} preliminary / {budget} final",flush=True)
                r=run_locked(a.db,db,options,a.coverage,(a.mode,),"deep",budget,
                    reference=budget==a.factorial_budget,seconds=a.seconds,
                    audit_grid_identity=True,audit_factorial=budget==a.factorial_budget)
                current={k:r[k] for k in EVIDENCE}
                if evidence is None:
                    evidence=current;out["evidence"]=current
                elif current!=evidence:raise ValueError("Audit evidence changed between budgets")
                c=case_summary(r,a.mode,budget)
                out["cases"].append(c)
                print(f"  passed={c['passed']} valid={c['valid_count']} seconds={c['seconds']:.2f}",flush=True)
                if not c["passed"]:break
            out["comparisons"]=[compare(c,d) for i,c in enumerate(out["cases"]) for d in out["cases"][i+1:]]
        out["db_unchanged"]=file_hash(a.db)==before
        out["passed"]=(out["db_unchanged"] and len(out["cases"])==len(set(a.budgets))
                       and all(c["passed"] for c in out["cases"])
                       and all(not c["changed_common_scores"] for c in out["comparisons"]))
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:
        out["reason"]=str(exc)
    out["notes"]="Fixed 19 scenarios for comparability; bounded search, not an oracle. Unknown probability mass is not assigned zero. No production change. Common-history factorial is not a replay of the deployed Impact v3 with its different history policy."
    write_new(a.output,json.dumps(out,indent=2,allow_nan=False).encode())
    print("Audit passed:",out["passed"],flush=True)
    return 0 if out["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
