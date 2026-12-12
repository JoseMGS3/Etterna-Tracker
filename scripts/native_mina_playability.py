"""Experimental playability support, not a calibrated probability of completing a song.

Use first eligible recorded observations in each rate band, one nearest vote
per distinct ChartKey. All eight MSD axes constrain the neighborhood. Never
infer attainable difficulty from the player's aggregate rating.
"""
import math
from collections import defaultdict,Counter
from .native_mina_export import SKILLS
from .native_mina_rating import rate_key
from tracker.desktop_insights import clean_model_score,timestamp,model_rate

POLICIES={
    "comfort":(.93,.70,3),
    "balanced":(.90,.60,3),
    "challenge":(.90,.45,2),
}
OVERALL_RADIUS=2.
AXIS_RADIUS=4.
RMS_RADIUS=2.5
MIN_KEYS=8
MIN_EFFECTIVE=5.
WITNESS_MARGIN=1.

def vector(p):
    x=tuple((p.get("msds") or {}).get(k) for k in SKILLS)
    if any(type(v) not in (int,float) or not math.isfinite(v) or v<0 for v in x) or x[0]<=0:return None
    return x

def rate_band(rate):
    # Use the same rate identity as native PB selection; nominal .95 must
    # not split merely because saved rate was rounded to Float32.
    if type(rate) not in (int,float) or not math.isfinite(rate) or not .7-1e-7<=rate<=2:
        return None
    return model_rate(rate_key(rate)/10000)

def training(history):
    pools=defaultdict(list);dated=[];seen=set()
    for p in history:
        x=vector(p);y=p.get("wife");band=rate_band(p.get("rate"));t=timestamp(p.get("date_time"))
        if (not clean_model_score(p) or x is None or band is None or t is None
            or type(y) not in (int,float) or not math.isfinite(y) or not 0<=y<=1):continue
        dated.append((t,p["score_key"],p["chart_key"],band,x,y))
    for _,score,key,band,x,y in sorted(dated):
        cell=(key,band)
        if cell in seen:continue
        seen.add(cell)
        pools[(band,math.floor(x[0]))].append((x,y,key,score))
    return pools

def assess(pools,p,policy):
    threshold,share_min,witness_min=POLICIES[policy]
    x=vector(p);band=rate_band(p.get("rate",p.get("analysis_rate")))
    if x is None or band is None:return {"admitted":False,"reason":"invalid_vector"}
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
            if key not in near or rank<near[key][0]:near[key]=(rank,w,y,gaps)
    rows=list(near.values())
    if len(rows)<MIN_KEYS:return {"admitted":False,"reason":"insufficient_neighbors","keys":len(rows)}
    total=math.fsum(r[1] for r in rows);eff=total**2/math.fsum(r[1]**2 for r in rows)
    share=math.fsum(r[1] for r in rows if r[2]>=threshold)/total
    witnesses=sum(r[2]>=threshold and max(r[3])<=WITNESS_MARGIN for r in rows)
    reason=("insufficient_effective" if eff<MIN_EFFECTIVE else
            "no_successful_full_vector_witnesses" if witnesses<witness_min else
            "low_observed_accuracy_share" if share<share_min else None)
    return {"admitted":reason is None,"reason":reason,"keys":len(rows),"effective_keys":eff,
            "observed_share":share,"accuracy_threshold":threshold,"witnesses":witnesses,
            "minimum_share":share_min,"minimum_witnesses":witness_min}

def diverse(entries,budget,rank):
    """Round-robin skillsets; prioritize different ChartKeys before repeat rates."""
    pools=defaultdict(list)
    for e in sorted(entries,key=rank):pools[e["chart"]["dominant"]].append(e)
    keys=sorted(pools,key=lambda k:(rank(pools[k][0]),k));seen=set();out=[];repeats=[]
    while len(out)<budget and any(pools.values()):
        for k in keys:
            while pools[k]:
                e=pools[k].pop(0);ck=e["chart"]["chart_key"]
                if ck in seen:repeats.append(e);continue
                out.append(e);seen.add(ck);break
            if len(out)>=budget:break
    return out+sorted(repeats,key=rank)[:budget-len(out)]

def backtest(history):
    from .native_mina_probability_backtest import split_first
    from .native_mina_accuracy_support import train_models,predict
    from statistics import mean
    result={}
    for policy,(threshold,_,_) in POLICIES.items():
        folds=[];all_rows=[]
        for a,b in ((.6,.7),(.7,.8),(.8,1.)):
            train,test,cutoff=split_first(history,a,b)
            if {p["chart_key"] for p in train}&{p["chart_key"] for p in test}:raise ValueError("ChartKey leakage")
            pools=training(train);models=train_models(train);rows=[]
            for p in test:
                values,source,_=predict(models,p,all_models=False)
                if source not in ("v3","continuous"):continue
                d=assess(pools,p,policy)
                rows.append({"chart_key":p["chart_key"],"score_key":p["score_key"],"source":source,
                             "goal":values[source],"actual":p["wife"],"msd":p["msds"]["Overall"],
                             "dominant":p.get("dominant"),"support":d})
            folds.append({"cutoff":cutoff.isoformat(),"n":len(rows),"admitted":sum(r["support"]["admitted"] for r in rows)})
            all_rows+=rows
        def stats(rows):
            return {"n":len(rows),"keys":len({r["chart_key"] for r in rows}),
                    "observed_threshold_share":mean(r["actual"]>=threshold for r in rows) if rows else None,
                    "mae_pp":100*mean(abs(r["goal"]-r["actual"]) for r in rows) if rows else None,
                    "mean_msd":mean(r["msd"] for r in rows) if rows else None,
                    "mean_actual":mean(r["actual"] for r in rows) if rows else None}
        accepted=[r for r in all_rows if r["support"]["admitted"]]
        rejected=[r for r in all_rows if not r["support"]["admitted"]]
        result[policy]={"threshold":threshold,"all":stats(all_rows),"admitted":stats(accepted),
                        "rejected":stats(rejected),"reasons":dict(Counter(r["support"]["reason"] for r in rejected)),
                        "folds":folds,"rows":all_rows}
    return result
