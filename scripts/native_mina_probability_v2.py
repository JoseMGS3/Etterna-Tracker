"""Experimental paired probability v2, conditional on eligible recorded scores.

Compare global residuals with unconditional historical scores, shrinkage
by skill, local difficulty/rate support, recency and bounded logit residuals.
All parameters fixed before evaluating the previously examined outer folds.
"""
import argparse
from collections import defaultdict
from datetime import timedelta
import json
import math
from pathlib import Path
from statistics import mean
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_insights import timestamp,build_personal_model
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from .native_mina_desktop_gain import prepare_baseline,current_grids,personal_rows,installed_token
from .native_mina_probability_backtest import first_cells,split_first,MIN_KEYS,MIN_RESIDUALS,THRESHOLDS
from .native_mina_offset_backtest import hybrid
from .native_mina_accuracy_hybrid import target
from .native_mina_execution_filter import exclusions
from .native_mina_export import write_new

MODES=("historical","global","skill","local","recent","local_recent","logit")
SHRINK=60.
HALF_LIFE_DAYS=180.
def clamp(a):return max(0.,min(1.,a))
def logit(a):
    a=max(.0001,min(.9999,a));return math.log(a/(1-a))
def logistic(x):return 1/(1+math.exp(-x))

def calibration(train,cutoff):
    seen=set();rows=[];inner=[]
    for i in range(8,20):
        try:past,held,t=split_first(train,i/20,(i+1)/20)
        except ValueError:continue
        if t>=cutoff:raise ValueError("Inner cutoff reaches evaluation")
        model=build_personal_model(past)["native"];n=0
        for p in held:
            if p["score_key"] in seen:continue
            g=target(hybrid(model,p))
            if g is None:continue
            when=timestamp(p["date_time"])
            if when>=cutoff:raise ValueError("Calibration outcome reaches evaluation")
            rows.append({"chart_key":p["chart_key"],"goal":g,"actual":p["wife"],"when":when,
                         "skill":p.get("dominant"),"msd":p["msds"]["Overall"],"rate":p["rate"]})
            seen.add(p["score_key"]);n+=1
        inner.append({"cutoff":t.isoformat(),"residuals":n,
                      "overlap":len({p["chart_key"] for p in past}&{p["chart_key"] for p in held})})
    return rows,inner

def support(rows,min_rows=20,min_keys=15):
    return len(rows)>=min_rows and len({r["chart_key"] for r in rows})>=min_keys

def normalize_weights(pairs):
    if not pairs or any(not math.isfinite(v) or not math.isfinite(w) or w<0 for v,w in pairs):raise ValueError("Invalid forecast")
    total=math.fsum(w for _,w in pairs)
    if total<=0:raise ValueError("Empty forecast mass")
    return sorted((clamp(v),w/total) for v,w in pairs if w>0)

def forecast(goal,p,rows,cutoff,mode,history=None):
    if mode=="historical":return normalize_weights([(a,1.) for a in history]),{"local_rows":0,"fallback":False}
    if mode not in MODES:raise ValueError("Unknown distribution")
    recent=mode in ("recent","local_recent")
    base_weights=[2**(-max(0.,(cutoff-r["when"]).total_seconds()/86400)/HALF_LIFE_DAYS) if recent else 1. for r in rows]
    total=sum(base_weights)
    weights=[w/total for w in base_weights]
    local=[]
    if mode in ("skill","local","local_recent"):
        local=[i for i,r in enumerate(rows) if r["skill"]==p.get("dominant") and
               (mode=="skill" or abs(r["msd"]-p["msds"]["Overall"])<=2 and abs(r["rate"]-p["rate"])<=.1+1e-7)]
        matched=[rows[i] for i in local]
        if support(matched):
            mass=sum(base_weights[i] for i in local);w=len({r["chart_key"] for r in matched})/(len({r["chart_key"] for r in matched})+SHRINK)
            weights=[(1-w)*x for x in weights]
            for i in local:weights[i]+=w*base_weights[i]/mass
    values=[logistic(logit(goal)+logit(r["actual"])-logit(r["goal"])) if mode=="logit" else goal+r["actual"]-r["goal"] for r in rows]
    return normalize_weights(list(zip(values,weights))),{"local_rows":len(local),"fallback":mode in ("skill","local","local_recent") and not support([rows[i] for i in local])}

def quantile(dist,p):
    total=0.
    for x,w in dist:
        total+=w
        if total>=p:return x
    return dist[-1][0]

def crps(dist,actual):
    cum=moment=pair=0.
    for x,w in dist:
        pair+=w*(x*cum-moment);cum+=w;moment+=w*x
    return math.fsum(w*abs(x-actual) for x,w in dist)-pair

def scenario_points(dist,n):
    if n not in (5,9,19):raise ValueError("Unsupported scenario count")
    return [{"accuracy":quantile(dist,(i+.5)/n),"probability":1/n} for i in range(n)]

def measure(dist,actual,goal):
    lo,hi=quantile(dist,.1),quantile(dist,.9)
    return {"crps_pp":100*crps(dist,actual),"median":quantile(dist,.5),"p10":lo,"p90":hi,
            "probabilities":{str(t):sum(w for v,w in dist if v>=t) for t in THRESHOLDS}}

def summary(rows,mode):
    if not rows:return {"n":0}
    points=[r["models"][mode] for r in rows];actual=[r["actual"] for r in rows]
    return {"n":len(rows),"crps_pp":mean(p["crps_pp"] for p in points),
        "median_mae_pp":100*mean(abs(p["median"]-y) for p,y in zip(points,actual)),
        "interval_80_coverage":mean(p["p10"]<=y<=p["p90"] for p,y in zip(points,actual)),
        "interval_80_width_pp":100*mean(p["p90"]-p["p10"] for p in points),
        "brier":{str(t):mean((p["probabilities"][str(t)]-(y>=t))**2 for p,y in zip(points,actual)) for t in THRESHOLDS},
        "mean_probability":{str(t):mean(p["probabilities"][str(t)] for p in points) for t in THRESHOLDS},
        "observed_frequency":{str(t):mean(y>=t for y in actual) for t in THRESHOLDS},
        "fallback":sum(p.get("fallback",False) for p in points)}

def evaluate(rows,a,b):
    train,test,cutoff=split_first(rows,a,b);cal,inner=calibration(train,cutoff)
    history=[p["wife"] for _,p in first_cells(train)]
    base=build_personal_model(train)["native"];out=[]
    if support(cal,MIN_RESIDUALS,MIN_KEYS):
        for p in test:
            g=target(hybrid(base,p))
            if g is None:continue
            actual=p["wife"];models={"point":measure([(g,1.)],actual,g)}
            for mode in MODES:
                dist,diag=forecast(g,p,cal,cutoff,mode,history)
                models[mode]=dict(measure(dist,actual,g),**diag)
            out.append({"score_key":p["score_key"],"chart_key":p["chart_key"],"actual":actual,
                        "dominant":p.get("dominant"),"msd":p["msds"]["Overall"],"rate":p["rate"],
                        "v3_goal":g,"models":models})
    def summaries(pool):return {mode:summary(pool,mode) for mode in ("point",*MODES)}
    groups=defaultdict(list)
    for r in out:
        groups["skill:"+str(r["dominant"])].append(r)
        groups["msd:"+str(2*math.floor(r["msd"]/2))].append(r)
        groups["rate:"+str(round(r["rate"],2))].append(r)
    return {"window":[a,b],"cutoff":cutoff.isoformat(),"train_scores":len(train),"holdout_cells":len(test),
        "overlap":len({p["chart_key"] for p in train}&{p["chart_key"] for p in test}),
        "calibration_residuals":len(cal),"calibration_keys":len({r["chart_key"] for r in cal}),"inner":inner,
        "supported":len(out),"paired":summaries(out),"groups":{k:summaries(v) for k,v in groups.items()},"observations":out}

def audit(dbpath,coverage):
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=lib.config_root(dbpath);token=installed_token(root);native=cache_metadata(root)
        scores,_,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token)
        excluded,coverage_hash=exclusions(db,root,path,proof["profile_sha256"],scores,coverage)
        grids,_,_,_=current_grids(dbpath,root,config,sha,native=native,use_live_geometry=True)
        linked=personal_rows(db,grids,scores)
        rows=[p for p in linked if p["score_key"] not in excluded]
        folds=[evaluate(rows,a,b) for a,b in ((.6,.7),(.7,.8),(.8,1.))]
        if installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"] or file_hash(coverage)!=coverage_hash:raise ValueError("Profile or evidence changed")
    return {"kind":"native527_probability_backtest_v2","passed":all(f["overlap"]==0 and all(i["overlap"]==0 for i in f["inner"]) for f in folds),
        "informative":any(f["supported"]>0 for f in folds),"production_rating_changed":False,"model_changed":False,
        "profile_sha256":proof["profile_sha256"],"coverage_sha256":coverage_hash,"excluded_execution_scores":list(excluded),
        "excluded_linked_training_rows":len(linked)-len(rows),"linked_rows":len(rows),"shrink":SHRINK,"half_life_days":HALF_LIFE_DAYS,
        "folds":folds,"notes":"Fixed experimental alternatives on reused chronological windows. First observed eligible cells, not all attempts; retrospective exclusion conditions evaluation on evidence of complete execution. Geometry inspected only for discrepant Wife3 scores. No production model choice."}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","coverage","output"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a.db,a.coverage)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:r={"kind":"native527_probability_backtest_v2","passed":False,"reason":str(exc),"model_changed":False}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in r.items() if k!="folds"},indent=2))
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
