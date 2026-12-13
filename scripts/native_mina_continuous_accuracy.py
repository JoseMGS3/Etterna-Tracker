"""Continuous local difficulty estimator: offline comparison only.

Same rate band and dominant skill, no extrapolation, at most one vote
per ChartKey. Fixed kernel and support before examining holdout results.
"""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
from statistics import mean
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_insights import clean_model_score,model_rate,timestamp,build_personal_model
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from .native_mina_desktop_gain import prepare_baseline,current_grids,personal_rows,installed_token
from .native_mina_execution_filter import exclusions
from .native_mina_probability_backtest import split_first
from .native_mina_offset_backtest import hybrid
from .native_mina_accuracy_hybrid import target
from .native_mina_export import write_new

RADIUS=2.5
MIN_KEYS=6
def training(rows):
    pools=defaultdict(list)
    for p in rows:
        skill=p.get("dominant");band=model_rate(p.get("rate"))
        if not clean_model_score(p) or not skill or not band:continue
        x=p["msds"].get(skill);y=p.get("wife")
        if type(x) not in (int,float) or type(y) not in (int,float) or not math.isfinite(x) or not 0<=y<=1:continue
        pools[skill,band].append((x,y,p["chart_key"]))
    return pools

def estimate_details(pools,p):
    skill=p.get("dominant");band=model_rate(p.get("rate"))
    x=p.get("msds",{}).get(skill)
    if x is None:return None
    local={}
    for d,y,k in pools.get((skill,band),[]):
        if abs(d-x)>=RADIUS:continue
        # One nearby observation per key, choose nearest difficulty, then
        # higher recorded accuracy for ties. Not a first-attempt predictor.
        if k not in local or (abs(d-x),-y)<(abs(local[k][0]-x),-local[k][1]):local[k]=(d,y)
    if len(local)<MIN_KEYS:return None
    ds=[d for d,y in local.values()]
    if not min(ds)<=x<=max(ds):return None
    pairs=sorted((y,(1-((d-x)/RADIUS)**2)**2) for d,y in local.values())
    total=math.fsum(w for y,w in pairs)
    if total<=0:return None
    # Smooth local weighted mean, deliberately not a bin median.
    value=math.fsum(y*w for y,w in pairs)/total
    goal=target({"median":value})
    return {"goal":goal,"maps":len(local)} if goal is not None else None

def estimate(pools,p):
    details=estimate_details(pools,p)
    return details["goal"] if details is not None else None

def evaluate(rows,a,b):
    train,test,cut=split_first(rows,a,b)
    pools=training(train);model=build_personal_model(train)["native"];out=[]
    for p in test:
        v3=target(hybrid(model,p));local=estimate(pools,p)
        out.append({"score_key":p["score_key"],"chart_key":p["chart_key"],"skill":p.get("dominant"),"rate":p["rate"],
                    "actual":p["wife"],"v3":v3,"continuous":local,"fallback":v3 if v3 is not None else local})
    def metric(rs,k):
        xs=[abs(r[k]-r["actual"])*100 for r in rs if r[k] is not None]
        return {"n":len(xs),"mae_pp":mean(xs) if xs else None}
    paired=[r for r in out if r["v3"] is not None and r["continuous"] is not None]
    extra=[r for r in out if r["v3"] is None and r["continuous"] is not None]
    groups=defaultdict(list)
    for r in out:groups[r["skill"] or "unknown"].append(r)
    return {"window":[a,b],"cutoff":cut.isoformat(),"overlap":len({p["chart_key"] for p in train}&{p["chart_key"] for p in test}),
            "total":len(out),"v3":metric(out,"v3"),"continuous":metric(out,"continuous"),"fallback":metric(out,"fallback"),
            "paired":{"v3":metric(paired,"v3"),"continuous":metric(paired,"continuous")},
            "new_support":metric(extra,"continuous"),"groups":{k:{m:metric(v,m) for m in ("v3","continuous","fallback")} for k,v in groups.items()},"rows":out}
def audit(dbpath,coverage):
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=lib.config_root(dbpath);token=installed_token(root);native=cache_metadata(root)
        scores,_,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token)
        excluded,h=exclusions(db,root,path,proof["profile_sha256"],scores,coverage)
        grids,_,_,_=current_grids(dbpath,root,config,sha,native=native,use_live_geometry=True)
        rows=[p for p in personal_rows(db,grids,scores) if p["score_key"] not in excluded]
        folds=[evaluate(rows,a,b) for a,b in ((.6,.7),(.7,.8),(.8,1.))]
        if installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"] or file_hash(coverage)!=h:raise ValueError("Profile or evidence changed")
    return {"kind":"native527_continuous_accuracy_v1","passed":all(f["overlap"]==0 for f in folds),
        "profile_sha256":proof["profile_sha256"],"coverage_sha256":h,"radius":RADIUS,"min_keys":MIN_KEYS,
        "production_rating_changed":False,"model_changed":False,"folds":folds,
        "notes":"Reused chronological folds. Same dominant skill and rate band, no extrapolation; local weighted mean and one nearest score per ChartKey. Paired and newly supported errors reported separately. Not a calibrated probability model."}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","coverage","output"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a.db,a.coverage)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:r={"kind":"native527_continuous_accuracy_v1","passed":False,"reason":str(exc)}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in r.items() if k!="folds"},indent=2))
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
