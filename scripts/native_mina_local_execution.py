"""R28 local head-level execution features and chart-balanced risk tables.

Each head is counted exactly once. Simultaneous LeoBlack labels share its
weight; the prediction averages the corresponding risks. Fixed bins and
shrinkage are research hypotheses, not player speed or rating caps.
"""
from collections import defaultdict,Counter
import math
from statistics import mean
from .native_mina_probability_backtest import first_cells
from .native_mina_pattern_features import played_rows
from .native_mina_leoblack_features import NAMES

MIN_KEYS=20
MIN_HEADS=1000
ARMS=("global","pattern","local_strain","local_fatigue")

def local_bins(rows,rate,series,interval_groups):
    import numpy as np
    played=played_rows(rows,rate)
    times=np.array([t for _,t in played]);rel=times-times[0]
    t,graph,raw=series
    strain=np.interp(times,t,raw)
    # Past-only leaky strain exposure; integrate a piecewise-constant
    # approximation sampled at <=100ms, then at exact note times.
    edges=np.unique(np.concatenate((np.arange(times[0],times[-1],100.),times)))
    state=0.;burden=[];prev=edges[0]
    prior_strain=np.interp(np.concatenate((edges[:1],edges[:-1])),t,graph)
    for u,v in zip(edges,prior_strain):
        dt=(u-prev)/1000.;v=float(v)
        a=math.exp(-dt/30.);state=state*a+v*v*(1-a);burden.append(math.sqrt(max(0.,state)));prev=u
    burdens=np.interp(times,edges,burden)
    # Label masks grouped by union intervals; half-open, same as R26.
    labels=[[] for _ in played]
    for b in interval_groups:
        k=(b["pattern"],int(b["bpm_bin"]),bool(b["mixed"]))
        if k[0] not in NAMES or k[1]<0:raise ValueError("Invalid local label")
        for a,z in b["intervals"]:
            if not 0<=a<z:raise ValueError("Invalid interval")
            i,j=np.searchsorted(rel,[a,z],side="left")
            for ix in range(int(i),int(j)):labels[ix].append(k)
    out={};counts=Counter();start=times[0]
    for i,(mask,u) in enumerate(played):
        dt=u-times[i-1] if i else 0.
        if dt>250:start=u
        run=(u-start)/1000.
        # Use the structural row BPM as a fallback when no label is present.
        ls=tuple(sorted(set(labels[i]))) or (("unlabeled",20*math.floor(15000/dt/20+.5) if 0<dt<=250 else 0,False),)
        # strain bin 1 unit, burden bin 2 units, uninterrupted run 5/15/30s,
        # elapsed progress and immediate gap are distinct covariates.
        context=(math.floor(max(0.,float(strain[i]))),
                 math.floor(max(0.,float(burdens[i]))/2),
                 int(sum(run>=x for x in (5,15,30))),
                 min(3,int(4*rel[i]/rel[-1])),
                 int(dt>250))
        key=(ls,context)
        out[u]=key;counts[key]+=mask.bit_count()
    if sum(counts.values())!=sum(m.bit_count() for m,_ in played):raise ValueError("Local head inventory differs")
    return out,counts

def replay_counts(heads,anchors,at,rate,expected):
    n=Counter();m=Counter()
    if set(heads)!=set(anchors):raise ValueError("Local replay coordinates differ")
    for k,e in heads.items():
        key=at[anchors[k]*1000/rate];n[key]+=1;m[key]+=int(e[3]==5)
    if n!=expected:raise ValueError("Local replay head totals differ")
    return m

def encode_counts(counts,misses=None):
    return [{"labels":[list(x) for x in k[0]],"context":list(k[1]),"heads":n,
             **({"misses":misses[k]} if misses is not None else {})}
            for k,n in sorted(counts.items())]

def decode_counts(rows):
    out={}
    for b in rows:
        k=(tuple(tuple(x) for x in b["labels"]),tuple(b["context"]))
        n=b["heads"];m=b.get("misses",0)
        if k in out or not k[0] or not 0<=m<=n or n<=0:raise ValueError("Invalid local bin")
        out[k]=(n,m)
    return out

def table_keys(label,ctx):
    # Hierarchical, not all-or-nothing interaction.
    s,b,r,p,g=ctx
    return (("pattern",*label),("local_strain",*label,s),
            ("local_fatigue",*label,s,b,r,p,g))

class LocalRisk:
    def __init__(self,train,replays):
        groups=defaultdict(lambda:defaultdict(lambda:[0.,0.]))
        used=set()
        for _,p in first_cells(train):
            bins=replays.get(p["score_key"])
            if bins is None:continue
            ck=p["chart_key"];used.add(ck)
            for (labels,ctx),(n,m) in bins.items():
                v=groups[("global",)][ck];v[0]+=n;v[1]+=m
                w=1/len(labels)
                for label in labels:
                    for key in table_keys(label,ctx):
                        v=groups[key][ck];v[0]+=n*w;v[1]+=m*w
        if len(used)<30:raise ValueError("Insufficient replay training charts")
        self.totals={k:(len(v),math.fsum(x[0] for x in v.values()),math.fsum(x[1]/x[0] for x in v.values()))
                     for k,v in groups.items()}
        self.keys=len(used)

    def lookup(self,key):
        k,n,s=self.totals.get(key,(0,0.,0.))
        if k<MIN_KEYS or n<MIN_HEADS:return None
        return (max(0.,min(1.,s/k)),k)

    def row_risk(self,labels,ctx):
        global_r=self.lookup(("global",))
        if global_r is None:raise ValueError("Global replay support missing")
        # A missing label falls back to the global estimate and remains
        # explicitly marked unsupported, not a zero-risk note.
        base=[];local=[];fat=[];unknown=0;ls=fs=0
        for label in labels:
            a,b,c=(self.lookup(k) for k in table_keys(label,ctx))
            if a is None:unknown+=1
            x=global_r[0] if a is None else a[0]
            y=x
            if a is not None and b is not None:
                w=b[1]/(b[1]+20);y=(1-w)*x+w*b[0];ls+=1
            z=y
            if a is not None and b is not None and c is not None:
                w=c[1]/(c[1]+20);z=(1-w)*y+w*c[0];fs+=1
            base.append(x);local.append(y);fat.append(z)
        return (global_r[0],mean(base),mean(local),mean(fat)),unknown/len(labels),ls/len(labels),fs/len(labels)

    def profile(self,bins,*,evaluate=False):
        n=sum(x[0] for x in bins.values())
        if n<=0:raise ValueError("Empty local bins")
        sums=[0.]*4;brier=[0.]*4;errors=[0.]*4;unknown=ls=fs=0.;peak=0.
        for (labels,ctx),(h,m) in bins.items():
            risks,u,l,f=self.row_risk(labels,ctx)
            unknown+=h*u;ls+=h*l;fs+=h*f;peak=max(peak,risks[-1])
            for i,r in enumerate(risks):
                sums[i]+=h*r
                if evaluate:
                    brier[i]+=m*(1-r)**2+(h-m)*r*r
                    errors[i]+=h*abs(r-m/h)
        out={"heads":n,"risk":dict(zip(ARMS,[x/n for x in sums])),"peak_bin_risk":peak,
             "unsupported_label_share":unknown/n,"local_support":ls/n,"fatigue_support":fs/n}
        if evaluate:
            actual=sum(x[1] for x in bins.values())/n
            out.update(actual=actual,brier=dict(zip(ARMS,[x/n for x in brier])),
                       bin_mae=dict(zip(ARMS,[x/n for x in errors])))
        return out
