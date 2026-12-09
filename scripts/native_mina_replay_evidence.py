"""Read-only reconciliation of serialized replay evidence, not score repair."""
from collections import Counter
from functools import lru_cache
import math
import re
import struct

WINDOWS=(22.5,45.,90.,135.,180.)
def f32(x):return struct.unpack("<f",struct.pack("<f",x))[0]
def judge(x):return next((i for i,w in enumerate(WINDOWS) if abs(f32(f32(x)*1000.))<=w),5)

def heads(raw):
    for line in raw.splitlines():
        a=line.split()
        if a[0]!="H" and (len(a)==3 or int(a[3]) in (1,2,5)):
            yield a[1]

def inward_float32(value,lower):
    # Return the nearest representable positive Float32 inside the interval.
    rounded=f32(value)
    if (lower and rounded<value) or (not lower and rounded>value):
        bits=struct.unpack("<I",struct.pack("<f",rounded))[0]
        rounded=struct.unpack("<f",struct.pack("<I",bits+(1 if lower else -1)))[0]
    return rounded

def rounding_evidence(raw,expected):
    """Feasibility, not proof of the original unrounded values.
    Each six-decimal field represents an interval of width 1 microsecond.
    Enumerate only adjacent possible categories, solve boundary flows.
    """
    fixed=[0]*6;ambiguous=[0]*5
    for token in heads(raw):
        value=float(token)
        lo=hi=judge(value)
        if re.fullmatch(r"[+-]?\d+\.\d{6}",token) and value!=1.:
            # Closed decimal interval, restricted to representable Float32.
            # Exact tie behavior is not recoverable; label as compatibility.
            low=inward_float32(max(0.,abs(value)-.0000005),True)
            high=inward_float32(abs(value)+.0000005,False)
            if low<=high:lo,hi=judge(low),judge(high)
        if hi==lo:fixed[lo]+=1
        elif hi==lo+1:ambiguous[lo]+=1
        else:raise ValueError("Unexpected rounding interval")
    if any(type(n) is not int or n<0 for n in expected):
        return {"compatible":False,"reason":"missing_reference"}
    remaining=0;allocation=[]
    for i in range(6):
        need=expected[i]-fixed[i]-remaining
        capacity=ambiguous[i] if i<5 else 0
        if not 0<=need<=capacity:
            return {"compatible":False,"fixed_counts":fixed,"boundary_capacity":ambiguous}
        allocation.append(need)
        remaining=capacity-need
    return {"compatible":True,"fixed_counts":fixed,"boundary_capacity":ambiguous,
            "assigned_to_lower":allocation[:5],"policy":"six_decimal_interval_feasibility_not_exact"}

def mine_coordinates(raw,*,input_data=False):
    result=Counter()
    lines=raw.splitlines()
    for line in lines[1:] if input_data else lines:
        a=line.split()
        if input_data:
            if a[0]!="M":continue
            row,lane=map(int,a[1:3])
        else:
            if a[0]=="H" or len(a)!=4 or int(a[3])!=4:continue
            row,lane=int(a[0]),int(a[2])
        if row<0 or not 0<=lane<4:raise ValueError("Invalid mine coordinate")
        result[(row,lane)]+=1
    return result

def mine_evidence(raw,inputs,expected):
    v2=mine_coordinates(raw)
    sets=[mine_coordinates(s,input_data=True) for s in inputs]
    # Demand an independently recorded marker for every unique coordinate,
    # and one unique coordinate per saved hit. Never deduplicate tap heads.
    compatible=(bool(sets) and len(v2)==expected and sum(v2.values())>len(v2)
                and all(set(m)==set(v2) for m in sets))
    return {"compatible":compatible,"recorded":sum(v2.values()),"unique":len(v2),
            "input_counts":[sum(m.values()) for m in sets],"input_unique":[len(m) for m in sets],
            "duplicate_coordinates":[{"row":r,"lane":c,"count":n} for (r,c),n in sorted(v2.items()) if n>1],
            "policy":"unique_coordinate_and_input_marker_agreement_not_exact"}

@lru_cache(maxsize=65536)
def wife3_j4(seconds):
    # Pinned RageUtil.h: A&S erf approximation and Float32 operation order.
    # Python libm is not a bit-identical proof of the compiled C++ libm.
    x=abs(f32(f32(seconds)*1000.))
    if x<=5.:return 2.
    if x<=65.:
        z=f32(f32(65.-x)/f32(22.7))
        t=f32(1./f32(1.+f32(f32(.3275911)*z)))
        a=f32(1.061405429)
        for c in (-1.453152027,1.421413741,-.284496736,.254829592):
            a=f32(f32(a*t)+f32(c))
        return f32(2.*f32(1.-f32(f32(a*t)*f32(math.exp(f32(-z*z))))))
    if x<=180.:return f32(f32(f32(x-65.)*-5.5)/115.)
    return -5.5

def normalized_wife(raw,expected_heads,holds,mines,saved,center_ms):
    # pmax is inferred from complete head counts, not proven against
    # NoteData::WifeTotalScoreCalc. Do not modify official accuracy.
    total=0.;centered=0.;count=0
    for token in heads(raw):
        value=float(token);p=wife3_j4(value)
        total=f32(total+p)
        adjusted=p if value==1. or judge(value)==5 else wife3_j4(value-center_ms/1000.)
        centered=f32(centered+adjusted)
        count+=1
    if count!=expected_heads or not count:raise ValueError("Wife3 head denominator differs")
    penalty=f32(f32(holds*-4.5)+f32(mines*-7.))
    base=f32(f32(total+penalty)/(2*count))
    shifted=f32(f32(centered+penalty)/(2*count))
    return {"reconstructed_j4":base,"saved_ssr_norm_percent":saved,
            "error_pp":100*(base-saved),"centered_j4":shifted,"centered_delta_pp":100*(shifted-base),
            "within_0_01_pp":abs(base-saved)<=.0001,"head_count":count,
            "denominator_policy":"inferred_from_saved_complete_head_totals",
            "exact_native_parity_proven":False}
