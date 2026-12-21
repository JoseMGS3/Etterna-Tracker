"""Exploratory v4.1: rolling out-of-fold residual correction and ablations.

Only exact recorded-total evidence is used. Every inner and outer fold
holds out ChartKeys and uses a context frozen before the cutoff. No replay
from the target score or the outer evaluation window provides features.
"""
import argparse
from collections import defaultdict
from datetime import timedelta
import json
import math
from pathlib import Path
from statistics import median
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_insights import timestamp,build_personal_model
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from .native_mina_desktop_gain import prepare_baseline,current_grids,personal_rows,installed_token
from .native_mina_accuracy_backtest import split,metrics
from .native_mina_accuracy_hybrid import target
from .native_mina_offset_backtest import evidence_for,hybrid
from .native_mina_export import write_new

LAMBDA=25.
MAX_CORRECTION_PP=1.
FEATURES={
    "intercept":(0,),
    "map_only":(0,1,2,3),
    "timing_only":(0,4,5,6,7,8),
    "map_timing":(0,1,2,3,4,5,6,7,8),
    "map_timing_global":tuple(range(10)),
}
def clip(x,lo,hi):return max(lo,min(hi,x))

def context_at(train,evidence,cutoff):
    prior=[]
    for p in train:
        t=timestamp(p.get("date_time"))
        if t is None or not cutoff-timedelta(days=14)<=t<cutoff:continue
        v=evidence_for(p,evidence)
        if v is None:continue
        r=evidence[p["score_key"]]["offsets"]
        lanes=[r.get("by_lane",{}).get(str(i)) for i in range(4)]
        if not all(lanes):continue
        med=[x["median_ms"] for x in lanes]
        sd=[x["sd_ms"] for x in lanes]
        misses=r["excluded_recorded_j4_miss_or_sentinel"]
        if any(not math.isfinite(x) for x in med+sd) or misses<0:continue
        prior.append((t,p["score_key"],(v[1],v[2],(med[0]+med[1]-med[2]-med[3])/2,
                     max(sd)-min(sd),misses/(misses+r["hits"]),v[0]*1000)))
    recent=sorted(prior)[-5:]
    if len(recent)<3:return None
    return tuple(median(x[2][i] for x in recent) for i in range(6))

def features(p,goal,context):
    # Fixed scaling and clipping avoid fitting preprocessing to test data.
    if context is None:return None
    bias,sd,asym,spread,miss,global_ms=context
    return [1.,clip((p["msds"]["Overall"]-25)/5,-3,3),clip((p["rate"]-1)/.2,-3,3),
            clip((goal-.95)/.03,-3,3),clip(bias/10,-3,3),clip((sd-20)/10,-3,3),
            clip(asym/10,-3,3),clip(spread/10,0,3),clip(miss/.03,0,3),clip(global_ms/100,-3,3)]

def fit(examples,indices):
    """Regularized normal equations with partial pivoting, pure Python."""
    n=len(indices);matrix=[[0.]*(n+1) for _ in range(n)]
    for x,y in examples:
        a=[x[i] for i in indices]
        for j in range(n):
            for k in range(n):matrix[j][k]+=a[j]*a[k]
            matrix[j][-1]+=a[j]*y
    for j in range(n):matrix[j][j]+=LAMBDA
    for j in range(n):
        pivot=max(range(j,n),key=lambda k:abs(matrix[k][j]))
        matrix[j],matrix[pivot]=matrix[pivot],matrix[j]
        value=matrix[j][j]
        if abs(value)<1e-12:raise ValueError("Singular residual fit")
        matrix[j]=[v/value for v in matrix[j]]
        for k in range(n):
            if k==j:continue
            factor=matrix[k][j]
            matrix[k]=[a-factor*b for a,b in zip(matrix[k],matrix[j])]
    return [row[-1] for row in matrix]

def correct(goal,x,indices,coef):
    if x is None or coef is None:return goal
    correction=clip(sum(x[i]*b for i,b in zip(indices,coef)),-MAX_CORRECTION_PP,MAX_CORRECTION_PP)
    v=target({"median":goal+correction/100})
    return goal if v is None else v

def evaluate(rows,evidence,start,end):
    train,test,cutoff=split(rows,start,end)
    examples=[];inner=[];seen=set()
    # Fourteen possible temporal windows on outer training only.
    for i in range(6,20):
        a=i/20;b=(i+1)/20
        try:past,held,t=split(train,a,b)
        except ValueError:continue
        if t>=cutoff:raise ValueError("Inner cutoff reaches outer test")
        context=context_at(past,evidence,t)
        if context is None:continue
        base=build_personal_model(past)["native"]
        count=0
        for p in held:
            if p["score_key"] in seen:continue
            goal=target(hybrid(base,p))
            if goal is None:continue
            x=features(p,goal,context)
            examples.append((x,100*(p["wife"]-goal)));seen.add(p["score_key"]);count+=1
        inner.append({"cutoff":t.isoformat(),"supported":count,"context":context,
                      "overlap_chart_keys":len({p["chart_key"] for p in past}&{p["chart_key"] for p in held})})
    # Enough observations AND temporal contexts; no tuning on outer results.
    can_fit=len(examples)>=60 and sum(f["supported"]>0 for f in inner)>=4 and len({f["context"] for f in inner if f["supported"]})>=4
    coefs={name:fit(examples,idx) if can_fit else None for name,idx in FEATURES.items()}
    base=build_personal_model(train)["native"];context=context_at(train,evidence,cutoff)
    pairs=defaultdict(list);active=defaultdict(list);by_skill=defaultdict(lambda:defaultdict(list))
    observations=[]
    for p in test:
        goal=target(hybrid(base,p))
        if goal is None:continue
        x=features(p,goal,context);pred={"v3":goal}
        for name,idx in FEATURES.items():pred[name]=correct(goal,x,idx,coefs[name])
        use=can_fit and x is not None
        for name,value in pred.items():
            pair=(value,p["wife"]);pairs[name].append(pair)
            by_skill[p.get("dominant") or "unknown"][name].append(pair)
            if use:active[name].append(pair)
        observations.append({"score_key":p["score_key"],"chart_key":p["chart_key"],"rate":p["rate"],
            "dominant":p.get("dominant"),"actual":p["wife"],"predictions":pred,"active":use})
    return {"window":[start,end],"cutoff":cutoff.isoformat(),"train_scores":len(train),
            "holdout_cells":len(test),"overlap_chart_keys":len({p["chart_key"] for p in train}&{p["chart_key"] for p in test}),
            "residual_training_rows":len(examples),"inner_windows":inner,"cutoff_context":context,
            "coefficients":coefs,"active_predictions":len(active["v3"]),
            "all_paired":{k:metrics(v,len(test)) for k,v in pairs.items()},
            "active_paired":{k:metrics(v,len(active["v3"])) for k,v in active.items()},
            "by_skill":{k:{n:metrics(v,len(v)) for n,v in pool.items()} for k,pool in by_skill.items()},
            "observations":observations}

def audit(dbpath,coverage):
    before=file_hash(coverage);report=json.loads(coverage.read_text(encoding="utf-8"))
    if (report.get("kind") not in ("native527_offset_coverage_v2","native527_offset_coverage_v3")
        or report.get("passed") is not True or not report.get("statistics_available")
        or report.get("sampled")!=report.get("eligible")):raise ValueError("Full exact-offset evidence required")
    evidence={r["score_key"]:r for r in report["rows"]}
    if len(evidence)!=len(report["rows"]):raise ValueError("Duplicate score keys")
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=lib.config_root(dbpath);token=installed_token(root);native=cache_metadata(root)
        scores,_,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token)
        if report["profile_sha256"]!=proof["profile_sha256"]:raise ValueError("Offset evidence profile differs")
        grids,_,_,_=current_grids(dbpath,root,config,sha,native=native,use_live_geometry=True)
        rows=personal_rows(db,grids,scores)
        folds=[evaluate(rows,evidence,a,b) for a,b in ((.6,.7),(.7,.8),(.8,1.))]
        if installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"] or file_hash(coverage)!=before:raise ValueError("Profile or evidence changed")
    return {"kind":"native527_accuracy_residual_backtest_v1","passed":all(f["overlap_chart_keys"]==0 and all(i["overlap_chart_keys"]==0 for i in f["inner_windows"]) for f in folds),
            "informative":any(f["active_predictions"]>0 for f in folds),"model_changed":False,"production_rating_changed":False,
            "profile_sha256":proof["profile_sha256"],"coverage_sha256":before,"grid_charts":len(grids),
            "lambda":LAMBDA,"max_correction_pp":MAX_CORRECTION_PP,"feature_indices":FEATURES,
            "feature_names":["intercept","overall_msd","rate","v3_goal","recent_bias","recent_sd","lane_asymmetry","lane_sd_spread","miss_fraction","global_offset"],
            "notes":"Exploratory, reused outer windows; no untouched validation. Context frozen at cutoff; correlations within time windows and repeated ChartKeys across folds are not independent. Target is best observed held-out score, not PB probability. Compatible-only replays excluded.",
            "folds":folds}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","coverage","output"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a.db,a.coverage)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as e:
        r={"kind":"native527_accuracy_residual_backtest_v1","passed":False,"reason":str(e),"model_changed":False,"production_rating_changed":False}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in r.items() if k!="folds"},indent=2))
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
