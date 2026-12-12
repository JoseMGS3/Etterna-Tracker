"""R28 chronological calibration of the unchanged MSD+Strain distribution."""
import math
from collections import defaultdict
from statistics import mean
from .native_mina_probability_backtest import first_cells,split_first
from .native_mina_probability_v2 import crps
from .native_mina_temporal_model import feature_groups,NEIGHBORS,THRESHOLDS
from .native_mina_local_execution import LocalRisk,ARMS as RISK_ARMS

ARMS=("msd_strain","calibrated","local_calibrated")

def fit_base(train,features):
    import numpy as np
    rows=[p for _,p in first_cells(train) if p["score_key"] in features]
    if len({p["chart_key"] for p in rows})<30:raise ValueError("Insufficient base training keys")
    v=[feature_groups(p,features[p["score_key"]]) for p in rows]
    mats={};scales={}
    for g in ("msd","strain"):
        m=np.asarray([x[g] for x in v],dtype=float)
        center=np.median(m,axis=0);q=np.quantile(m,[.25,.75],axis=0)
        scale=np.maximum(q[1]-q[0],.1)
        mats[g]=(m-center)/scale;scales[g]=(center,scale)
    return rows,mats,scales

def base_predict(model,p,f):
    import numpy as np
    rows,mats,scales=model;v=feature_groups(p,f)
    ds={g:np.mean((mats[g]-(np.asarray(v[g])-center)/scale)**2,axis=1) for g,(center,scale) in scales.items()}
    d=(ds["msd"]+ds["strain"])/2;chosen=[];seen=set()
    for i in sorted(range(len(rows)),key=lambda i:(float(d[i]),rows[i]["score_key"])):
        k=rows[i]["chart_key"]
        if k==p["chart_key"] or k in seen:continue
        chosen.append(i);seen.add(k)
        if len(chosen)==NEIGHBORS:break
    if len(chosen)!=NEIGHBORS:raise ValueError("Insufficient independent neighbors")
    w=1/(1+d[chosen]);w=w/w.sum();y=np.array([rows[i]["wife"] for i in chosen])
    return {"point":float(np.dot(w,y)),"probabilities":{str(t):float(np.dot(w,y>=t)) for t in THRESHOLDS},
            "nearest_distance":float(d[chosen[0]]),"effective_keys":float(1/np.sum(w*w)),
            "distribution":sorted((float(a),float(b)) for a,b in zip(y,w))}

def risk_vector(r):
    return [r["risk"]["local_fatigue"],r["peak_bin_risk"],r["unsupported_label_share"],r["fatigue_support"]]

def shift(base,delta,spread):
    # Transform all weighted outcomes; no truncation of probability mass.
    dist=sorted((min(1.,max(0.,base["point"]+delta+spread*(v-base["point"]))),w) for v,w in base["distribution"])
    return dict(base,point=math.fsum(v*w for v,w in dist),distribution=dist,
                probabilities={str(t):math.fsum(w for v,w in dist if v>=t) for t in THRESHOLDS})

def calibration(train,features,cells,replays):
    import numpy as np
    inner=[]
    for a,b in ((.6,.8),(.8,1.)):
        past,held,_=split_first(train,a,b)
        if {p["chart_key"] for p in past}&{p["chart_key"] for p in held}:raise ValueError("Inner leakage")
        base=fit_base(past,features);risk=LocalRisk(past,replays)
        for p in held:
            sk=p["score_key"];pred=base_predict(base,p,features[sk]);r=risk.profile(cells[sk])
            inner.append((p,pred,r))
    if len({p["chart_key"] for p,_,_ in inner})<30:raise ValueError("Insufficient calibration keys")
    # Equal weight per independent chart, fixed ridge penalty for risk slopes.
    count=defaultdict(int)
    for p,_,_ in inner:count[p["chart_key"]]+=1
    w=np.asarray([1/count[p["chart_key"]] for p,_,_ in inner]);w=w/w.sum()
    residual=np.asarray([p["wife"]-v["point"] for p,v,_ in inner]);bias=float(np.dot(w,residual))
    x=np.asarray([risk_vector(r) for _,_,r in inner]);center=np.average(x,axis=0,weights=w)
    scale=np.maximum(np.sqrt(np.average((x-center)**2,axis=0,weights=w)),[.001,.001,.01,.01])
    z=(x-center)/scale
    beta=np.linalg.solve(z.T@(w[:,None]*z)+.1*np.eye(z.shape[1]),z.T@(w*(residual-bias)))
    def choose(deltas):
        return min((.75,1.,1.25,1.5,2.),key=lambda s:sum(float(wi)*crps(shift(v,float(d),s)["distribution"],p["wife"]) for wi,(p,v,_),d in zip(w,inner,deltas)))
    return {"bias":bias,"risk_center":center.tolist(),"risk_scale":scale.tolist(),"risk_beta":beta.tolist(),
            "spread":choose([bias]*len(inner)),"risk_spread":choose(bias+z@beta),
            "distance_p95":float(np.quantile([v["nearest_distance"] for _,v,_ in inner],.95)),
            "risk_reference":sorted(r["risk"]["local_fatigue"] for _,_,r in inner),
            "inner_rows":len(inner),"inner_keys":len(count)}

def predict(base,cal,risk,p,f,bins):
    import numpy as np
    from bisect import bisect_right
    v=base_predict(base,p,f);r=risk.profile(bins)
    z=(np.asarray(risk_vector(r))-cal["risk_center"])/cal["risk_scale"]
    delta=cal["bias"]+float(np.dot(z,cal["risk_beta"]))
    pred={"msd_strain":v,"calibrated":shift(v,cal["bias"],cal["spread"]),
          "local_calibrated":shift(v,delta,cal["risk_spread"])}
    r["risk_percentile"]=bisect_right(cal["risk_reference"],r["risk"]["local_fatigue"])/len(cal["risk_reference"])
    # Descriptive continuous priority score, not calibrated probability.
    r["continuous_weight"]=1/(1+r["risk_percentile"]+r["unsupported_label_share"])
    return pred,r

def metrics(rows):
    return {a:{"n":len(rows),"mae_pp":100*mean(abs(r["models"][a]["point"]-r["actual"]) for r in rows),
               "bias_pp":100*mean(r["models"][a]["point"]-r["actual"] for r in rows),
               "crps_pp":100*mean(crps(r["models"][a]["distribution"],r["actual"]) for r in rows),
               "brier":{str(t):mean((r["models"][a]["probabilities"][str(t)]-(r["actual"]>=t))**2 for r in rows) for t in THRESHOLDS}}
            for a in ARMS}

def risk_metrics(rows):
    bykey=defaultdict(list)
    for r in rows:
        if r["replay"] is not None:bykey[r["chart_key"]].append(r["replay"])
    if not bykey:return {"keys":0}
    return {"keys":len(bykey),"scores":sum(map(len,bykey.values())),
            "heads":sum(x["heads"] for rs in bykey.values() for x in rs),
            "brier":{a:mean(mean(x["brier"][a] for x in rs) for rs in bykey.values()) for a in RISK_ARMS},
            "bin_mae_pp":{a:100*mean(mean(x["bin_mae"][a] for x in rs) for rs in bykey.values()) for a in RISK_ARMS},
            "chart_miss_mae_pp":{a:100*mean(mean(abs(x["risk"][a]-x["actual"]) for x in rs) for rs in bykey.values()) for a in RISK_ARMS},
            "mean_local_support":mean(mean(x["local_support"] for x in rs) for rs in bykey.values()),
            "mean_fatigue_support":mean(mean(x["fatigue_support"] for x in rs) for rs in bykey.values())}

def selective(rows,cal):
    """Compare fixed coverage fractions within the held-out fold.
    Ranking depends only on predictions, never on observed accuracy."""
    out={}
    for arm in (*ARMS,"local_risk_weighted"):
        key="local_calibrated" if arm=="local_risk_weighted" else arm
        def priority(r):
            m=r["models"][key]
            quality=m["probabilities"]["0.9"]/(1+m["nearest_distance"]/max(cal["distance_p95"],1e-12))
            return quality*r["risk"]["continuous_weight"] if arm=="local_risk_weighted" else quality
        ordered=sorted(rows,key=lambda r:(-priority(r),r["score_key"]))
        result={}
        for coverage in (.5,.75,1.):
            n=max(1,math.floor(len(rows)*coverage));rs=ordered[:n]
            result[str(coverage)]={"n":len(rs),"ge90":sum(r["actual"]>=.9 for r in rs),
                                  "ge93":sum(r["actual"]>=.93 for r in rs),
                                  "mean_actual":mean(r["actual"] for r in rs)}
        out[arm]=result
    return out

def backtest(history,features,cells,replays,original):
    old={r["score_key"]:r for r in original["backtest"]["rows"]};out=[];folds=[]
    for a,b in ((.6,.7),(.7,.8),(.8,1.)):
        train,test,cut=split_first(history,a,b)
        if {p["chart_key"] for p in train}&{p["chart_key"] for p in test}:raise ValueError("Outer leakage")
        base=fit_base(train,features);risk=LocalRisk(train,replays);cal=calibration(train,features,cells,replays)
        rows=[]
        for p in test:
            sk=p["score_key"];pred,r=predict(base,cal,risk,p,features[sk],cells[sk])
            # JSON lists vs tuple distribution representation.
            control=dict(pred["msd_strain"],distribution=[list(x) for x in pred["msd_strain"]["distribution"]])
            if control!=old[sk]["models"]["msd_strain"]:raise ValueError("R27 control forecast differs")
            rows.append({"score_key":sk,"chart_key":p["chart_key"],"rate":p["rate"],"actual":p["wife"],"dominant":p["dominant"],
                         "models":pred,"risk":r,"replay":risk.profile(replays[sk],evaluate=True) if sk in replays else None})
        out+=rows;folds.append({"cutoff":cut.isoformat(),"test":len(rows),"risk_training_keys":risk.keys,
                               "calibration":cal,"metrics":metrics(rows),"risk_metrics":risk_metrics(rows),"selective":selective(rows,cal)})
    if len(out)!=len(old) or {r["score_key"] for r in out}!=set(old):raise ValueError("R27 cohort differs")
    return {"control_parity":True,"folds":folds,"paired":metrics(out),"risk_metrics":risk_metrics(out),"rows":out,
            "notes":"Same R27 folds, inner-only calibration. Risk is head-level recorded miss prediction, not completion. No production activation."}
