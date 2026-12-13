"""R29: support-aware accuracy and regularized additive replay model.
R28 bins are retained, so the additive model uses bin midpoints/ordinal
coordinates, not reconstructed continuous note-level measurements.
"""
import math
from collections import defaultdict
from statistics import mean
from .native_mina_local_accuracy import fit_base,base_predict,calibration,predict as predict_r28,shift
from .native_mina_local_execution import LocalRisk
from .native_mina_probability_backtest import first_cells,split_first
from .native_mina_probability_v2 import crps
from .native_mina_temporal_model import THRESHOLDS
from .native_mina_leoblack_features import NAMES

ARMS=("msd_strain","calibrated","local_calibrated","supported")

def covariates(key):
    labels,ctx=key;s,b,r,p,g=ctx
    n=len(labels);speed=mean(math.log1p(x[1])/math.log(601) for x in labels)
    mixed=mean(float(x[2]) for x in labels)
    shares=[sum(x[0]==k for x in labels)/n for k in (*NAMES,"unlabeled")]
    # Fixed scale, no speed cap. Additive main effects plus a few interactions.
    strain=(s+.5)/8;burden=(2*b+1)/8;run=r/3;progress=p/3
    return [1.,speed,mixed,strain,burden,run,progress,g,strain*speed,strain*burden,burden*run,*shares,
            *[v*speed for v in shares]]

class AdditiveRisk:
    def __init__(self,train,replays):
        import numpy as np
        bykey=defaultdict(lambda:defaultdict(lambda:[0,0]))
        for _,p in first_cells(train):
            for k,(n,m) in replays.get(p["score_key"],{}).items():
                v=bykey[p["chart_key"]][k];v[0]+=n;v[1]+=m
        if len(bykey)<30:raise ValueError("Insufficient additive training charts")
        agg=defaultdict(lambda:[0.,0.])
        for bins in bykey.values():
            total=sum(n for n,m in bins.values())
            for k,(n,m) in bins.items():
                v=agg[k];v[0]+=n/total;v[1]+=m/total
        keys=sorted(agg);x=np.asarray([covariates(k) for k in keys]);weights=np.array([agg[k][0] for k in keys])/len(bykey)
        y=np.array([agg[k][1]/agg[k][0] for k in keys])
        beta=np.zeros(x.shape[1]);rate=float(weights@y)
        beta[0]=math.log(max(rate,1e-8)/max(1-rate,1e-8))
        penalty=np.eye(len(beta))*.001;penalty[0,0]=1e-10
        def objective(b):
            z=x@b
            return float(weights@(np.logaddexp(0,z)-y*z)+.5*b@penalty@b)
        for _ in range(40):
            z=x@beta;q=1/(1+np.exp(-np.clip(z,-40,40)))
            grad=x.T@(weights*(q-y))+penalty@beta
            h=x.T@((weights*q*(1-q))[:,None]*x)+penalty
            step=np.linalg.solve(h,grad)
            if np.max(np.abs(step))<1e-7:break
            old=objective(beta);factor=1.
            while factor>1e-6 and objective(beta-factor*step)>old:factor*=.5
            if factor<=1e-6:break
            beta-=factor*step
        if not np.all(np.isfinite(beta)):raise ValueError("Invalid additive fit")
        self.beta=beta;self.keys=len(bykey);self.labels=set(x for k in keys for x in k[0]);self._cache={}
    def profile(self,bins,*,evaluate=False):
        import numpy as np
        ks=list(bins);missing=[k for k in ks if k not in self._cache]
        if missing:
            z=np.asarray([covariates(k) for k in missing])@self.beta
            self._cache.update(zip(missing,(1/(1+np.exp(-np.clip(z,-40,40)))).tolist()))
        n=sum(h for h,m in bins.values())
        risk=math.fsum(h*self._cache[k] for k,(h,m) in bins.items())/n
        unknown=math.fsum(h*sum(l not in self.labels for l in k[0])/len(k[0]) for k,(h,m) in bins.items())/n
        out={"risk":risk,"unknown_label_share":unknown,"heads":n}
        if evaluate:
            out.update(actual=sum(m for h,m in bins.values())/n,
                       brier=math.fsum(m*(1-self._cache[k])**2+(h-m)*self._cache[k]**2 for k,(h,m) in bins.items())/n,
                       bin_mae=math.fsum(h*abs(self._cache[k]-m/h) for k,(h,m) in bins.items())/n)
        return out

def msd_distance(base,p,f):
    import numpy as np
    from .native_mina_temporal_model import feature_groups
    rows,mats,scales=base;c,s=scales["msd"]
    d=np.mean((mats["msd"]-(np.asarray(feature_groups(p,f)["msd"])-c)/s)**2,axis=1)
    return min(float(v) for v,r in zip(d,rows) if r["chart_key"]!=p["chart_key"])

def support_policy(train,features,cells,replays):
    import numpy as np
    # Independent chronological base forecasts for support and empirical error.
    inner=[]
    for a,b in ((.6,.8),(.8,1.)):
        past,held,_=split_first(train,a,b)
        if {p["chart_key"] for p in past}&{p["chart_key"] for p in held}:raise ValueError("Inner leakage")
        base=fit_base(past,features)
        for p in held:
            f=features[p["score_key"]];v=base_predict(base,p,f)
            inner.append((v["nearest_distance"],msd_distance(base,p,f),abs(p["wife"]-v["point"])))
    d=np.asarray(inner)
    if len(d)<30:raise ValueError("Insufficient support validation")
    q50,q95=map(float,np.quantile(d[:,0],[.5,.95]))
    # Bin residuals by distance, with global fallback for sparse groups.
    bounds=[q50,q95];errors=[]
    for i in range(3):
        v=d[(d[:,0]<=q50) if i==0 else ((d[:,0]>q50)&(d[:,0]<=q95)) if i==1 else (d[:,0]>q95),2]
        errors.append({"n":len(v),"p90":float(np.quantile(v if len(v)>=30 else d[:,2],.9))})
    return {"distance_p50":q50,"distance_p95":q95,"msd_p95":float(np.quantile(d[:,1],.95)),
            "error_bands":errors,"inner_rows":len(d)}

def supported_prediction(pred,r,cal,policy):
    base=pred["msd_strain"];local=pred["local_calibrated"];d=base["nearest_distance"]
    q50=policy["distance_p50"];q95=policy["distance_p95"]
    # Taper the calibration shift and spread change beyond typical support.
    w=max(0.,min(1.,(q95-d)/max(q95-q50,1e-12))) if d>q50 else 1.
    from .native_mina_local_accuracy import risk_vector
    delta=cal["bias"]+math.fsum((x-c)/scale*beta for x,c,scale,beta in zip(
        risk_vector(r),cal["risk_center"],cal["risk_scale"],cal["risk_beta"]))
    v=shift(base,w*delta,1+w*(cal["risk_spread"]-1))
    band=0 if d<=q50 else 1 if d<=q95 else 2
    radius=policy["error_bands"][band]["p90"]
    # Empirical residual radius from inner base predictions, not a formal
    # coverage guarantee for shifted forecasts or nonstationary data.
    v.update(supported=d<=q95,calibration_weight=w,error_radius=radius,
             error_interval=[max(0.,v["point"]-radius),min(1.,v["point"]+radius)],
             robust_p90=min(v["probabilities"]["0.9"],base["probabilities"]["0.9"]),
             robust_p93=min(v["probabilities"]["0.93"],base["probabilities"]["0.93"]))
    return v

def fit(train,features,cells,replays):
    return (fit_base(train,features),calibration(train,features,cells,replays),
            LocalRisk(train,replays),AdditiveRisk(train,replays),support_policy(train,features,cells,replays))

def predict(model,p,f,bins):
    base,cal,risk,additive,policy=model
    pred,r=predict_r28(base,cal,risk,p,f,bins)
    a=additive.profile(bins);pred["supported"]=supported_prediction(pred,r,cal,policy)
    return pred,r,a

def metrics(rows):
    return {a:{"n":len(rows),"mae_pp":100*mean(abs(r["models"][a]["point"]-r["actual"]) for r in rows),
               "crps_pp":100*mean(crps(r["models"][a]["distribution"],r["actual"]) for r in rows),
               "bias_pp":100*mean(r["models"][a]["point"]-r["actual"] for r in rows),
               "brier":{str(t):mean((r["models"][a]["probabilities"][str(t)]-(r["actual"]>=t))**2 for r in rows) for t in THRESHOLDS}}
            for a in ARMS} if rows else {}

def replay_metrics(rows):
    bykey=defaultdict(list)
    for r in rows:
        if r["replay"] is not None:bykey[r["chart_key"]].append(r)
    if not bykey:return {}
    def avg(fn):return mean(mean(fn(r) for r in rs) for rs in bykey.values())
    return {"keys":len(bykey),"scores":sum(map(len,bykey.values())),
            "brier":{"additive":avg(lambda r:r["additive_replay"]["brier"]),
                     "local_strain":avg(lambda r:r["replay"]["brier"]["local_strain"]),
                     "local_fatigue":avg(lambda r:r["replay"]["brier"]["local_fatigue"])},
            "map_mae_pp":{"additive":100*avg(lambda r:abs(r["additive_replay"]["risk"]-r["additive_replay"]["actual"])),
                         "local_strain":100*avg(lambda r:abs(r["replay"]["risk"]["local_strain"]-r["replay"]["actual"])),
                         "local_fatigue":100*avg(lambda r:abs(r["replay"]["risk"]["local_fatigue"]-r["replay"]["actual"]))}}

def support_summary(rows):
    admitted=[r for r in rows if r["models"]["supported"]["supported"]]
    ready=[r for r in admitted if r["models"]["supported"]["robust_p90"]>=.7 and r["models"]["supported"]["robust_p93"]>=.5]
    def observed(rs):
        return {"n":len(rs),"ge90":sum(r["actual"]>=.9 for r in rs),"ge93":sum(r["actual"]>=.93 for r in rs)}
    groups={}
    for name,rs in (("supported",admitted),("outside_support",[r for r in rows if not r["models"]["supported"]["supported"]]),
                    ("quality_admitted",ready)):
        hits=sum(r["models"]["supported"]["error_interval"][0]<=r["actual"]<=r["models"]["supported"]["error_interval"][1] for r in rs)
        groups[name]=dict(observed(rs),empirical_interval_coverage=hits/len(rs) if rs else None,paired_metrics=metrics(rs))
    # Count apparent certainty separately from observed success.
    groups["apparent_certainty"]={a:observed([r for r in rows if r["models"][a]["probabilities"]["0.9"]>=1-1e-12]) for a in ARMS}
    return groups

def parity_error(a,b):
    # R28 cached bins are sorted rather than in insertion order.
    if isinstance(a,dict) and isinstance(b,dict) and a.keys()==b.keys():
        return max((parity_error(a[k],b[k]) for k in a),default=0.)
    if isinstance(a,(list,tuple)) and isinstance(b,(list,tuple)) and len(a)==len(b):
        return max((parity_error(x,y) for x,y in zip(a,b)),default=0.)
    if type(a) in (float,int) and type(b) in (float,int):
        return abs(a-b) if math.isfinite(a) and math.isfinite(b) else math.inf
    return 0. if a==b else math.inf

def backtest(history,features,cells,replays,original):
    import json
    old={r["score_key"]:r for r in original["backtest"]["rows"]};out=[];folds=[];max_error=0.
    for a,b in ((.6,.7),(.7,.8),(.8,1.)):
        train,test,cut=split_first(history,a,b)
        if {p["chart_key"] for p in train}&{p["chart_key"] for p in test}:raise ValueError("Outer leakage")
        model=fit(train,features,cells,replays);rows=[]
        for p in test:
            sk=p["score_key"];pred,r,add=predict(model,p,features[sk],cells[sk])
            for arm in ARMS[:3]:
                observed=json.loads(json.dumps(pred[arm]));expected=old[sk]["models"][arm]
                error=parity_error(observed,expected);max_error=max(max_error,error)
                if (arm=="msd_strain" and observed!=expected) or error>1e-12:
                    raise ValueError("R28 forecast parity differs: "+arm+" "+str(error))
            rows.append({"score_key":sk,"chart_key":p["chart_key"],"actual":p["wife"],"rate":p["rate"],
                         "dominant":p["dominant"],"models":pred,"risk":r,"additive":add,
                         "replay":model[2].profile(replays[sk],evaluate=True) if sk in replays else None,
                         "additive_replay":model[3].profile(replays[sk],evaluate=True) if sk in replays else None})
        out+=rows;folds.append({"cutoff":cut.isoformat(),"policy":model[4],"metrics":metrics(rows),"risk_metrics":replay_metrics(rows),"support_summary":support_summary(rows)})
    if len(out)!=len(old) or {r["score_key"] for r in out}!=set(old):raise ValueError("R28 cohort differs")
    admitted=[r for r in out if r["models"]["supported"]["supported"]]
    interval_hits=sum(r["models"]["supported"]["error_interval"][0]<=r["actual"]<=r["models"]["supported"]["error_interval"][1] for r in admitted)
    return {"control_parity":True,"control_max_abs_error":max_error,"control_tolerance":1e-12,"paired":metrics(out),"supported_paired":metrics(admitted),"supported_n":len(admitted),
            "empirical_interval_coverage":interval_hits/len(admitted) if admitted else None,
            "risk_metrics":replay_metrics(out),"support_summary":support_summary(out),"folds":folds,"rows":out,
            "notes":"Additive model uses R28 binned features, not raw continuous strain. Support taper is experimental; empirical interval not a guaranteed bound."}
