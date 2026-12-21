"""Round 22 research: matched-budget Challenge vs proxy/local/frontier.

No production activation. Run existing live geometry recovery separately;
this audit only reads the admitted inventory and reports coverage.
"""
import argparse
from collections import Counter
from itertools import combinations
from contextlib import closing
from pathlib import Path
from time import perf_counter
import json
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_charts import recommend_options
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from . import native_mina_live_geometry as live
from . import native_mina_legacy_overlay as overlay
from .native_mina_desktop_gain import prepare_baseline,current_grids,personal_rows,installed_token,verify_primary_records
from .native_mina_execution_filter import exclusions
from .native_mina_expected_adaptive import run_locked
from .native_mina_playability_audit import summarize,compare
from .native_mina_fallback_audit import EVIDENCE
from .native_mina_personal_frontier import backtest
from .native_mina_export import digest,write_new

def geometry_state(dbpath,root,config,sha,grids):
    path,ns=live.namespace(dbpath,root,config,sha);binding=live.timing_binding(root)
    old={}
    if path.exists():
        with closing(lib.open_db(path)) as db:
            db.execute("BEGIN");old=lib.load(db,ns)
    valid={k for k,v in old.items() if live.valid_record(v,sha,binding)}
    admitted={k for k,(_,v) in grids.items() if v.get("source_evidence")==live.EVIDENCE}
    return {"namespace":ns,"overlay_exists":path.exists(),"stored":len(old),
            "current_binding_records":len(valid),"stale":len(old)-len(valid),
            "admitted":len(admitted),"current_not_admitted":len(valid-admitted),
            "binding":binding,"prior_bindings":sorted({v.get("timing_binding","") for v in old.values()})}

# Keep the rate interval, forecast, native scenario counts and budgets fixed.
# The first comparison isolates the stricter witness gate; the next four
# isolate stage allocation within the same admitted candidate universe.
ALLOCATION_CASES=(
    ("proxy","proxy",95,"diverse","diverse"),
    ("frontier_base","frontier_base",95,"diverse","diverse"),
    ("global_pre","frontier_base",95,"global","diverse"),
    ("global_final","frontier_base",95,"diverse","global"),
    ("global_both","frontier_base",95,"global","global"),
    ("hybrid_both","frontier_base",95,"hybrid","hybrid"),
)

def allocation_summary(case,r,pre,final):
    preliminary=r["preliminary_rows"]
    ident=lambda row:(row["chart_id"],row["rate"])
    keys={ident(row) for row in preliminary}
    selected={ident(row) for row in preliminary if row["selected_for_full"]}
    if (len(keys)!=len(preliminary) or len(preliminary)>r["preliminary_budget"]
        or len(case["rows"])>r["candidate_budget"] or selected!={ident(row) for row in case["rows"]}):
        raise ValueError("Allocation budget or identity mismatch")
    case["allocation"]={"preliminary":pre,"final":final}
    case["screen_rows"]=preliminary
    case["screen_by_skill"]={k:{"n":sum(e["dominant"]==k for e in preliminary),
        "positive":sum(e["dominant"]==k and e["gain"]>0 for e in preliminary),
        "selected":sum(e["dominant"]==k and e["selected_for_full"] for e in preliminary)}
        for k in sorted({e["dominant"] for e in preliminary})}
    case["screen_sha256"]=digest(lib.encode(sorted(
        ({k:v for k,v in e.items() if k!="selected_for_full"} for e in preliminary),key=ident)))
    case["best_gain"]=max((e["gain"] for e in case["rows"]),default=None)
    case["positive_below_28"]=sum(e["gain"]>0 and e["msds"]["Overall"]<28 for e in case["rows"])
    case["at_or_above_28"]=sum(e["msds"]["Overall"]>=28 for e in case["rows"])
    case["top10_at_or_above_28"]=sum(e["msds"]["Overall"]>=28 for e in case["recommendations"])
    case["complete_domain"]=sum(e["mass"]<1e-12 for e in case["rows"])
    case["max_unresolved_mass"]=max((e["mass"] for e in case["rows"]),default=None)

def audit(dbpath,coverage,budget,*,allocation=False):
    tick=perf_counter();before=file_hash(dbpath)
    out={"kind":"native527_allocation_audit_v1" if allocation else "native527_frontier_audit_v1","passed":False,"cases":{},
         "production_rating_changed":False,"default_model_changed":False}
    a=recommend_options({"tab":"ssr_gain","mode":"native","pool":"Overall","min_rate":95,"max_rate":105,"played":"all","gain_model":"expected"})
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=lib.config_root(dbpath);native=cache_metadata(root);token=installed_token(root)
        scores,prepared,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token)
        excluded,h=exclusions(db,root,path,proof["profile_sha256"],scores,coverage)
        snap={};grids,_,_,_=current_grids(dbpath,root,config,sha,native=native,snapshot=snap,use_live_geometry=True)
        fingerprint=digest(lib.encode(sorted((cid,v) for cid,(_,v) in grids.items())))
        out["geometry"]=geometry_state(dbpath,root,config,sha,grids)
        history=[p for p in personal_rows(db,grids,scores) if p["score_key"] not in excluded]
        if not allocation:
            t=perf_counter();out["historical"]=backtest(history);out["historical_seconds"]=perf_counter()-t
        evidence=None
        cases=ALLOCATION_CASES if allocation else (
            ("challenge",None,95,"diverse","diverse"),("proxy","proxy",95,"diverse","diverse"),
            ("local","local",95,"diverse","diverse"),("frontier","frontier",95,"diverse","diverse"),
            ("frontier_wide","frontier",85,"diverse","diverse"))
        for name,method,min_rate,pre,final in cases:
            print("Frontier audit:",name,flush=True)
            r=run_locked(dbpath,db,dict(a,min_rate=min_rate,expected_accuracy="continuous",expected_playability="challenge"),
                         coverage,("logit",),"deep",budget,seconds=480,audit_grid_identity=True,research=method,pre_allocation=pre,final_allocation=final)
            ev={k:r[k] for k in EVIDENCE}
            if (ev["profile_sha256"]!=proof["profile_sha256"] or ev["engine_sha256"]!=sha or
                ev["coverage_sha256"]!=h or ev["grid_fingerprint"]!=fingerprint or ev["baseline"]!=prepared.before):
                raise ValueError("Initial evidence changed")
            if evidence is None:evidence=ev;out["evidence"]=ev
            elif ev!=evidence:raise ValueError("Cross-case evidence changed")
            case=summarize(r,"challenge")
            case["rate_interval"]=[min_rate/100,1.05]
            case["preliminary_evaluated"]=r["preliminary_evaluated"]
            case["preliminary_budget"]=r["preliminary_budget"]
            details={(e["chart"]["chart_id"],e["chart"]["analysis_rate"]):e for e in r["candidates"]}
            for row in case["rows"]+case["recommendations"]:
                e=details[row["chart_id"],row["rate"]]
                if method:
                    local=e["local_research"];row["local"]={k:v for k,v in local.items() if k!="distribution"}
                    row["base_goal"]=e.get("base_goal",e["goal"])
                    row["blend_weight"]=e["models"]["logit"]["support"].get("local_blend_weight",0.)
                    if method in ("frontier","frontier_base") and local["witnesses"]<2:raise ValueError("Frontier gate violated")
                    if local["proxy_observed_mass"]<1-1e-9:raise ValueError("Incomplete historical SSR proxy mass")
                if not min_rate/100<=row["rate"]<=1.05:raise ValueError("Rate interval violated")
            if allocation:
                allocation_summary(case,r,pre,final)
                if any(e["blend_weight"]!=0 or e["base_goal"]!=e["target"] for e in case["rows"]):raise ValueError("Original accuracy distribution not preserved")
            out["cases"][name]=case
        # Exact parity is required only for policies with identical forecasts.
        if allocation:
            out["parity"]={a+"__"+b:compare(out["cases"][a],out["cases"][b]) for a,b in combinations(out["cases"],2)}
            out["preliminary_controls"]={a+"__"+b:out["cases"][a]["screen_sha256"]==out["cases"][b]["screen_sha256"]
                for a,b in (("frontier_base","global_final"),("global_pre","global_both"))}
            if not all(out["preliminary_controls"].values()):raise ValueError("Final-only allocation changed preliminary evidence")
        else:
            out["parity"]={"challenge_proxy":compare(out["cases"]["challenge"],out["cases"]["proxy"]),
                           "local_frontier":compare(out["cases"]["local"],out["cases"]["frontier"]),
                           "frontier_wide":compare(out["cases"]["frontier"],out["cases"]["frontier_wide"])}
        verify_primary_records(snap["path"],snap["ns"],snap["primary"],snap["token"])
        if overlay.load(dbpath,root,config,sha)!=snap["recovered"] or live.load(dbpath,root,config,sha)!=snap["live"]:raise ValueError("Geometry changed")
        for x in excluded.values():
            if file_hash(Path(x["source_identity"]["source"]))!=x["source_identity"]["source_sha256"]:raise ValueError("Execution source changed")
        if installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"] or file_hash(coverage)!=h:raise ValueError("Final evidence changed")
        if geometry_state(dbpath,root,config,sha,grids)!=out["geometry"]:raise ValueError("Geometry state changed")
        out["db_unchanged"]=file_hash(dbpath)==before
        out["passed"]=out["db_unchanged"] and out["cases"]["proxy" if allocation else "challenge"]["informative"] and all(c["passed"] for c in out["cases"].values()) and all(not p["changed_common"] for p in out["parity"].values())
    out["elapsed_seconds"]=perf_counter()-tick
    if allocation:
        # Preserve scenario evidence and forecast fingerprints; exact full
        # distribution parity was checked above before compacting the report.
        for case in out["cases"].values():
            for row in case["rows"]:
                row["distribution_sha256"]=digest(lib.encode(row.pop("distribution")))
        out["notes"]="Original source-specific Logit distributions; fixed rate interval, 5 preliminary and 19 final scenarios. Equal maximum budgets and identical control reservation, distinct ChartKeys prioritized. Hybrid allocates one quarter of each selection pool to diversity, then global rank. 28 MSD is a reporting threshold only, not a filter. Exact full forecast/19-scenario parity checked for shared cells. No retrospective accuracy refit or prospective proof."
        return out
    out["notes"]="Equal maximum final and preliminary budgets, fixed 19 scenarios. Proxy is an empirical SSR opportunity heuristic, never a native projection. Local mixture evaluated on previously examined chronological ChartKey-disjoint folds. Frontier witness margin 0.5 MSD per axis, not a fixed player cap. Wider interval changes search universe. No default promotion or prospective proof."
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","coverage","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--budget",type=int,choices=(24,48,96),default=48)
    p.add_argument("--allocation",action="store_true",help="Round 23 original forecast allocation experiment")
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a.db,a.coverage,a.budget,allocation=a.allocation)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as e:r={"kind":"native527_allocation_audit_v1" if a.allocation else "native527_frontier_audit_v1","passed":False,"reason":str(e)}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print("Frontier audit passed:",r["passed"],flush=True)
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
