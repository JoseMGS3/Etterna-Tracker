"""R25 exploratory paired temporal backtest; never a completion probability.
Every arm uses identical chronological, ChartKey-disjoint, feature-complete
recorded plays. No hyperparameter fitting on held-out observations.
"""
import math
from statistics import mean
from time import perf_counter
from collections import Counter
from .native_mina_export import SKILLS
from .native_mina_probability_backtest import first_cells,split_first
from .native_mina_pattern_features import played_rows

PATTERNS=("chord_disjoint","overlap","repeated_chord","single_disjoint","single_jack","single_trill_return")
ARMS={"msd":("msd",),"msd_bpm":("msd","bpm"),"msd_strain":("msd","strain"),"msd_strain_fatigue":("msd","strain","fatigue"),
      "combined":("msd","bpm","strain","fatigue")}
NEIGHBORS=24
THRESHOLDS=(.90,.93,.965)

def fatigue(rows,rate,series):
    import numpy as np
    played=played_rows(rows,rate);t,_,raw=series
    edges=np.append(np.arange(t[0],t[-1],100.),t[-1]);width=np.diff(edges)/1000.
    centers=(edges[:-1]+edges[1:])/2
    # Use graph curve for burden so breaks fade, raw curve for peaks elsewhere.
    d=np.interp(centers,t,series[1]);duration=float(sum(width))
    gaps=np.diff([u for _,u in played])/1000.;rest=gaps>.25
    longest=0.;run=0.
    for g in gaps:
        if g>.25:longest=max(longest,run);run=0.
        else:run+=float(g)
    longest=max(longest,run)
    # Arbitrary leaky exposure index, not a physiological fatigue estimate.
    out={"duration_seconds":duration,"gap_count":int(sum(rest)),"gap_share":float(sum(gaps[rest])/duration),
         "longest_uninterrupted_seconds":longest,"strain_squared_integral":float(sum(d*d*width))}
    for tau in (15,60):
        state=peak=0.
        for v,w in zip(d,width):
            a=math.exp(-w/tau);state=state*a+float(v*v)*(1-a);peak=max(peak,state)
        out["burden_peak_"+str(tau)]=peak
        out["burden_end_"+str(tau)]=state
    return out

def feature_groups(p,features):
    strain=features["strain"];raw=strain["raw"];graph=strain["graph"];fat=features["fatigue"];patterns=features["patterns"]["patterns"]
    def lg(x):return math.log1p(max(0.,float(x)))
    bp=[]
    for k in PATTERNS:
        v=patterns.get(k,{})
        bp.extend((v.get("share",0.),lg(v.get("median_bpm_1_4",0.)),lg(v.get("p90_bpm_1_4",0.))))
    def sustained(v,n):
        item=v["sustained"][str(n)]
        return (item["mean"],1.) if item else (v["mean"],0.)
    st=[strain["sr"],raw["max"],raw["p90"],raw["p95"],raw["p99"],graph["mean"],graph["p90"]]
    for n in (5,10,30):st.extend(sustained(raw,n))
    for k in ("Pressing Intensity","Unevenness","Same-Column Pressure","Cross-Column Pressure"):
        v=strain["factors"][k];st.extend((v["p90"],v["p99"]))
    groups={"msd":[p["msds"][k] for k in SKILLS]+[p["rate"]],
            "bpm":bp,"strain":st,"fatigue":[lg(fat["duration_seconds"]),fat["gap_share"],lg(fat["longest_uninterrupted_seconds"]),
                lg(fat["strain_squared_integral"]),lg(fat["burden_peak_15"]),lg(fat["burden_peak_60"]),lg(fat["burden_end_60"])]}
    if any(not math.isfinite(float(x)) for g in groups.values() for x in g):raise ValueError("Nonfinite feature")
    return groups

def fit(train,features):
    import numpy as np
    # Each chart/rate band first observation, with one vote per ChartKey
    # during prediction; repeat plays never multiply independent evidence.
    rows=[p for _,p in first_cells(train) if p["score_key"] in features]
    if len({p["chart_key"] for p in rows})<30:raise ValueError("Insufficient independent training charts")
    vecs=[feature_groups(p,features[p["score_key"]]) for p in rows]
    matrices={};scales={}
    for g in ARMS["combined"]:
        m=np.asarray([v[g] for v in vecs],dtype=float)
        center=np.median(m,axis=0);q=np.quantile(m,[.25,.75],axis=0)
        # Fixed nonzero floor; no held-out scaling or label selection.
        scale=np.maximum(q[1]-q[0],.1)
        matrices[g]=(m-center)/scale;scales[g]=(center,scale)
    return rows,matrices,scales

def predict(model,p,features):
    import numpy as np
    rows,mats,scales=model;vec=feature_groups(p,features)
    ds={}
    for g,(center,scale) in scales.items():
        x=(np.asarray(vec[g])-center)/scale
        ds[g]=np.mean((mats[g]-x)**2,axis=1)
    result={}
    for arm,groups in ARMS.items():
        distance=sum(ds[g] for g in groups)/len(groups)
        chosen=[];seen=set()
        for i in sorted(range(len(rows)),key=lambda i:(float(distance[i]),rows[i]["score_key"])):
            k=rows[i]["chart_key"]
            if k==p["chart_key"] or k in seen:continue
            chosen.append(i);seen.add(k)
            if len(chosen)==NEIGHBORS:break
        if len(chosen)<NEIGHBORS:raise ValueError("Insufficient neighbors")
        w=1/(1+distance[chosen]);w=w/w.sum();y=np.array([rows[i]["wife"] for i in chosen])
        result[arm]={"point":float(np.dot(w,y)),"probabilities":{str(t):float(np.dot(w,y>=t)) for t in THRESHOLDS},
                     "nearest_distance":float(distance[chosen[0]]),"effective_keys":float(1/np.sum(w*w))}
    return result

def summarize(rows):
    return {arm:{"n":len(rows),"mae_pp":100*mean(abs(r["models"][arm]["point"]-r["actual"]) for r in rows) if rows else None,
        "bias_pp":100*mean(r["models"][arm]["point"]-r["actual"] for r in rows) if rows else None,
        "brier":{str(t):mean((r["models"][arm]["probabilities"][str(t)]-(r["actual"]>=t))**2 for r in rows) if rows else None for t in THRESHOLDS}}
        for arm in ARMS}

def backtest(history,features):
    start=perf_counter();all_rows=[];folds=[]
    for a,b in ((.6,.7),(.7,.8),(.8,1.)):
        train,test,cutoff=split_first(history,a,b)
        if {p["chart_key"] for p in train}&{p["chart_key"] for p in test}:raise ValueError("ChartKey leakage")
        model=fit(train,features);rows=[]
        for p in test:
            if p["score_key"] not in features:continue
            rows.append({"score_key":p["score_key"],"chart_key":p["chart_key"],"actual":p["wife"],"dominant":p.get("dominant"),
                         "models":predict(model,p,features[p["score_key"]])})
        all_rows+=rows
        folds.append({"cutoff":cutoff.isoformat(),"train":len(model[0]),"test_all":len(test),"test_paired":len(rows),"metrics":summarize(rows)})
    return {"folds":folds,"paired":summarize(all_rows),"rows":all_rows,"seconds":perf_counter()-start,
            "by_dominant":{k:summarize([r for r in all_rows if r["dominant"]==k]) for k in sorted({r["dominant"] for r in all_rows if r["dominant"]})},
            "notes":"Fixed 24 distinct-key neighbors; equal group contribution to squared standardized distance. Paired support only. Existing chronological folds previously examined; not independent prospective validation. Recorded score threshold probabilities are not completion probabilities."}
