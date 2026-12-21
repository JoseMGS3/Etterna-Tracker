"""Experimental lagged offset-context backtest; no production prediction or score writes.

Compare the same held-out ChartKey/rate cells as Impact v3. Context is
constructed exclusively from earlier training scores, never the replay of
the score being predicted. Same-time rows cannot see one another.
"""
import argparse
from collections import Counter,defaultdict
from datetime import timedelta
import json
import math
from pathlib import Path
from statistics import median
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_insights import timestamp,build_personal_model,estimate_personal
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from .native_mina_desktop_gain import prepare_baseline,current_grids,personal_rows,installed_token
from .native_mina_accuracy_backtest import split,metrics
from .native_mina_accuracy_hybrid import blend,target,REGULARIZATION
from .native_mina_export import write_new,f32

CONTEXT_COUNT=5
CONTEXT_MIN=3
CONTEXT_MAX_AGE_DAYS=14
BIAS_RADIUS_MS=5.
DISPERSION_RADIUS_MS=5.

def evidence_for(p,rows):
    r=rows.get(p["score_key"])
    if not r or r.get("status")!="complete_recorded_totals" or r.get("judgment_comparison",{}).get("complete") is not True:return None
    if (r.get("chart_key")!=p["chart_key"] or f32(r["rate"])!=f32(p["rate"]) or
        f32(r["accuracy"])!=f32(p["wife"]) or r.get("date_time")!=p.get("date_time")):
        raise ValueError("Offset report score identity differs")
    h=r.get("input_offsets",{});s=r.get("offsets",{})
    if h.get("status")!="verified_header" or h.get("global_offset_unit")!="seconds" or h.get("global_offset_scope")!="preference_at_inputdata_write":return None
    vals=(h.get("global_offset_raw"),s.get("median_ms"),s.get("sd_ms"))
    if any(type(v) not in (float,int) or not math.isfinite(v) for v in vals) or vals[2]<0 or s.get("hits",0)<30:return None
    return vals

def recent_context(history,when):
    # history sorted by time; restrict the evidence to a recent, consistent
    # recorded global-offset regime. This is a proxy, not hardware latency.
    recent=[v for t,v in history[-CONTEXT_COUNT:] if when-t<=timedelta(days=CONTEXT_MAX_AGE_DAYS) and t<when]
    if len(recent)<CONTEXT_MIN or any(v[0]!=recent[-1][0] for v in recent):return None
    return recent[-1][0],median(v[1] for v in recent),median(v[2] for v in recent)

def compatible(a,b):
    return a is not None and b is not None and a[0]==b[0] and abs(a[1]-b[1])<=BIAS_RADIUS_MS and abs(a[2]-b[2])<=DISPERSION_RADIUS_MS

def training_contexts(train,evidence,cutoff):
    groups=defaultdict(list)
    for p in train:
        t=timestamp(p.get("date_time"))
        if t is None or t>=cutoff:raise ValueError("Invalid training chronology")
        groups[t].append(p)
    history=[];contexts={}
    for t,group in sorted(groups.items()):
        context=recent_context(history,t)
        for p in group:contexts[p["score_key"]]=context
        # Do not make simultaneous scores observe each other.
        for p in sorted(group,key=lambda p:p["score_key"]):
            v=evidence_for(p,evidence)
            if v is not None:history.append((t,v))
        history=history[-CONTEXT_COUNT:]
    return contexts,recent_context(history,cutoff)

def hybrid(model,p):
    skill=p.get("dominant")
    if skill not in model:return None
    overall=estimate_personal(model["Overall"],p["msds"]["Overall"],p["rate"])
    dominant=estimate_personal(model[skill],p["msds"][skill],p["rate"])
    return blend(overall if target(overall) is not None else None,dominant if target(dominant) is not None else None)

def evaluate(rows,evidence,start,end):
    train,test,cutoff=split(rows,start,end)
    contexts,context=training_contexts(train,evidence,cutoff)
    local=[p for p in train if compatible(contexts[p["score_key"]],context)]
    base=build_personal_model(train)["native"]
    calibrated=build_personal_model(local)["native"] if local else None
    pairs=[];active=[];by_skill=defaultdict(list)
    for p in test:
        e=hybrid(base,p);v3=target(e)
        if v3 is None:continue
        c=hybrid(calibrated,p) if calibrated else None
        v4=v3;used=False
        if target(c) is not None:
            weight=c["maps"]/(c["maps"]+REGULARIZATION)
            v4=target({"median":(1-weight)*e["median"]+weight*c["median"]})
            if v4 is None:v4=v3
            else:used=True
        pair=(v3,v4,p["wife"],used)
        pairs.append(pair);by_skill[p.get("dominant") or "unknown"].append(pair)
        if used:active.append(pair)
    def compare(group,total):
        return {"v3":metrics([(a,y) for a,b,y,u in group],total),"v4":metrics([(b,y) for a,b,y,u in group],total)}
    return {"window":[start,end],"cutoff":cutoff.isoformat(),"train_scores":len(train),
            "train_keys":len({p["chart_key"] for p in train}),"holdout_cells":len(test),
            "overlap_chart_keys":len({p["chart_key"] for p in train}&{p["chart_key"] for p in test}),
            "matched_context_train_scores":len(local),"matched_context_train_keys":len({p["chart_key"] for p in local}),
            "cutoff_context":context,"active_predictions":len(active),"fallback_predictions":len(pairs)-len(active),
            "all_paired":compare(pairs,len(test)),"active_paired":compare(active,len(active)),
            "by_skill":{k:compare(g,len(g)) for k,g in by_skill.items()}}

def audit(dbpath,coverage):
    before=file_hash(coverage);report=json.loads(coverage.read_text(encoding="utf-8"))
    if (report.get("kind")!="native527_offset_coverage_v2" or report.get("passed") is not True
        or not report.get("statistics_available") or report.get("sampled")!=report.get("eligible")):
        raise ValueError("Run full offset coverage v2 with usable statistics first")
    evidence={r["score_key"]:r for r in report["rows"]}
    if len(evidence)!=len(report["rows"]):raise ValueError("Duplicate offset score key")
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=lib.config_root(dbpath)
        token=installed_token(root);native=cache_metadata(root)
        scores,_,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token)
        if report.get("profile_sha256")!=proof["profile_sha256"]:raise ValueError("Offset report profile differs")
        grids,_,_,_=current_grids(dbpath,root,config,sha,native=native,use_live_geometry=True)
        rows=personal_rows(db,grids,scores)
        usable=sum(evidence_for(p,evidence) is not None for p in rows)
        folds=[evaluate(rows,evidence,a,b) for a,b in ((.6,.7),(.7,.8),(.8,1.))]
        if installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"] or file_hash(coverage)!=before:raise ValueError("Profile, inventory or offset evidence changed")
    return {"kind":"native527_accuracy_offset_backtest_v1","passed":all(f["overlap_chart_keys"]==0 for f in folds),
            "informative":any(f["active_predictions"]>0 for f in folds),
            "model_changed":False,"production_rating_changed":False,"profile_sha256":proof["profile_sha256"],
            "offset_report_sha256":before,"linked_history_scores":len(rows),"usable_offset_history_scores":usable,
            "grid_charts":len(grids),"context_policy":{"recent_scores":CONTEXT_COUNT,"min_scores":CONTEXT_MIN,
                "max_age_days":CONTEXT_MAX_AGE_DAYS,"bias_radius_ms":BIAS_RADIUS_MS,"dispersion_radius_ms":DISPERSION_RADIUS_MS,
                "regularization":REGULARIZATION},
            "notes":"Fixed exploratory heuristic; target is best held-out observed accuracy, not calibrated first-attempt probability. Context uses prior training replays only, at cutoff. Historical geometry and exact audiovisual calibration are not proven. Prior examined windows are not an untouched test set.",
            "folds":folds}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","coverage","output"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:report=audit(a.db,a.coverage)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:
        report={"kind":"native527_accuracy_offset_backtest_v1","passed":False,"reason":str(exc),"model_changed":False,"production_rating_changed":False}
    write_new(a.output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps(report,indent=2))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
