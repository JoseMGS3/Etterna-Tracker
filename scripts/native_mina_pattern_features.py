"""R24 research: temporal strain and explicit 4K transition BPM.

Ethan reference: JoseMGS3/Ethan f4af1be340ca961e72d14bd953cc351c1f5db878.
MIT license in ethan_reference/LICENSE. Only relative parser import and
raw-strain return field differ from upstream algorithm.py.
The BPM labels here are independent structural primitives, NOT LeoBlack
or Mania Hub pattern classification. Tap/hold-head geometry only.
"""
import math
from collections import defaultdict
from statistics import median
from time import perf_counter

ETHAN_REV="f4af1be340ca961e72d14bd953cc351c1f5db878"
POLICY="r24_temporal_features_v1"
MAX_GAP_MS=250.
BPM_BIN=10

def played_rows(rows,rate):
    if not math.isfinite(rate) or not .7<=rate<=2.:raise ValueError("Rate out of research domain")
    out=[];last=-1.
    for mask,t in rows:
        if type(mask) is not int or not 1<=mask<=15 or not math.isfinite(t) or not 0<=t<=3600 or t<=last:
            raise ValueError("Nonpositive interval or invalid native row")
        out.append((mask,t*1000/rate));last=t
    if len(out)<2:raise ValueError("Too few rows")
    return out

def transition(a,b,c=None):
    if a==b:return "single_jack" if a.bit_count()==1 else "repeated_chord"
    if a&b:return "overlap"
    if a.bit_count()==b.bit_count()==1:
        if c==b:return "single_trill_return"
        return "single_disjoint"
    return "chord_disjoint"

def quantile(values,q):
    ordered=sorted(values);i=(len(ordered)-1)*q;lo=int(i)
    return ordered[lo]+(ordered[min(lo+1,len(ordered)-1)]-ordered[lo])*(i-lo)

def pattern_profile(rows):
    groups=defaultdict(list);breaks=0;prev=None;transitions=[]
    for i,((a,t),(b,u)) in enumerate(zip(rows,rows[1:])):
        dt=u-t
        if not 0<dt<=MAX_GAP_MS:breaks+=1;prev=None;continue
        kind=transition(a,b,prev)
        bpm=15000/dt;groups[kind].append((bpm,dt));transitions.append((t,u,kind,bpm));prev=a
    total=sum(map(len,groups.values()));out={}
    for k,values in sorted(groups.items()):
        bpms=[b for b,_ in values];bins=defaultdict(int)
        for b in bpms:bins[math.floor(b/BPM_BIN+.5)*BPM_BIN]+=1
        mode=min(bins,key=lambda x:(-bins[x],x))
        out[k]={"n":len(values),"share":len(values)/total,"median_bpm_1_4":median(bpms),
                "p90_bpm_1_4":quantile(bpms,.9),"mode_bin_bpm_1_4":mode,
                "mode_bin_share":bins[mode]/len(values),"duration_seconds":sum(dt for _,dt in values)/1000,
                "bins":dict(sorted(bins.items()))}
    # Also expose same-lane intervals, distinct from inter-row BPM.
    same=defaultdict(list);last={}
    for mask,t in rows:
        for lane in range(4):
            if mask&(1<<lane):
                if lane in last and 0<t-last[lane]<=MAX_GAP_MS:same[lane].append(15000/(t-last[lane]))
                last[lane]=t
    return {"transition_count":total,"gap_count":breaks,"patterns":out,
            "same_lane_bpm_1_4":{str(k):{"n":len(v),"median":median(v),"p90":quantile(v,.9)} for k,v in same.items()},
            "notes":"Each interval <=250ms assigned one structural category. BPM=15000/dt_ms; bins 10 BPM. No Mania Hub equivalence."},transitions

def ethan_profile(rows):
    import numpy as np
    from .ethan_reference.algorithm import calculate_notes
    notes=[(lane,t) for mask,t in rows for lane in range(4) if mask&(1<<lane)]
    if {k for k,_ in notes}!=set(range(4)):raise ValueError("Ethan requires all four columns in reference implementation")
    # Upstream preprocess_notes truncates time_ms to int. Reject collisions
    # before the upstream same-column division by zero, never repair silently.
    if len({(k,int(t)) for k,t in notes})!=len(notes):raise ValueError("Ethan integer-ms collision")
    with np.errstate(divide="raise",invalid="raise",over="raise"):
        sr,t,d,f=calculate_notes(notes,keycount=4,mod="NM",od=9)
    if not np.isfinite(sr) or len(t)<2 or np.any(np.diff(t)<=0):raise ValueError("Invalid Ethan result")
    # Midpoint integration on <=100ms cells, time-weighted, not corner-count
    # weighted. Include a fractional last cell. Window means integrate the
    # original piecewise-linear curve at corners plus exact window endpoints.
    def summarize(v):
        v=np.asarray(v,dtype=float)
        if v.shape!=t.shape or not np.all(np.isfinite(v)):raise ValueError("Invalid Ethan strain/factor")
        edges=np.append(np.arange(t[0],t[-1],100.),t[-1]);width=np.diff(edges)
        vals=np.interp((edges[1:]+edges[:-1])/2,t,v);idx=np.argsort(vals);cdf=np.cumsum(width[idx])
        def q(p):return float(vals[idx[min(len(idx)-1,int(np.searchsorted(cdf,p*cdf[-1])))]] )
        cumulative=np.concatenate(([0.],np.cumsum((v[1:]+v[:-1])*.5*np.diff(t))))
        def integral(x):
            i=np.clip(np.searchsorted(t,x,side="right")-1,0,len(t)-2);dt=x-t[i]
            return cumulative[i]+dt*(v[i]+np.interp(x,t,v))*.5
        windows={}
        for sec in (5,10,30):
            w=sec*1000
            if t[-1]-t[0]<w:windows[str(sec)]=None;continue
            starts=np.unique(np.concatenate((edges[edges<=t[-1]-w],[t[-1]-w])))
            m=(integral(starts+w)-integral(starts))/w;i=int(np.argmax(m))
            windows[str(sec)]={"mean":float(m[i]),"start_ms":float(starts[i])}
        peak=int(np.argmax(v))
        return {"max":float(v[peak]),"peak_ms":float(t[peak]),"p50":q(.5),"p90":q(.9),"p95":q(.95),"p99":q(.99),
                "mean":float(cumulative[-1]/(t[-1]-t[0])),"sustained":windows}
    out={"sr":float(sr),"od":9,"note_count":len(notes),"duration_ms":float(t[-1]-t[0]),"corner_count":len(t),
         "graph":summarize(d),"raw":summarize(f["Raw Strain"]),
         "factors":{k:summarize(v) for k,v in f.items() if k!="Raw Strain"}}
    return out,(t,d,f["Raw Strain"])

def analyze(rows,rate):
    tick=perf_counter();played=played_rows(rows,rate)
    patterns,transitions=pattern_profile(played)
    strain,series=ethan_profile(played)
    return {"rate":rate,"policy":POLICY,"ethan_revision":ETHAN_REV,"patterns":patterns,"strain":strain,
            "seconds":perf_counter()-tick},series,transitions
