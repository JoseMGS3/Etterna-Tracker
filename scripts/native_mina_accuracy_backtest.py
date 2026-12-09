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
from tracker.incremental_store import file_hash

def split(rows):
    dated=[(timestamp(p.get("date_time")),p) for p in rows if clean_model_score(p)]
    dated=sorted(((t,p) for t,p in dated if t is not None),key=lambda x:(x[0],x[1]["score_key"]))
    if len(dated)<10:raise ValueError("Insufficient dated historical scores")
    cutoff=dated[int(len(dated)*.8)][0]
    held={}
    for t,p in dated:
        if t<cutoff:continue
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

def evaluate(rows):
    train,test,cutoff=split(rows);model=build_personal_model(train)["native"]
    pools=defaultdict(list);paired=[[],[]];all_values=[[],[]]
    for p in test:
        skill=p.get("dominant");actual=p["wife"]
        estimates=[estimate_personal(model["Overall"],p["msds"]["Overall"],p["rate"]),
                   estimate_personal(model[skill],p["msds"][skill],p["rate"]) if skill in model else None]
        values=[(e["median"],actual) if e else None for e in estimates]
        pools[skill or "unknown"].append(values)
        for i,v in enumerate(values):
            if v is not None:all_values[i].append(v)
        if all(v is not None for v in values):
            for i,v in enumerate(values):paired[i].append(v)
    def pair(values,total):return {k:metrics(values[i],total) for i,k in enumerate(("selected_overall","dominant_skill"))}
    return {"cutoff":cutoff.isoformat(),"train_scores":len(train),"train_chart_keys":len({p["chart_key"] for p in train}),
            "holdout_chart_keys":len({p["chart_key"] for p in test}),"holdout_cells":len(test),
            "overlap_chart_keys":0,"all":pair(all_values,len(test)),"paired":pair(paired,len(paired[0])),
            "by_skill":{k:pair([[v[i] for v in group if v[i] is not None] for i in range(2)],len(group)) for k,group in pools.items()}}

def audit(dbpath):
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=lib.config_root(dbpath)
        token=installed_token(root);native=cache_metadata(root)
        scores,_,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token)
        grids,_,_,_=current_grids(dbpath,root,config,sha,native=native)
        result=evaluate(personal_rows(db,grids,scores))
        if installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"]:raise ValueError("Profile or inventory changed")
    return {"kind":"native527_accuracy_backtest_v1","passed":True,"production_rating_changed":False,
            "target":"best held-out observed accuracy per ChartKey/rate band; current linked geometry, not historical geometry proof",
            "profile_sha256":proof["profile_sha256"],"result":result}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True);p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    try:report=audit(a.db)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError) as exc:
        report={"kind":"native527_accuracy_backtest_v1","passed":False,"reason":str(exc)}
    write_new(a.output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps(report,indent=2))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
