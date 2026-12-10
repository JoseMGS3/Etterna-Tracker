"""Round 22 research only: local full-vector accuracy distribution and SSR proxy.

The proxy estimates opportunity from comparable observed SSR/MSD ratios; it is
NOT MinaCalc, a rating delta, or an upper bound. Final scores are always native.
Local forecasts are conditional on recorded eligible scores, not all attempts.
"""
import math
from collections import defaultdict
from .native_mina_playability import (training,rate_band,vector,OVERALL_RADIUS,AXIS_RADIUS,
    RMS_RADIUS,MIN_KEYS,MIN_EFFECTIVE)
from .native_mina_export import SKILLS,f32
from .native_mina_probability_v2 import normalize_weights,quantile

SHRINK=10.
FRONTIER_MARGIN=.5
RESEARCH=("proxy","local","frontier","frontier_base")

def train(history):
    return training(history),{p["score_key"]:p for p in history}

def neighbors(model,p):
    pools,by_score=model;x=vector(p);band=rate_band(p.get("rate",p.get("analysis_rate")))
    if x is None or band is None:return []
    near={}
    for i in range(math.floor(x[0]-OVERALL_RADIUS),math.floor(x[0]+OVERALL_RADIUS)+1):
        for v,y,key,score in pools.get((band,i),()):
            if key==p.get("chart_key"):continue
            gaps=tuple(a-b for a,b in zip(x,v))
            if abs(gaps[0])>=OVERALL_RADIUS or max(map(abs,gaps[1:]))>=AXIS_RADIUS:continue
            d2=math.fsum(g*g for g in gaps[1:])/7
            if d2>=RMS_RADIUS**2:continue
            rank=(d2+(gaps[0]/OVERALL_RADIUS)**2,score)
            w=(1-d2/RMS_RADIUS**2)**2*(1-(gaps[0]/OVERALL_RADIUS)**2)**2
            if key not in near or rank<near[key][0]:
                near[key]=(rank,w,y,v,gaps,by_score[score])
    return list(near.values())

def estimate(model,p,baseline=None,pb=None):
    rows=neighbors(model,p)
    if len(rows)<MIN_KEYS:return None
    total=math.fsum(r[1] for r in rows)
    eff=total**2/math.fsum(r[1]**2 for r in rows)
    if eff<MIN_EFFECTIVE:return None
    dist=normalize_weights([(r[2],r[1]) for r in rows])
    result={"keys":len(rows),"effective_keys":eff,"distribution":dist,
            "median":quantile(dist,.5),"p90":quantile(dist,.9),
            "witnesses":sum(r[2]>=.90 and max(r[4])<=FRONTIER_MARGIN for r in rows),
            "observed_share90":math.fsum(w for y,w in dist if y>=.90)}
    if baseline is not None:
        x=vector(p);terms=[];valid_mass=0.
        for _,w,y,v,_,score in rows:
            ssrs=score.get("ssrs") or {}
            if any(type(ssrs.get(k)) not in (int,float) or not math.isfinite(ssrs[k]) or ssrs[k]<0 for k in SKILLS[1:]):continue
            valid_mass+=w/total
            # Skip unstable ratios near zero. The final native calculation
            # includes every axis and actual PB/top-two selection.
            proxy=0. if pb is not None and f32(y)<=pb else sum(
                max(0.,x[i]*ssrs[k]/v[i]-baseline[k]/1.05)
                for i,k in enumerate(SKILLS[1:],1) if v[i]>=1.)
            terms.append(w/total*proxy)
        result.update(proxy=math.fsum(terms),proxy_observed_mass=valid_mass)
    return result

def blend(base,local):
    w=local["effective_keys"]/(local["effective_keys"]+SHRINK)
    return normalize_weights([(y,(1-w)*p) for y,p in base]+[(y,w*p) for y,p in local["distribution"]]),w

def backtest(history):
    from .native_mina_probability_backtest import split_first
    from .native_mina_probability_v2 import calibration,forecast,support,measure,summary
    from .native_mina_accuracy_support import calibration as source_calibration,train_models,predict
    from .native_mina_playability import assess
    rows=[];folds=[]
    for a,b in ((.6,.7),(.7,.8),(.8,1.)):
        past,held,cutoff=split_first(history,a,b)
        overlap=len({p["chart_key"] for p in past}&{p["chart_key"] for p in held})
        if overlap:raise ValueError("Outer ChartKey leakage")
        cal,inner=calibration(past,cutoff);pools,source_inner=source_calibration(past,cutoff)
        models=train_models(past);local_model=train(past);counts=defaultdict(int);fold=[]
        for p in held:
            goals,source,_=predict(models,p,all_models=False)
            if source not in ("v3","continuous"):continue
            residuals=cal if source=="v3" else pools["continuous"]
            if not support(residuals,50,30):counts["calibration_missing"]+=1;continue
            gate=assess(local_model[0],p,"challenge")
            if not gate["admitted"]:counts["challenge_rejected"]+=1;continue
            loc=estimate(local_model,p)
            if loc is None:raise ValueError("Challenge/local support mismatch")
            g=goals[source];base,_=forecast(g,p,residuals,cutoff,"logit");mixed,w=blend(base,loc)
            y=p["wife"];models_out={k:measure(d,y,g) for k,d in (("base",base),("local",loc["distribution"]),("blend",mixed))}
            fold.append({"score_key":p["score_key"],"chart_key":p["chart_key"],"actual":y,
                         "source":source,"dominant":p.get("dominant"),"msd":p["msds"]["Overall"],
                         "rate":p["rate"],"frontier":loc["witnesses"]>=2,"witnesses":loc["witnesses"],
                         "blend_weight":w,"models":models_out})
        def stats(pool):return {k:summary(pool,k) for k in ("base","local","blend")}
        folds.append({"cutoff":cutoff.isoformat(),"overlap":overlap,"excluded":dict(counts),
                      "inner":inner,"source_inner":source_inner,"paired":stats(fold),
                      "frontier":stats([r for r in fold if r["frontier"]])})
        rows+=fold
    def stats(pool):return {k:summary(pool,k) for k in ("base","local","blend")}
    return {"paired":stats(rows),"frontier":stats([r for r in rows if r["frontier"]]),
            "by_source":{s:stats([r for r in rows if r["source"]==s]) for s in ("v3","continuous")},
            "folds":folds,"rows":rows,
            "notes":"Previously examined outer folds; research comparison only, not independent confirmation."}
