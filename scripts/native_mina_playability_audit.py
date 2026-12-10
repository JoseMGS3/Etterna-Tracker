"""Equal-budget audit of personal playability and unrestricted Expected Gain.

Acceptance is evidence consistency, not demonstrated prospective accuracy.
"""
import argparse
from collections import Counter
from statistics import mean
from time import perf_counter
import json
from pathlib import Path
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_charts import recommend_options
from tracker.incremental_store import file_hash
from .native_mina_expected_adaptive import run_locked
from .native_mina_fallback_audit import EVIDENCE
from .native_mina_playability import POLICIES,backtest
from .native_mina_desktop_gain import prepare_baseline,current_grids,personal_rows,installed_token,verify_primary_records
from .native_mina_execution_filter import exclusions
from . import native_mina_library as lib
from . import native_mina_live_geometry as live
from . import native_mina_legacy_overlay as overlay
from .native_mina_export import digest,write_new

def summarize(r,policy):
    rows=[];errors=[]
    for e in r["candidates"]:
        m=e["models"]["logit"];v=m["levels"].get("19");c=e["chart"]
        if not v or m["errors"]:errors.append(c["chart_id"]);continue
        if policy!="unrestricted" and not e.get("playability",{}).get("admitted"):
            raise ValueError("Unsupported candidate entered full evaluation")
        rows.append({"chart_id":c["chart_id"],"chart_key":c["chart_key"],"title":c.get("title"),
                     "pack":c.get("pack"),"difficulty":c.get("difficulty"),"rate":c["analysis_rate"],
                     "dominant":c["dominant"],"msds":c["msds"],"source":e.get("accuracy_source","v3"),
                     "target":e["goal"],"distribution":m["distribution"],"gain":v["expected_gain"],
                     "mass":v["unresolved_mass"],"scenarios":v["scenarios"],"playability":e.get("playability")})
    rows.sort(key=lambda e:(-e["gain"],e["chart_id"],e["rate"]))
    top=[];seen=set()
    for e in rows:
        if e["chart_key"] in seen:continue
        seen.add(e["chart_key"]);top.append(e)
    def stats(pool):
        return {"n":len(pool),"distinct_keys":len({e["chart_key"] for e in pool}),
                "dominant":dict(Counter(e["dominant"] for e in pool)),
                "sources":dict(Counter(e["source"] for e in pool)),
                "positive":sum(e["gain"]>0 for e in pool),
                "mean_gain":mean(e["gain"] for e in pool) if pool else None,
                "mean_overall_msd":mean(e["msds"]["Overall"] for e in pool) if pool else None,
                "max_overall_msd":max((e["msds"]["Overall"] for e in pool),default=None),
                "mean_jack_msd":mean(e["msds"]["JackSpeed"] for e in pool) if pool else None,
                "over_29_msd":sum(e["msds"]["Overall"]>=29 for e in pool)}
    return {"passed":not errors and not r["time_truncated"],"informative":bool(rows),
            "budget":r["candidate_budget"],"seconds":r["elapsed_seconds"],"diagnostics":r["shortlist_diagnostics"],
            "preliminary":r["preliminary_counts"],"all":stats(rows),"top10":stats(top[:10]),
            "recommendations":[{k:v for k,v in e.items() if k not in ("distribution","scenarios")} for e in top[:10]],
            "rows":rows,"errors":errors}

def compare(a,b):
    key=lambda r:(r["chart_id"],r["rate"])
    x={key(r):r for r in a["rows"]};y={key(r):r for r in b["rows"]}
    shared=x.keys()&y.keys()
    fields=("target","distribution","gain","mass","scenarios","source")
    return {"common":len(shared),"changed_common":[list(k) for k in sorted(shared) if any(x[k][f]!=y[k][f] for f in fields)],
            "new_candidates":len(y.keys()-x.keys())}

def audit(dbpath,coverage,budget,max_msd=None,max_jack=None):
    start=perf_counter();before=file_hash(dbpath);out={"kind":"native527_playability_audit_v1","passed":False,"cases":{},
        "production_rating_changed":False,"default_model_changed":False}
    a=recommend_options({"tab":"ssr_gain","mode":"native","pool":"Overall","min_rate":95,"max_rate":105,"played":"all","gain_model":"expected"})
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN");evidence=None
        policies=["unrestricted",*POLICIES]
        if max_msd is not None or max_jack is not None:policies.append("balanced_limited")
        for label in policies:
            policy="balanced" if label=="balanced_limited" else label
            options=dict(a,expected_accuracy="continuous",expected_playability=policy)
            if label=="balanced_limited":
                if max_msd is not None:options["expected_max_msd"]=max_msd
                if max_jack is not None:options["expected_max_jack"]=max_jack
            print("Playability:",label,flush=True)
            r=run_locked(dbpath,db,options,coverage,("logit",),"deep",budget,seconds=480,audit_grid_identity=True)
            ev={k:r[k] for k in EVIDENCE}
            if evidence is None:evidence=ev;out["evidence"]=ev
            elif ev!=evidence:raise ValueError("Audit evidence changed")
            case=summarize(r,policy)
            if label=="balanced_limited" and any((max_msd is not None and e["msds"]["Overall"]>max_msd) or (max_jack is not None and e["msds"]["JackSpeed"]>max_jack) for e in case["rows"]):raise ValueError("Manual limit violated")
            out["cases"][label]=case
        out["comparisons"]={k:compare(out["cases"]["unrestricted"],v) for k,v in out["cases"].items() if k!="unrestricted"}
        config,root,engine,sha=lib.config_root(dbpath);native=cache_metadata(root);token=installed_token(root)
        scores,prepared,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token)
        excluded,h=exclusions(db,root,path,proof["profile_sha256"],scores,coverage)
        snap={};grids,_,_,_=current_grids(dbpath,root,config,sha,native=native,snapshot=snap,use_live_geometry=True)
        fingerprint=digest(lib.encode(sorted((cid,v) for cid,(_,v) in grids.items())))
        if (proof["profile_sha256"]!=evidence["profile_sha256"] or sha!=evidence["engine_sha256"] or h!=evidence["coverage_sha256"] or fingerprint!=evidence["grid_fingerprint"]):raise ValueError("Backtest evidence changed")
        history=[p for p in personal_rows(db,grids,scores) if p["score_key"] not in excluded]
        tick=perf_counter();out["historical"]=backtest(history);out["historical_seconds"]=perf_counter()-tick
        verify_primary_records(snap["path"],snap["ns"],snap["primary"],snap["token"])
        if overlay.load(dbpath,root,config,sha)!=snap["recovered"] or live.load(dbpath,root,config,sha)!=snap["live"]:raise ValueError("Geometry changed")
        for x in excluded.values():
            if file_hash(Path(x["source_identity"]["source"]))!=x["source_identity"]["source_sha256"]:raise ValueError("Execution evidence changed")
        if installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"] or file_hash(coverage)!=h:raise ValueError("Backtest source changed")
        out["db_unchanged"]=file_hash(dbpath)==before
        out["passed"]=out["db_unchanged"] and out["cases"]["unrestricted"]["informative"] and all(v["passed"] for v in out["cases"].values()) and all(not v["changed_common"] for v in out["comparisons"].values())
    out["elapsed_seconds"]=perf_counter()-start
    out["notes"]="Equal maximum budgets; supported modes can return fewer candidates, no silent relaxation. Historical first eligible recorded cells, chronological and ChartKey-disjoint; accepted/rejected cohorts differ. Observed share is not attempt probability. No proof of prospective gain or default promotion."
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","coverage","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--budget",type=int,choices=(24,48,96),default=48)
    p.add_argument("--max-msd",type=float);p.add_argument("--max-jack",type=float)
    a=p.parse_args()
    if any(v is not None and not 1<=v<=100 for v in (a.max_msd,a.max_jack)):p.error("Invalid manual limit")
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a.db,a.coverage,a.budget,a.max_msd,a.max_jack)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as e:r={"kind":"native527_playability_audit_v1","passed":False,"reason":str(e)}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print("Audit passed:",r["passed"],flush=True)
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
