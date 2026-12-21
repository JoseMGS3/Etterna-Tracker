"""R27: chart-disjoint replay risk and presence-aware temporal forecasts.

Risk is conditional on a detected label in recorded plays, not a probability
of completion. Overlapping label exposure is never interpreted as note mass.
"""
from collections import defaultdict
from statistics import mean
import math
from .native_mina_probability_backtest import first_cells,split_first
from .native_mina_temporal_model import feature_groups,NEIGHBORS,THRESHOLDS
from .native_mina_leoblack_features import NAMES
from .native_mina_probability_v2 import crps

ARMS={"msd_strain":("msd","strain"),"msd_strain_leo":("msd","strain","leo"),
      "presence":("msd","strain","presence"),"risk":("msd","strain","risk"),
      "context":("msd","strain","context"),"presence_context":("msd","strain","presence","context")}
MIN_KEYS=20
MIN_HEADS=1000

def presence(v):
    if len(v)!=3*len(NAMES):raise ValueError("Wrong LeoBlack vector")
    out=[]
    for i in range(0,len(v),3):
        c,median,p90=v[i:i+3]
        if not all(math.isfinite(x) for x in (c,median,p90)) or not 0<=c<=1.00000001 or not 0<=median<=p90:
            raise ValueError("Invalid pattern coverage or BPM")
        # Each BPM coordinate vanishes continuously with exposure.
        # The scale is fixed (log 601), not an upper BPM cap.
        w=math.sqrt(min(c,1.))
        out.extend((w,w*median/math.log(601),w*p90/math.log(601)))
    return out

def context(f,edges):
    t=f["temporal"]
    return (int(t["strain"]["raw"]["p95"]>=edges[0]),
            int(t["fatigue"]["duration_seconds"]>=edges[1]))

def label(b):return (b["pattern"],int(b["bpm_bin"]),bool(b["mixed"]))

class Curves:
    def __init__(self,train,features,replays):
        import numpy as np
        rows=[p for _,p in first_cells(train) if p["score_key"] in features]
        if len({p["chart_key"] for p in rows})<30:raise ValueError("Insufficient curve training keys")
        self.edges=(float(np.median([features[p["score_key"]]["temporal"]["strain"]["raw"]["p95"] for p in rows])),
                    float(np.median([features[p["score_key"]]["temporal"]["fatigue"]["duration_seconds"] for p in rows])))
        groups=defaultdict(lambda:defaultdict(lambda:[0,0]))
        for p in rows:
            r=replays.get(p["score_key"])
            if r is None:continue
            if r["chart_key"]!=p["chart_key"]:raise ValueError("Replay ChartKey differs")
            ctx=context(features[p["score_key"]],self.edges)
            for b in r["bins"]:
                n,m=b["heads"],b["misses"]
                if not 0<=m<=n or n<=0:raise ValueError("Invalid replay bin")
                k=label(b)
                for g in (("all",),("base",*k),("ctx",*k,*ctx)):
                    v=groups[g][p["chart_key"]];v[0]+=n;v[1]+=m
        self.groups={g:{k:(n,m,m/n) for k,(n,m) in keys.items()} for g,keys in groups.items()}
        self.totals={g:(len(keys),sum(x[0] for x in keys.values()),math.fsum(x[2] for x in keys.values())) for g,keys in self.groups.items()}

    def estimate(self,g,exclude):
        count,heads,total=self.totals.get(g,(0,0,0.))
        old=self.groups.get(g,{}).get(exclude)
        if old is not None:count-=1;heads-=old[0];total-=old[2]
        if count<MIN_KEYS or heads<MIN_HEADS:return None
        return {"risk":max(0.,min(1.,total/count)),"keys":count,"heads":heads}

    def export(self):
        rows=[]
        for g,(count,heads,total) in sorted(self.totals.items()):
            if g[0]=="all":continue
            rows.append({"label":list(g),"keys":count,"heads":heads,"risk":total/count,
                         "supported":count>=MIN_KEYS and heads>=MIN_HEADS})
        return rows

    def risks(self,k,ctx,exclude):
        base=self.estimate(("base",*k),exclude)
        contextual=self.estimate(("ctx",*k,*ctx),exclude)
        # No extrapolation into unsupported BPM bins. Context can only refine
        # a supported base bin, with fixed 20-key shrinkage.
        if base is None:return None,None
        if contextual is None:return base["risk"],base["risk"]
        w=contextual["keys"]/(contextual["keys"]+20)
        return base["risk"],(1-w)*base["risk"]+w*contextual["risk"]

    def profile(self,p,f):
        ctx=context(f,self.edges);total=known=0.;base=adjusted=0.;weighted_base=weighted_ctx=0.
        duration=f["leo"]["report"]["duration_ms"]
        if duration<=0:raise ValueError("Invalid chart duration")
        for b in f["leo"]["interval_groups"]:
            amount=sum(y-x for x,y in b["intervals"])/duration
            if amount<0 or not math.isfinite(amount):raise ValueError("Invalid exposure")
            total+=amount
            a,c=self.risks(label(b),ctx,p["chart_key"])
            if a is None:continue
            known+=amount;base+=amount*a;adjusted+=amount*c
            weighted_base=max(weighted_base,amount*a);weighted_ctx=max(weighted_ctx,amount*c)
        # Denominator is label-time, which may exceed chart duration.
        # Unknown remains a separate coordinate; no claim of zero risk.
        return {"base":[base/known if known else 0.,weighted_base,max(0.,1-known/total) if total else 1.],
                "context":[adjusted/known if known else 0.,weighted_ctx,max(0.,1-known/total) if total else 1.],
                "known_label_exposure":known,"total_label_exposure":total}

def groups(p,f,curves):
    g=feature_groups(p,f["temporal"])
    risk=curves.profile(p,f)
    return dict(g,leo=f["leo_vector"],presence=presence(f["leo_vector"]),
                risk=risk["base"],context=risk["context"])

def fit(train,features,replays):
    import numpy as np
    c=Curves(train,features,replays)
    rows=[p for _,p in first_cells(train) if p["score_key"] in features]
    vecs=[groups(p,features[p["score_key"]],c) for p in rows]
    mats={};scales={}
    for g in ("msd","strain","leo","presence","risk","context"):
        m=np.asarray([v[g] for v in vecs],dtype=float)
        if not np.all(np.isfinite(m)):raise ValueError("Nonfinite features")
        center=np.median(m,axis=0);q=np.quantile(m,[.25,.75],axis=0)
        # Original scales for exact controls; risk magnitudes are probabilities.
        # Fixed floors avoid exploding nearly absent or very small coordinates.
        floor=.001 if g in ("risk","context") else .1
        scale=np.maximum(q[1]-q[0],floor)
        mats[g]=(m-center)/scale;scales[g]=(center,scale)
    return rows,mats,scales,c

def predict(model,p,f):
    import numpy as np
    rows,mats,scales,c=model;v=groups(p,f,c)
    ds={g:np.mean((mats[g]-(np.asarray(v[g])-center)/scale)**2,axis=1) for g,(center,scale) in scales.items()}
    out={}
    for arm,gs in ARMS.items():
        d=sum(ds[g] for g in gs)/len(gs);chosen=[];seen=set()
        for i in sorted(range(len(rows)),key=lambda i:(float(d[i]),rows[i]["score_key"])):
            k=rows[i]["chart_key"]
            if k==p["chart_key"] or k in seen:continue
            seen.add(k);chosen.append(i)
            if len(chosen)==NEIGHBORS:break
        if len(chosen)!=NEIGHBORS:raise ValueError("Insufficient independent neighbors")
        w=1/(1+d[chosen]);w=w/w.sum();y=np.array([rows[i]["wife"] for i in chosen])
        out[arm]={"point":float(np.dot(w,y)),"probabilities":{str(t):float(np.dot(w,y>=t)) for t in THRESHOLDS},
                  "nearest_distance":float(d[chosen[0]]),"effective_keys":float(1/np.sum(w*w)),
                  "distribution":sorted((float(a),float(b)) for a,b in zip(y,w))}
    return out,c.profile(p,f)

def policy(train,features,replays):
    import numpy as np
    predictions=[]
    for a,b in ((.6,.8),(.8,1.)):
        past,held,_=split_first(train,a,b)
        if {p["chart_key"] for p in past}&{p["chart_key"] for p in held}:raise ValueError("Inner ChartKey leakage")
        m=fit(past,features,replays)
        for p in held:
            if p["score_key"] not in features:continue
            pred,risk=predict(m,p,features[p["score_key"]]);predictions.append((p,pred,risk))
    good=[r for p,_,r in predictions if p["wife"]>=.90 and r["context"][2]<1.]
    if len(good)<30:raise ValueError("Insufficient supported inner risk evidence")
    return {"distance_p95":{a:float(np.quantile([v[a]["nearest_distance"] for _,v,_ in predictions],.95)) for a in ARMS},
            "risk_p95":[float(np.quantile([r["context"][i] for r in good],.95)) for i in range(3)],
            "inner_rows":len(predictions),"inner_successful_risk_rows":len(good)}

def admissible(pred,risk,limits,arm,gate=False):
    a=pred[arm]
    ok=a["nearest_distance"]<=limits["distance_p95"][arm] and a["probabilities"]["0.9"]>=.7 and a["probabilities"]["0.93"]>=.5
    if gate:ok=ok and risk["known_label_exposure"]>0 and all(x<=v for x,v in zip(risk["context"],limits["risk_p95"]))
    return ok

def replay_eval(model,p,f,replay):
    if replay is None:return []
    c=model[3];ctx=context(f,c.edges);global_r=c.estimate(("all",),p["chart_key"]);out=[]
    for b in replay["bins"]:
        a,v=c.risks(label(b),ctx,p["chart_key"])
        if a is None or global_r is None:continue
        out.append({"pattern":b["pattern"],"bpm":b["bpm_bin"],"mixed":b["mixed"],"heads":b["heads"],"actual":b["misses"]/b["heads"],
                    "global":global_r["risk"],"bpm_risk":a,"context_risk":v})
    return out

def summary(rows):
    return {a:{"n":len(rows),"mae_pp":100*mean(abs(r["models"][a]["point"]-r["actual"]) for r in rows),
               "bias_pp":100*mean(r["models"][a]["point"]-r["actual"] for r in rows),
               "crps_pp":100*mean(crps(r["models"][a]["distribution"],r["actual"]) for r in rows),
               "brier":{str(t):mean((r["models"][a]["probabilities"][str(t)]-(r["actual"]>=t))**2 for r in rows) for t in THRESHOLDS}}
            for a in ARMS} if rows else {}

def risk_summary(rows):
    matched=[r for r in rows if r["replay_bins"]]
    bykey=defaultdict(list)
    for r in matched:bykey[r["chart_key"]].extend(r["replay_bins"])
    return {"matched_scores":len(matched),"matched_keys":len(bykey),"label_bins":sum(map(len,bykey.values())),
            "mae_pp":{a:100*mean(mean(abs(b[a]-b["actual"]) for b in bins) for bins in bykey.values())
                      for a in ("global","bpm_risk","context_risk")} if bykey else {},
            "notes":"Paired supported label bins, equal ChartKey weight. Overlapping labels are not independent."}

def observed_rate_choices(rows):
    bykey=defaultdict(list)
    for r in rows:bykey[r["chart_key"]].append(r)
    multi=[rs for rs in bykey.values() if len({round(r["rate"],4) for r in rs})>=2]
    out={}
    for a in (*ARMS,"strain_risk_gate"):
        picked=[];abstained=0
        for rs in multi:
            eligible=[r for r in rs if r["gates"][a]]
            if not eligible:abstained+=1;continue
            r=max(eligible,key=lambda r:(r["rate"],r["score_key"]))
            picked.append({k:r[k] for k in ("chart_key","score_key","rate","actual")})
        out[a]={"multi_rate_keys":len(multi),"selected":len(picked),"abstained":abstained,
                "ge90":sum(r["actual"]>=.9 for r in picked),"ge93":sum(r["actual"]>=.93 for r in picked),
                "mean_rate":mean(r["rate"] for r in picked) if picked else None,"rows":picked}
    return out

def backtest(history,features,replays,original):
    controls={r["score_key"]:r for r in original["backtest"]["rows"]};out=[];folds=[]
    for a,b in ((.6,.7),(.7,.8),(.8,1.)):
        train,test,cut=split_first(history,a,b)
        if {p["chart_key"] for p in train}&{p["chart_key"] for p in test}:raise ValueError("Outer leakage")
        limits=policy(train,features,replays);m=fit(train,features,replays);rows=[]
        for p in test:
            sk=p["score_key"];pred,risk=predict(m,p,features[sk])
            for arm in ("msd_strain","msd_strain_leo"):
                if {k:v for k,v in pred[arm].items() if k!="distribution"}!=controls[sk]["models"][arm]:
                    raise ValueError("R26 control forecast differs")
            gates={a:admissible(pred,risk,limits,a) for a in ARMS}
            gates["strain_risk_gate"]=admissible(pred,risk,limits,"msd_strain",True)
            rows.append({"score_key":sk,"chart_key":p["chart_key"],"rate":p["rate"],"actual":p["wife"],"dominant":p["dominant"],
                         "models":pred,"risk":risk,"gates":gates,"replay_bins":replay_eval(m,p,features[sk],replays.get(sk))})
        out+=rows;folds.append({"cutoff":cut.isoformat(),"train":len(m[0]),"test":len(rows),"policy":limits,
                               "curve_context_edges":m[3].edges,"training_curves":m[3].export(),"metrics":summary(rows),"risk_metrics":risk_summary(rows),
                               "rate_choices":observed_rate_choices(rows)})
    if set(controls)!={r["score_key"] for r in out} or len(controls)!=len(out):raise ValueError("R26 cohort differs")
    gates={}
    for a in (*ARMS,"strain_risk_gate"):
        rs=[r for r in out if r["gates"][a]]
        gates[a]={"selected":len(rs),"ge90":sum(r["actual"]>=.9 for r in rs),"ge93":sum(r["actual"]>=.93 for r in rs),
                  "rejected_ge90":sum(r["actual"]>=.9 and not r["gates"][a] for r in out)}
    return {"folds":folds,"paired":summary(out),"risk_metrics":risk_summary(out),"gates":gates,"rows":out,
            "control_parity":True,"notes":"Risk curves trained on first cells before each fold, leave own ChartKey out for training features. Context uses chart-level strain P95 and duration, not local strain. No completion forecast."}
