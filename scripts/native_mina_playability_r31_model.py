"""R31 exposure descriptors and explicitly exploratory completion scenarios.
Subjective difficulty and R23 reports are never completion labels.
"""
import math
from collections import defaultdict
from statistics import mean,median
from .native_mina_leoblack_features import NAMES,union

BPM_THRESHOLDS=(60,100,140,180,220,260,300,340,380,420)

def exposure(temporal,payload):
    duration=payload["report"]["duration_ms"]/1000.
    if duration<=0:raise ValueError("Invalid exposure duration")
    patterns={}
    for name in NAMES:
        subset=[b for b in payload["interval_groups"] if b["pattern"]==name]
        curves={}
        for bpm in BPM_THRESHOLDS:
            iv=union([tuple(x) for b in subset if b["bpm_bin"]>=bpm for x in b["intervals"]])
            seconds=math.fsum((z-a)/1000. for a,z in iv)
            longest=max(((z-a)/1000. for a,z in iv),default=0.)
            if not 0<=longest<=seconds+1e-8 or seconds>duration+1e-8:
                raise ValueError("Pattern exposure exceeds duration")
            curves[str(bpm)]=[seconds,longest]
        patterns[name]=curves
    fat=temporal["fatigue"];raw=temporal["strain"]["raw"]
    return {"duration":duration,"longest_run":fat["longest_uninterrupted_seconds"],
            "strain_p95":raw["p95"],"patterns":patterns}

def distance(a,b):
    # Equal contributions from duration, strain, and pattern speed-duration.
    # Fixed log transforms avoid learning a high-dimensional classifier
    # from twelve attempts. No BPM cap, no subjective label.
    g=mean((math.log1p(a[k])-math.log1p(b[k]))**2 for k in ("duration","longest_run"))
    s=(math.log1p(a["strain_p95"])-math.log1p(b["strain_p95"]))**2
    d=[]
    for name in NAMES:
        for bpm in BPM_THRESHOLDS:
            x,y=a["patterns"][name][str(bpm)],b["patterns"][name][str(bpm)]
            if max(x[0],y[0])>0:
                d.extend((math.log1p(i)-math.log1p(j))**2 for i,j in zip(x,y))
    return (g+s+(mean(d) if d else 0.))/3

def completion_scenario(candidate,evidence):
    # Unique started ChartKeys, manual outcomes only. Beta(1,1) prior;
    # weighted fractional counts are a sensitivity heuristic, not a
    # calibrated posterior for this specific chart.
    bykey={}
    for row in evidence:
        k=row["chart_key"]
        if row["outcome"] not in ("completed","failed","abandoned") or k==candidate["chart_key"]:continue
        if k in bykey:raise ValueError("Duplicate attempt ChartKey")
        bykey[k]=row
    rs=list(bykey.values());n=len(rs);c=sum(r["outcome"]=="completed" for r in rs)
    weights=[1/(1+distance(candidate["exposure"],r["exposure"])) for r in rs]
    mass=math.fsum(weights)
    a=1+math.fsum(w for r,w in zip(rs,weights) if r["outcome"]=="completed")
    b=1+math.fsum(w for r,w in zip(rs,weights) if r["outcome"]!="completed")
    return {"started":n,"completed":c,"global_scenario":(c+1)/(n+2),"local_scenario":a/(a+b),
            "weighted_success_mass":a-1,"weighted_failure_mass":b-1,
            "effective_keys":mass*mass/math.fsum(w*w for w in weights) if weights else 0.,
            "similarity_mass":mass,"scenario_sd":math.sqrt(a*b/((a+b)**2*(a+b+1))),
            "calibrated":False,"notes":"Exploratory weighted completion scenario, not a validated individual probability."}

def historical_support(ex,history):
    # Historical successful scores are positive witnesses only. No inference
    # of failures from missing scores. Count each chart once per condition.
    out=[]
    for name in NAMES:
        for bpm in BPM_THRESHOLDS:
            t,l=ex["patterns"][name][str(bpm)]
            if t<1.:continue
            witnesses={r["chart_key"] for r in history if
                r["exposure"]["patterns"][name][str(bpm)][0]>=t-1e-9 and
                r["exposure"]["patterns"][name][str(bpm)][1]>=l-1e-9}
            out.append({"pattern":name,"bpm_at_least":bpm,"seconds":t,"longest_seconds":l,"witness_keys":len(witnesses)})
    return {"conditions":out,"min_witness_keys":min((x["witness_keys"] for x in out),default=None),
            "unsupported_conditions":sum(x["witness_keys"]==0 for x in out),
            "notes":"Pattern-wise positive witnesses, not joint all-pattern or fatigue limits. No hard ceiling."}

def compare_exposure(attempts):
    """Describe observed exposures by outcome, never infer a causal limit."""
    groups={"completed":[r for r in attempts if r["outcome"]=="completed"],
            "noncompleted":[r for r in attempts if r["outcome"] in ("failed","abandoned")]}
    out={}
    for k,rs in groups.items():
        ex=[r["exposure"] for r in rs]
        if not ex:out[k]={"n":0};continue
        patterns=[]
        for name in NAMES:
            for bpm in BPM_THRESHOLDS:
                xs=[v["patterns"][name][str(bpm)] for v in ex]
                active=[(t,l) for t,l in xs if t>=1.]
                if active:patterns.append({"pattern":name,"bpm_at_least":bpm,"charts_with_at_least_1s":len(active),
                                          "median_exposure_seconds":median(t for t,l in xs),
                                          "max_exposure_seconds":max(t for t,l in xs),
                                          "max_contiguous_seconds":max(l for t,l in xs)})
        out[k]={"n":len(ex),"duration_median":median(x["duration"] for x in ex),
                "duration_max":max(x["duration"] for x in ex),
                "longest_run_median":median(x["longest_run"] for x in ex),
                "strain_p95_median":median(x["strain_p95"] for x in ex),"patterns":patterns}
    return out

def select_queue(rows,limit=12):
    # Modes express objective risk/gain tradeoffs, not subjective comfort.
    ready=[r for r in rows if r.get("admitted")]
    def tie(r):return (r["chart_key"],r["rate"])
    def p(r):return r["completion"]["local_scenario"]
    def q(r):return r["models"]["supported"]["robust_p90"]
    def g(r):return r["gain"]["expected_gain"]
    def adjusted(r):return r["gain_per_attempt"]["local_scenario"]
    orders={
        "conservative":sorted(ready,key=lambda r:(-p(r),-q(r),r["risk"]["risk"]["local_strain"],-adjusted(r),*tie(r))),
        "balanced":sorted(ready,key=lambda r:(-adjusted(r),-q(r),*tie(r))),
        "challenge":sorted(ready,key=lambda r:(-g(r),-q(r),*tie(r)))}
    used=set();out=[]
    # Interleave to avoid making mode perfectly confounded with play order.
    while len(out)<limit:
        changed=False
        for mode,rs in orders.items():
            for r in rs:
                if r["chart_key"] in used:continue
                used.add(r["chart_key"]);out.append(dict(r,mode=mode));changed=True;break
            if len(out)>=limit:break
        if not changed:break
    return out
