"""Chronological, ChartKey-disjoint evaluation of the historical PB envelope."""
import argparse
from collections import defaultdict
from pathlib import Path
from statistics import mean,median
import json
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_insights import clean_model_score,timestamp,model_rate,build_personal_model,estimate_personal
from . import native_mina_library as lib
from .native_mina_desktop_gain import prepare_baseline,current_grids,personal_rows,installed_token
from .native_mina_export import write_new
from .native_mina_accuracy_hybrid import blend,target,REGULARIZATION
from tracker.incremental_store import file_hash

def split(rows,start=.8,end=1.):
    dated=[(timestamp(p.get("date_time")),p) for p in rows if clean_model_score(p)]
    dated=sorted(((t,p) for t,p in dated if t is not None),key=lambda x:(x[0],x[1]["score_key"]))
    if len(dated)<10:raise ValueError("Insufficient dated historical scores")
    if not 0<start<end<=1:raise ValueError("Invalid temporal window")
    cutoff=dated[int(len(dated)*start)][0]
    upper=dated[int(len(dated)*end)][0] if end<1 else None
    held={}
    for t,p in dated:
        if t<cutoff or upper is not None and t>=upper:continue
        key=(p["chart_key"],model_rate(p["rate"]))
        if key not in held or (p["wife"],p["score_key"])>(held[key]["wife"],held[key]["score_key"]):held[key]=p
    keys={p["chart_key"] for p in held.values()}
    train=[p for t,p in dated if t<cutoff and p["chart_key"] not in keys]
    if not train or not held:raise ValueError("Insufficient disjoint train or holdout samples")
    return train,list(held.values()),cutoff

def metrics(values,total):
    errors=[pred-actual for pred,actual in values]
    return {"holdout":total,"supported":len(errors),"coverage":len(errors)/total if total else None,
            "mae_pp":100*mean(map(abs,errors)) if errors else None,
            "bias_pp":100*mean(errors) if errors else None,
            "median_abs_error_pp":100*median(map(abs,errors)) if errors else None,
            "target_met_fraction":sum(e<=0 for e in errors)/len(errors) if errors else None}

def evaluate(rows,start=.8,end=1.):
    train,test,cutoff=split(rows,start,end);model=build_personal_model(train)["native"]
    names=("selected_overall","dominant_skill","hybrid_v3")
    pools=defaultdict(list);observations=[]
    for p in test:
        skill=p.get("dominant");actual=p["wife"]
        e1=estimate_personal(model["Overall"],p["msds"]["Overall"],p["rate"])
        e2=estimate_personal(model[skill],p["msds"][skill],p["rate"]) if skill in model else None
        # The production candidate first applies the individual target gate.
        e1=e1 if target(e1) is not None else None
        e2=e2 if target(e2) is not None else None
        estimates=[e1,e2,blend(e1,e2)]
        # Match the candidate's actual target cap/floor and >80% support gate.
        goals=[target(e) for e in estimates]
        values=[(g,actual) if g is not None else None for g in goals]
        pools[skill or "unknown"].append(values);observations.append(values)
    def summarize(group):
        def compare(indices):
            paired=[v for v in group if all(v[i] is not None for i in indices)]
            return {names[i]:metrics([v[i] for v in paired],len(paired)) for i in indices}
        return {"all":{n:metrics([v[i] for v in group if v[i] is not None],len(group)) for i,n in enumerate(names)},
                "paired_v1_v2":compare((0,1)),"paired_all":compare((0,1,2))}
    return {"window":[start,end],"cutoff":cutoff.isoformat(),"train_scores":len(train),"train_chart_keys":len({p["chart_key"] for p in train}),
            "holdout_chart_keys":len({p["chart_key"] for p in test}),"holdout_cells":len(test),
            "overlap_chart_keys":len({p["chart_key"] for p in train}&{p["chart_key"] for p in test}),
            **summarize(observations),"by_skill":{k:summarize(group) for k,group in pools.items()}}

def evaluate_windows(rows):
    folds=[]
    for start,end in ((.6,.7),(.7,.8),(.8,1.)):
        try:folds.append(evaluate(rows,start,end))
        except ValueError as exc:folds.append({"window":[start,end],"reason":str(exc)})
    return folds

def audit(dbpath):
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=lib.config_root(dbpath)
        token=installed_token(root);native=cache_metadata(root)
        scores,_,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token)
        grids,_,_,_=current_grids(dbpath,root,config,sha,native=native)
        folds=evaluate_windows(personal_rows(db,grids,scores))
        if installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"]:raise ValueError("Profile or inventory changed")
    return {"kind":"native527_accuracy_backtest_v2","passed":all("reason" not in f and f["overlap_chart_keys"]==0 for f in folds),"production_rating_changed":False,
            "target":"best held-out observed accuracy per ChartKey/rate band; current linked geometry, not historical geometry proof",
            "profile_sha256":proof["profile_sha256"],"regularization":REGULARIZATION,
            "notes":"Fixed heuristic; folds may share ChartKeys across windows; not independent replications or untouched validation of the chosen model.",
            "folds":folds}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True);p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    try:report=audit(a.db)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError) as exc:
        report={"kind":"native527_accuracy_backtest_v2","passed":False,"reason":str(exc)}
    write_new(a.output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps(report,indent=2))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
