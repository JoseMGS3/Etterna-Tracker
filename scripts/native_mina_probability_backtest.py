"""Exploratory accuracy distribution backtest on first observed eligible cells.

No production model changes. The population excludes invalid, failed and
unlinked scores; probabilities are conditional on this observed population,
not on starting a song. Chronological, ChartKey-disjoint inner calibration.
"""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
from statistics import mean
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_insights import clean_model_score,timestamp,model_rate,build_personal_model
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from .native_mina_desktop_gain import prepare_baseline,current_grids,personal_rows,installed_token
from .native_mina_offset_backtest import hybrid
from .native_mina_accuracy_hybrid import target
from .native_mina_export import write_new

MIN_RESIDUALS=50
MIN_KEYS=30
THRESHOLDS=(.9,.93,.965)
def first_cells(rows):
    dated=sorted(((timestamp(p.get("date_time")),p) for p in rows if clean_model_score(p)
                  and timestamp(p.get("date_time")) is not None and type(p.get("wife")) in (int,float)
                  and math.isfinite(p["wife"]) and 0<=p["wife"]<=1),key=lambda x:(x[0],x[1]["score_key"]))
    seen=set();out=[]
    for t,p in dated:
        cell=(p["chart_key"],model_rate(p["rate"]))
        if cell in seen:continue
        seen.add(cell);out.append((t,p))
    return out

def split_first(rows,a,b):
    dated=first_cells(rows)
    if len(dated)<10 or not 0<a<b<=1:raise ValueError("Insufficient chronological cells")
    cutoff=dated[int(len(dated)*a)][0];upper=dated[int(len(dated)*b)][0] if b<1 else None
    test=[p for t,p in dated if t>=cutoff and (upper is None or t<upper)]
    keys={p["chart_key"] for p in test}
    train=[p for p in rows if clean_model_score(p) and timestamp(p.get("date_time")) is not None
           and timestamp(p["date_time"])<cutoff and p["chart_key"] not in keys]
    if not train or not test:raise ValueError("Empty chronological fold")
    return train,test,cutoff

def distribution(goal,residuals):
    if not residuals:raise ValueError("No calibration residuals")
    return sorted(max(0.,min(1.,goal+r)) for r in residuals)

def crps(samples,actual):
    n=len(samples)
    if not n:raise ValueError("Empty distribution")
    # E|X-y| - 0.5 E|X-X'| for sorted equally weighted samples.
    s=sorted(samples)
    return mean(abs(x-actual) for x in s)-sum((2*i-n+1)*x for i,x in enumerate(s))/(n*n)

def quantile(samples,p):
    i=(len(samples)-1)*p;k=int(i)
    return samples[k]+(samples[min(k+1,len(samples)-1)]-samples[k])*(i-k)

def scenarios(samples):
    # Five equal-mass strata: approximate expectation only, preserve weights.
    return [{"accuracy":quantile(samples,(i+.5)/5),"probability":.2} for i in range(5)]

def expected_gain(points,project):
    """Projection callback must return validated gain for the supplied accuracy.
    No PB or engine assumptions are made here; the caller owns those gates.
    """
    if not points or any(not 0<=p["accuracy"]<=1 or p["probability"]<0 for p in points) or abs(sum(p["probability"] for p in points)-1)>1e-9:
        raise ValueError("Invalid weighted scenarios")
    gains=[project(p["accuracy"]) for p in points]
    if any(type(x) not in (int,float) or not math.isfinite(x) for x in gains):raise ValueError("Invalid projection")
    return {"expected_gain":sum(p["probability"]*g for p,g in zip(points,gains)),
            "positive_gain_probability":sum(p["probability"] for p,g in zip(points,gains) if g>0),
            "scenarios":[dict(p,gain=g) for p,g in zip(points,gains)]}

def evaluate(rows,a,b):
    train,test,cutoff=split_first(rows,a,b);cal=[];inner=[];seen=set()
    for i in range(8,20):
        try:past,held,t=split_first(train,i/20,(i+1)/20)
        except ValueError:continue
        if t>=cutoff:raise ValueError("Inner cutoff reaches outer test")
        model=build_personal_model(past)["native"];n=0
        for p in held:
            if p["score_key"] in seen:continue
            g=target(hybrid(model,p))
            if g is None:continue
            cal.append((p["chart_key"],p["wife"]-g));seen.add(p["score_key"]);n+=1
        inner.append({"cutoff":t.isoformat(),"residuals":n,"overlap":len({p["chart_key"] for p in past}&{p["chart_key"] for p in held})})
    keys={k for k,r in cal};ready=len(cal)>=MIN_RESIDUALS and len(keys)>=MIN_KEYS
    residuals=[r for _,r in cal]
    base=build_personal_model(train)["native"];out=[]
    for p in test:
        goal=target(hybrid(base,p))
        if goal is None or not ready:continue
        dist=distribution(goal,residuals);actual=p["wife"];lo,hi=quantile(dist,.1),quantile(dist,.9)
        out.append({"score_key":p["score_key"],"chart_key":p["chart_key"],"rate":p["rate"],"dominant":p.get("dominant"),
                    "actual":actual,"v3_goal":goal,"median":quantile(dist,.5),"p10":lo,"p90":hi,
                    "crps_pp":100*crps(dist,actual),"point_crps_pp":100*abs(goal-actual),
                    "threshold_probabilities":{str(t):sum(v>=t for v in dist)/len(dist) for t in THRESHOLDS},
                    "scenarios":scenarios(dist)})
    def avg(xs):return mean(xs) if xs else None
    return {"window":[a,b],"cutoff":cutoff.isoformat(),"train_scores":len(train),"holdout_cells":len(test),
            "calibration_residuals":len(cal),"calibration_keys":len(keys),"inner":inner,
            "overlap":len({p["chart_key"] for p in train}&{p["chart_key"] for p in test}),
            "supported":len(out),"crps_pp":avg([p["crps_pp"] for p in out]),
            "point_crps_pp":avg([p["point_crps_pp"] for p in out]),
            "interval_80_coverage":avg([p["p10"]<=p["actual"]<=p["p90"] for p in out]),
            "interval_80_width_pp":avg([100*(p["p90"]-p["p10"]) for p in out]),
            "brier":{str(t):avg([(p["threshold_probabilities"][str(t)]-(p["actual"]>=t))**2 for p in out]) for t in THRESHOLDS},
            "point_brier":{str(t):avg([((p["v3_goal"]>=t)-(p["actual"]>=t))**2 for p in out]) for t in THRESHOLDS},
            "observations":out}

def audit(dbpath):
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=lib.config_root(dbpath);token=installed_token(root);native=cache_metadata(root)
        scores,_,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token)
        grids,_,_,_=current_grids(dbpath,root,config,sha,native=native,use_live_geometry=True)
        rows=personal_rows(db,grids,scores)
        folds=[evaluate(rows,a,b) for a,b in ((.6,.7),(.7,.8),(.8,1.))]
        if installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"]:raise ValueError("Profile or inventory changed")
    return {"kind":"native527_probability_backtest_v1","passed":all(f["overlap"]==0 and all(i["overlap"]==0 for i in f["inner"]) for f in folds),
            "informative":any(f["supported"]>0 for f in folds),"model_changed":False,"production_rating_changed":False,
            "profile_sha256":proof["profile_sha256"],"grid_charts":len(grids),"folds":folds,
            "notes":"First observed eligible score per ChartKey/rate band; invalid, failed, unlinked and unrecorded attempts excluded. Empirical residual distribution conditioned on this population; no calibrated probability of a new play or PB. Previously examined history, no independent test. Five scenario weights approximate the distribution; no actual SSR gain projections in this report."}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--db",type=Path,required=True);p.add_argument("--output",type=Path,required=True);a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a.db)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:r={"kind":"native527_probability_backtest_v1","passed":False,"reason":str(exc),"model_changed":False}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in r.items() if k!="folds"},indent=2))
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
