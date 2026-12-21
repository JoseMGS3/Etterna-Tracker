"""R32 research helpers: geometry families and causal recorded-session context."""
from collections import defaultdict,Counter
from statistics import mean
import hashlib
import math
import numpy as np
from tracker.desktop_insights import timestamp
from .native_mina_probability_backtest import first_cells,split_first
from .native_mina_local_accuracy import fit_base,base_predict,calibration,predict,shift
from .native_mina_supported_model import support_policy,supported_prediction,metrics
from .native_mina_local_execution import LocalRisk

def signature(rows):
    masks=np.asarray([m for m,t in rows],dtype=np.uint8)
    t=np.asarray([t for m,t in rows],dtype=np.float64)
    if len(t)<2 or not np.isfinite(t).all() or np.any(np.diff(t)<0) or t[-1]<=t[0] or np.any(masks==0) or np.any(masks>15):
        raise ValueError("Invalid family geometry")
    t=t-t[0]
    return hashlib.sha256(masks.tobytes()).hexdigest(),t

def families(geometries,*,presigned=False):
    """Connected components of equal mask order and relative timing.
    No mirror/permutation, inserted/deleted notes or time-scale matching.
    Bounds fixed before examining outcomes. Transitive edges may chain.
    """
    buckets=defaultdict(list);parent={k:k for k in geometries};edges=[]
    def find(k):
        while parent[k]!=k:
            parent[k]=parent[parent[k]];k=parent[k]
        return k
    for k,rows in sorted(geometries.items()):
        h,t=rows if presigned else signature(rows)
        for j,u in buckets[h]:
            if len(t)!=len(u):raise ValueError("Mask digest collision")
            d=np.abs(t-u)
            if float(d.max())<=.025 and float(np.sqrt(np.mean(d*d)))<=.005:
                a,b=find(k),find(j);parent[max(a,b)]=min(a,b)
                edges.append({"a":j,"b":k,"max_seconds":float(d.max()),"rms_seconds":float(np.sqrt(np.mean(d*d)))})
        buckets[h].append((k,t))
    return {k:find(k) for k in parent},edges

def grouped_rows(rows,family):
    return [dict(p,chart_key=family[p["chart_key"]],original_chart_key=p["chart_key"]) for p in rows]

def session_context(history):
    """Context of recorded eligible scores only; no inference of unsaved plays.
    A 30 minute gap starts a new session. Previous timestamps strictly earlier.
    """
    dated=sorted((timestamp(p["date_time"]),p["score_key"],p) for p in history)
    out={};recent=[];start=None;last=None;i=0
    while i<len(dated):
        t=dated[i][0];j=i+1
        while j<len(dated) and dated[j][0]==t:j+=1
        gap=(t-last).total_seconds() if last else None
        if gap is None or gap>1800:recent=[];start=t
        for _,key,p in dated[i:j]:
            same=[q for _,q in recent if q["dominant"]==p["dominant"]]
            # Only strictly earlier scores. Count and score summaries are
            # proxies for state, not measured physical fatigue.
            out[key]=[math.log1p(len(recent)),math.log1p((t-start).total_seconds()/60),
                      math.log1p(min(gap or 0,1800)/60),math.log1p(len(same)),
                      mean(q["wife"] for _,q in recent[-3:]) if recent else .95,
                      mean(q["wife"] for q in same[-3:]) if same else .95]
        recent.extend((t,p) for _,_,p in dated[i:j]);last=t;i=j
    return out

def backtest(history,features,cells,replays,family,original):
    # Outer original chronological first-cell cohort, no training family
    # overlaps. Inner functions receive family IDs in place of ChartKeys;
    # this also deduplicates neighbors and calibration at family/rate level.
    context=session_context(history);out=[];folds=[]
    old={r["score_key"]:r for r in original["backtest"]["rows"]}
    for a,b in ((.6,.7),(.7,.8),(.8,1.)):
        train,test,cut=split_first(history,a,b)
        held={family[p["chart_key"]] for p in test}
        filtered=[p for p in train if family[p["chart_key"]] not in held]
        tr=grouped_rows(filtered,family);te=grouped_rows(test,family)
        training_context=session_context(filtered)
        original_base=fit_base(train,features)
        for p in test:
            sk=p["score_key"];v=base_predict(original_base,p,features[sk])
            if sk not in old:raise ValueError("Original test cohort differs")
            from .native_mina_supported_model import parity_error
            if parity_error(v,old[sk]["models"]["msd_strain"])>1e-12:raise ValueError("Original base forecast differs: "+sk)
        if {p["chart_key"] for p in tr}&held:raise ValueError("Outer family leakage")
        base=fit_base(tr,features);risk=LocalRisk(tr,replays);cal=calibration(tr,features,cells,replays)
        policy=support_policy(tr,features,cells,replays)
        # Fixed ridge on inner chronological out-of-family residuals.
        # Online context includes earlier observed scores, including earlier
        # held-out scores, but never same-timestamp/future scores. Separate arm.
        inner=[]
        for x,y in ((.6,.8),(.8,1.)):
            past,valid,_=split_first(tr,x,y);bm=fit_base(past,features)
            for p in valid:
                sk=p["score_key"];v=base_predict(bm,p,features[sk])
                inner.append((training_context[sk],p["wife"]-v["point"],p["chart_key"]))
        count=Counter(k for _,_,k in inner);w=np.asarray([1/count[k] for _,_,k in inner]);w/=w.sum()
        X=np.asarray([x for x,_,_ in inner]);y=np.asarray([y for _,y,_ in inner])
        center=np.average(X,axis=0,weights=w);scale=np.maximum(np.sqrt(np.average((X-center)**2,axis=0,weights=w)),.01)
        z=(X-center)/scale;bias=float(w@y)
        beta=np.linalg.solve(z.T@(w[:,None]*z)+.1*np.eye(z.shape[1]),z.T@(w*(y-bias)))
        rows=[]
        for p in te:
            sk=p["score_key"];pred,r=predict(base,cal,risk,p,features[sk],cells[sk])
            pred["supported"]=supported_prediction(pred,r,cal,policy)
            # Centered adjustment isolates session covariates; compare with
            # a matched global-bias arm fit on identical inner residuals.
            v=pred["msd_strain"];pred["session_bias_control"]=shift(v,bias,1.)
            pred["session_context"]=shift(v,bias+float(((np.asarray(context[sk])-center)/scale)@beta),1.)
            if sk not in old or old[sk]["actual"]!=p["wife"]:raise ValueError("Original test label differs")
            rows.append({"score_key":sk,"chart_key":p["original_chart_key"],"family":p["chart_key"],"actual":p["wife"],
                         "rate":p["rate"],"dominant":p["dominant"],"models":pred,"session_context":context[sk]})
        out+=rows;folds.append({"cutoff":cut.isoformat(),"train_original":len(train),"train_family_purged":len(tr),
            "removed_train_scores":len(train)-len(tr),"test":len(rows),"family_overlap":0,
            "inner_context_rows":len(inner),"session_beta":beta.tolist(),"metrics":metrics(rows)})
    if {r["score_key"] for r in out}!=set(old) or len(out)!=len(old):raise ValueError("Original outer cohort differs")
    from .native_mina_probability_v2 import crps
    def extra(arm):
        return {"mae_pp":100*mean(abs(r["models"][arm]["point"]-r["actual"]) for r in out),
                "crps_pp":100*mean(crps(r["models"][arm]["distribution"],r["actual"]) for r in out),
                "bias_pp":100*mean(r["models"][arm]["point"]-r["actual"] for r in out)}
    return {"folds":folds,"paired_original":metrics(list(old.values())),"paired_family":metrics(out),
            "session_online":{a:extra(a) for a in ("session_bias_control","session_context")},
            "rows":out,"notes":"Same outer scores. Family IDs alter inner first-cell and neighbor grouping. Session arm uses strictly earlier recorded outcomes online; not a cold-start forecast or causal warm-up estimate."}
