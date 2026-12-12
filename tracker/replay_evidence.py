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
    if len(expected)!=6 or any(type(n) is not int or n<0 for n in expected):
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

from pathlib import Path
from types import SimpleNamespace
import zlib
from .replay_audit import read_text,parse_input
from .incremental_store import file_hash
NAMES=("W1","W2","W3","W4","W5","Miss")

def replay_counts_j4(text):
    # Match NormalizeJudgments Float32 multiplication. V2 serialization
    # rounds to six decimals; flag near-window ambiguity without tolerating it.
    counts=[0]*6
    boundary=0
    windows=(22.5,45.,90.,135.,180.)
    for line in text.splitlines():
        a=line.split()
        if a[0]=="H" or (len(a)==4 and int(a[3]) not in (1,2,5)):continue
        x=abs(f32(f32(float(a[1]))*1000.))
        j=next((i for i,w in enumerate(windows) if x<=w),5)
        counts[j]+=1
        if any(abs(x-w)<=.0006 for w in windows):boundary+=1
    return counts,boundary

def compare_totals(native,judgments,drops,mines,*,published=None,boundary=0):
    expected=native["normalized"]
    reference="TNSNormalized"
    if native["judge_scale"]==1 and any(x is None for x in expected):
        expected=native["counts"];reference="TapNoteScores_J4"
    holds=(native["let_go"],native["hold_missed"])
    missing=[reference+"."+k for k,v in zip(NAMES,expected) if v is None]
    missing += [k for k,v in zip(("LetGo","MissedHold","HitMine"),(*holds,native["mines"])) if v is None]
    delta=[None if v is None else n-v for n,v in zip(judgments,expected)]
    hold_delta=None if any(x is None for x in holds) else drops-sum(holds)
    mine_delta=None if native["mines"] is None else mines-native["mines"]
    reasons=[]
    if missing:reasons.append("missing_native_fields")
    if any(x not in (None,0) for x in delta):reasons.append("tap_counts_differ")
    if hold_delta not in (None,0):reasons.append("hold_counts_differ")
    if mine_delta not in (None,0):reasons.append("mine_counts_differ")
    return {"complete":not reasons,"reasons":reasons,"missing_fields":missing,
            "reference":reference,"judge_scale":native["judge_scale"],
            "saved_raw":native["counts"],"saved_normalized":native["normalized"],
            "reconstructed_j4":judgments,"tap_delta":delta,
            "saved_let_go":holds[0],"saved_missed_hold":holds[1],"recorded_hold_drops":drops,"hold_delta":hold_delta,
            "saved_mines":native["mines"],"recorded_mines":mines,"mine_delta":mine_delta,
            "near_j4_boundary":boundary,"published_hold_missed":published.get("hold_missed") if published else None}

def safe_path(root,folder,key):
    if not key or key in (".","..") or Path(key).name!=key or "/" in key or "\\" in key:raise ValueError("Invalid ScoreKey")
    base=(root/"Save"/folder).resolve()
    p=(base/key).resolve()
    if not base.is_relative_to(root/"Save") or p.parent!=base:raise ValueError("Replay outside Save")
    return p

def input_offsets(root,s,*,raw_inputs=None):
    identity=SimpleNamespace(score_key=s["score_key"],chart_key=s["chart_key"],rate=s["rate"])
    values=[];errors=[]
    for suffix,compressed in (("z",True),("",False)):
        p=safe_path(root,"InputData",s["score_key"]+suffix)
        if not p.is_file():continue
        try:
            before=file_hash(p);raw=read_text(p,compressed=compressed);parse_input(raw,identity)
            h=raw.splitlines()[0].split()
            if file_hash(p)!=before:raise ValueError("InputData changed")
            values.append({"song_offset_raw":float(h[3]),"global_offset_raw":float(h[4]),"sha256":before})
            if raw_inputs is not None:raw_inputs.append(raw)
        except (OSError,EOFError,ValueError,OverflowError,zlib.error) as exc:errors.append(str(exc))
    if raw_inputs is not None and errors:raw_inputs.clear()
    if not values:return {"status":"unavailable","errors":errors}
    if any((v["song_offset_raw"],v["global_offset_raw"])!=(values[0]["song_offset_raw"],values[0]["global_offset_raw"]) for v in values):
        return {"status":"conflicting_headers"}
    return {"status":"verified_header",**values[0],"global_offset_unit":"seconds","global_offset_scope":"preference_at_inputdata_write","song_offset_scope":"replay_song_timing_offset","visual_delay":None}


def judgment_evidence(root,identity,raw,native,drops,mines,*,reconcile=True):
    counts,boundary=replay_counts_j4(raw)
    comparison=compare_totals(native,counts,drops,mines,boundary=boundary)
    expected=native["normalized"] if comparison["reference"]=="TNSNormalized" else native["counts"]
    status="exact_totals" if comparison["complete"] else "unavailable"
    proofs={}
    if status!="exact_totals" and reconcile:
        reasons=set(comparison["reasons"])
        if reasons=={"tap_counts_differ"}:
            proofs["rounding"]=rounding_evidence(raw,expected)
        elif reasons=={"mine_counts_differ"} and identity.get("chart_key") and identity.get("rate"):
            inputs=[];header=input_offsets(root,identity,raw_inputs=inputs)
            if header["status"]=="verified_header":
                proofs["mines"]=mine_evidence(raw,inputs,native["mines"])
        if proofs and all(p["compatible"] for p in proofs.values()):status="compatible_totals"
    return {"judgments":status,"comparison":comparison,"reconciliation":proofs}

def wife_sensitivity(raw,expected_heads,holds,mines,saved,center_ms):
    """Bounded grid sensitivity, not a calibration or new score.
    Use Float32 reconstruction at zero, plus double-precision curve
    differences for the same recorded non-miss offsets. Hold misses/mines
    remain fixed; no inference about changed hit/miss assignment.
    """
    result=normalized_wife(raw,expected_heads,holds,mines,saved,center_ms)
    result["status"]="within_0_01_pp" if result["within_0_01_pp"] else "discrepant"
    if not result["within_0_01_pp"]:return result
    hits=Counter(float(t)*1000 for t in heads(raw) if float(t)!=1. and judge(float(t))<5)
    if len(hits)>30000:
        result["sensitivity_unavailable"]="Too many distinct offsets for interactive grid"
        return result
    def curve(ms):
        x=abs(ms)
        if x<=5:return 2.
        if x<=65:return 2*math.erf((65-x)/22.7)
        if x<=180:return (x-65)*-5.5/115
        return -5.5
    original=math.fsum(curve(x)*n for x,n in hits.items())
    def point(shift):
        delta=(math.fsum(curve(x+shift)*n for x,n in hits.items())-original)/(2*expected_heads)
        return {"shift_ms":shift,"accuracy":result["reconstructed_j4"]+delta,"delta_pp":100*delta}
    points=[point(i/2) for i in range(-40,41)]
    rank=lambda p:(p["accuracy"],-abs(p["shift_ms"]),-p["shift_ms"])
    best=max(points,key=rank)
    center=point(-center_ms)
    # Preserve old grid for slider. Refine locally at 0.05 ms.
    refined=[point(round(best["shift_ms"]+i/20,8)) for i in range(-10,11)
             if -20<=best["shift_ms"]+i/20<=20]
    if abs(center_ms)<=20:refined.append(center)
    optimal=max([best,*refined],key=rank)
    result.update(sensitivity={"policy":"fixed_recorded_hits_approximate_curve_grid_v1",
                  "points":points,"best_grid":best,"best_refined":optimal,"median_center":center,
                  "at_search_boundary":abs(optimal["shift_ms"])==20.})
    return result
