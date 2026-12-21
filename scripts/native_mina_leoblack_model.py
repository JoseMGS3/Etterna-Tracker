"""R26 paired ablation and nested skillset-specific model selection.

Outer folds are identical to R25. Model selection uses only inner held-out
ChartKeys. These are recorded-score forecasts, not completion probabilities.
"""
from collections import defaultdict
from statistics import mean
from time import perf_counter
import math
from . import native_mina_temporal_model as r25
from .native_mina_probability_backtest import first_cells,split_first

ARMS={**r25.ARMS,"msd_leo":("msd","leo"),"msd_strain_leo":("msd","strain","leo"),
      "msd_strain_leo_fatigue":("msd","strain","leo","fatigue"),
      "msd_bpm_leo":("msd","bpm","leo")}
CHOICES=tuple(ARMS)
OUTPUTS=(*CHOICES,"nested_global","nested_skill")
MIN_SKILL_KEYS=30

def groups(p,f):
    return dict(r25.feature_groups(p,f["temporal"]),leo=f["leo_vector"])

def fit(train,features):
    import numpy as np
    rows=[p for _,p in first_cells(train) if p["score_key"] in features]
    if len({p["chart_key"] for p in rows})<30:raise ValueError("Insufficient independent training charts")
    vecs=[groups(p,features[p["score_key"]]) for p in rows]
    matrices={};scales={}
    for g in ("msd","bpm","strain","fatigue","leo"):
        m=np.asarray([v[g] for v in vecs],dtype=float)
        if not np.all(np.isfinite(m)):raise ValueError("Invalid feature vector")
        center=np.median(m,axis=0);q=np.quantile(m,[.25,.75],axis=0)
        scale=np.maximum(q[1]-q[0],.1)
        matrices[g]=(m-center)/scale;scales[g]=(center,scale)
    return rows,matrices,scales

def predict(model,p,f):
    import numpy as np
    rows,mats,scales=model;v=groups(p,f)
    ds={g:np.mean((mats[g]-(np.asarray(v[g])-center)/scale)**2,axis=1) for g,(center,scale) in scales.items()}
    out={}
    for arm,gs in ARMS.items():
        distance=sum(ds[g] for g in gs)/len(gs)
        seen=set();chosen=[]
        for i in sorted(range(len(rows)),key=lambda i:(float(distance[i]),rows[i]["score_key"])):
            k=rows[i]["chart_key"]
            if k==p["chart_key"] or k in seen:continue
            seen.add(k);chosen.append(i)
            if len(chosen)==r25.NEIGHBORS:break
        if len(chosen)!=r25.NEIGHBORS:raise ValueError("Insufficient independent neighbors")
        w=1/(1+distance[chosen]);w=w/w.sum();y=np.array([rows[i]["wife"] for i in chosen])
        out[arm]={"point":float(np.dot(w,y)),"probabilities":{str(t):float(np.dot(w,y>=t)) for t in r25.THRESHOLDS},
                  "nearest_distance":float(distance[chosen[0]]),"effective_keys":float(1/np.sum(w*w))}
    return out

def evaluate(model,test,features):
    return [{"score_key":p["score_key"],"chart_key":p["chart_key"],"actual":p["wife"],"dominant":p.get("dominant"),
             "rate":p["rate"],"models":predict(model,p,features[p["score_key"]])}
            for p in test if p["score_key"] in features]

def choose(rows):
    # Equal weight per independent chart, not per rate or retry.
    bykey=defaultdict(list)
    for r in rows:bykey[r["chart_key"]].append(r)
    if not bykey:raise ValueError("Empty selection cohort")
    return min(CHOICES,key=lambda a:(mean(mean(abs(r["actual"]-r["models"][a]["point"]) for r in rs) for rs in bykey.values()),CHOICES.index(a)))

def selection(train,features):
    import numpy as np
    inner=[];folds=[]
    for a,b in ((.6,.8),(.8,1.)):
        past,held,cut=split_first(train,a,b)
        if {p["chart_key"] for p in past}&{p["chart_key"] for p in held}:raise ValueError("Inner leakage")
        m=fit(past,features);rs=evaluate(m,held,features);inner+=rs
        folds.append({"cutoff":cut.isoformat(),"train":len(m[0]),"test":len(rs)})
    if len({r["chart_key"] for r in inner})<MIN_SKILL_KEYS:raise ValueError("Insufficient inner selection keys")
    global_arm=choose(inner);skill={}
    for k in sorted({r["dominant"] for r in inner if r["dominant"] is not None}):
        rs=[r for r in inner if r["dominant"]==k];n=len({r["chart_key"] for r in rs})
        if n>=MIN_SKILL_KEYS:skill[k]={"arm":choose(rs),"keys":n}
    distance={a:float(np.quantile([r["models"][a]["nearest_distance"] for r in inner],.95)) for a in CHOICES}
    return {"global":global_arm,"skills":skill,"inner_folds":folds,"inner_keys":len({r["chart_key"] for r in inner}),
            "distance_p95":distance}

def attach_selection(rows,policy):
    for r in rows:
        a=policy["global"];b=policy["skills"].get(r["dominant"],{}).get("arm",a)
        r["models"]["nested_global"]=dict(r["models"][a],selected_arm=a)
        r["models"]["nested_skill"]=dict(r["models"][b],selected_arm=b)

def summarize(rows):
    out={}
    for a in OUTPUTS:
        out[a]={"n":len(rows),"mae_pp":100*mean(abs(r["models"][a]["point"]-r["actual"]) for r in rows) if rows else None,
                "bias_pp":100*mean(r["models"][a]["point"]-r["actual"] for r in rows) if rows else None,
                "brier":{str(t):mean((r["models"][a]["probabilities"][str(t)]-(r["actual"]>=t))**2 for r in rows) if rows else None for t in r25.THRESHOLDS}}
    return out

def rate_choices(rows,policy):
    """Retrospective selection among observed different rates of held-out charts.
    Fixed threshold rule; does not infer unplayed counterfactual accuracy.
    """
    groups=defaultdict(list)
    for r in rows:groups[r["chart_key"]].append(r)
    out={}
    for a in OUTPUTS:
        results=[]
        for key,rs in groups.items():
            if len({round(r["rate"],4) for r in rs})<2:continue
            def admissible(r):
                v=r["models"][a];arm=v.get("selected_arm",a)
                return v["probabilities"]["0.9"]>=.7 and v["probabilities"]["0.93"]>=.5 and v["nearest_distance"]<=policy["distance_p95"][arm]
            ready=[r for r in rs if admissible(r)]
            if not ready:results.append({"chart_key":key,"selected":None,"observed_rates":len(rs)});continue
            pick=max(ready,key=lambda r:(r["rate"],r["score_key"]))
            feasible=[r["rate"] for r in rs if r["actual"]>=.90]
            results.append({"chart_key":key,"selected":pick["rate"],"actual":pick["actual"],"score_key":pick["score_key"],
                           "highest_observed_90":max(feasible) if feasible else None,"observed_rates":len(rs)})
        picks=[r for r in results if r["selected"] is not None]
        out[a]={"multi_rate_keys":len(results),"selected_keys":len(picks),
                "selected_actual_ge90":sum(r["actual"]>=.90 for r in picks),"selected_actual_ge93":sum(r["actual"]>=.93 for r in picks),
                "mean_selected_rate":mean(r["selected"] for r in picks) if picks else None,"rows":results}
    return out

def backtest(history,features):
    tick=perf_counter();all_rows=[];folds=[]
    for a,b in ((.6,.7),(.7,.8),(.8,1.)):
        train,test,cut=split_first(history,a,b)
        if {p["chart_key"] for p in train}&{p["chart_key"] for p in test}:raise ValueError("Outer leakage")
        policy=selection(train,features);m=fit(train,features);rows=evaluate(m,test,features)
        attach_selection(rows,policy);all_rows+=rows
        folds.append({"cutoff":cut.isoformat(),"train":len(m[0]),"test_all":len(test),"test_paired":len(rows),
                      "selection":policy,"metrics":summarize(rows),"rate_choices":rate_choices(rows,policy)})
    return {"folds":folds,"paired":summarize(all_rows),"rows":all_rows,
            "by_dominant":{k:summarize([r for r in all_rows if r["dominant"]==k]) for k in sorted({r["dominant"] for r in all_rows if r["dominant"]})},
            "seconds":perf_counter()-tick,"notes":"Fixed arms including original R25 controls; skillset-specific choice trained only on inner folds with >=30 independent keys. Outer folds previously examined. Rate rule is fixed heuristic, threshold probabilities conditional on recorded score."}
