"""Display-only native score judgments and recorded V2 offset plot.

Source: pinned Etterna HighScore.cpp, Replay.cpp, RageUtil.h and Rebirth
offsetplot.lua. No scoring/eligibility changes. Coordinates are native rows
(48 per beat), not estimated song seconds.
"""
import math
import sqlite3
from statistics import median,pstdev
from pathlib import Path
from .profile import read_profile
from .replay_audit import read_text

NAMES=("W1","W2","W3","W4","W5","Miss")
MAX_EVENTS=100000

def native_summary(score):
    def count(d,k):
        v=d.get(k)
        return v if type(v) is int and v>=0 else None
    # HNS_Missed is serialized as MissedHold by Etterna.
    holds=score.hold_scores
    missed=count(holds,"MissedHold") if "MissedHold" in holds else count(holds,"Missed")
    if "MissedHold" in holds and "Missed" in holds and count(holds,"Missed")!=missed:missed=None
    return {"counts":[count(score.tap_scores,k) for k in NAMES],
            "normalized":[count(score.normalized_tap_scores,k) for k in NAMES],
            "held":count(score.hold_scores,"Held"),"let_go":count(score.hold_scores,"LetGo"),
            "hold_missed":missed,"mines":count(score.tap_scores,"HitMine"),
            "wife":score.wife_score,"wife_version":score.wife_version,"judge_scale":score.judge_scale,
            "ssr_norm_percent":getattr(score,"ssr_norm_percent",None)}

def wife3(ms):
    # Native J4 curve; double precision evaluation of the documented curve.
    x=abs(ms)
    if x<=5:return 2.
    if x<=65:return 2*math.erf((65-x)/22.7)
    if x<=180:return (x-65)*-5.5/115
    return -5.5

def classify(ms):
    return next((i for i,v in enumerate((22.5,45,90,135,180)) if abs(ms)<=v),5)

def parse_v2(text):
    events=[];heads=set();counts=[0]*6;drops=mines=0
    for line in text.splitlines():
        a=line.split()
        if not a:raise ValueError("Empty V2 record")
        if a[0]=="H":
            if len(a) not in (3,4):raise ValueError("Invalid hold record")
            row,lane=int(a[1]),int(a[2])
            if len(a)==4:int(a[3])
            event=[row,None,lane,6,-4.5];drops+=1
        else:
            if len(a) not in (3,4):raise ValueError("Typed ReplaysV2 required")
            row,offset,lane=int(a[0]),float(a[1]),int(a[2])
            typ=int(a[3]) if len(a)==4 else 1
            if not math.isfinite(offset):raise ValueError("Invalid replay offset")
            if typ==4:
                event=[row,None,lane,7,-7.];mines+=1
            elif typ in (1,2,5):
                if (row,lane) in heads:raise ValueError("Duplicate replay head")
                heads.add((row,lane))
                ms=offset*1000
                j=5 if offset==1 else classify(ms)
                counts[j]+=1
                event=[row,None if offset==1 else ms,lane,j,wife3(ms)]
            else:raise ValueError("Unsupported replay note type")
        if row<0 or not 0<=lane<4:raise ValueError("Invalid 4K replay coordinate")
        events.append(event)
        if len(events)>MAX_EVENTS:raise ValueError("Replay exceeds display event limit")
    if not heads:raise ValueError("No recorded tap/hold-head/lift judgments")
    events.sort(key=lambda e:(e[0],e[2],e[3]))
    return events,counts,drops,mines

# Display-only adaptation of the method described by U1wknUzeU6 / OpakyL:
# https://community.etternaonline.com/t/manip-factor-metric-for-etterna/872
# Reference inspected: MaidOfFire/ManipFactorEtterna@1752cf172645d55aba0e5d4a3021b2fe4252e36c
# Work in played-rate milliseconds, not beat rows. No code from the addon
# is copied; missing/unsupported data is unavailable instead of false zero.
MF_POLICY="native_mf_v1"
MF_EPS=.1

def percentile(values,fraction):
    pos=(len(values)-1)*fraction
    lower=int(pos)
    return values[lower]+(values[min(lower+1,len(values)-1)]-values[lower])*(pos-lower)

def mean_interval(samples):
    times=sorted({s[0] for s in samples})
    intervals=sorted(b-a for a,b in zip(times,times[1:]) if b>a)
    if not intervals:return None
    low,high=percentile(intervals,.05),percentile(intervals,.95)
    kept=[v for v in intervals if low-MF_EPS<v<high+MF_EPS]
    return sum(kept)/len(kept) if kept else None

def manip_samples(events,anchors,lifts,rate):
    """Return (later note row, later note lane, normalized absolute deviation).
    
    Match the previous note of the other finger, excluding simultaneous
    notes (0.1 ms tolerance). Normalize using the full replay's trimmed
    mean intervals. Section summaries attribute each pair to its later
    note; the baseline never changes when the display range changes.
    """
    if type(rate) not in (int,float) or not math.isfinite(rate) or rate<=0:
        raise ValueError("Invalid replay rate")
    lanes=[[] for _ in range(4)]
    for row,offset,lane,kind,_ in events:
        if offset is None or kind>=5:continue
        key=(lane,row)
        if key in lifts:continue  # lifts are release judgments, not presses
        if key not in anchors:raise ValueError("Recorded hit does not match source note row")
        time=anchors[key]*1000/rate
        if not math.isfinite(time):raise ValueError("Invalid chart timing")
        lanes[lane].append((time,row,offset))
    # Stable sorting also makes source notes at the same time deterministic.
    for samples in lanes:samples.sort(key=lambda s:(s[0],s[1]))
    intervals=[mean_interval(samples) for samples in lanes]
    result=[]
    for a,b in ((0,1),(1,0),(2,3),(3,2)):
        ia,ib=intervals[a],intervals[b]
        if ia is None or ib is None:continue
        normalizer=(ia+ib)/4
        if not math.isfinite(normalizer) or normalizer<=0:continue
        cursor=0;other=lanes[b]
        for time,row,offset in lanes[a]:
            while cursor<len(other) and other[cursor][0]<time-MF_EPS:
                cursor+=1
            if not cursor:continue
            deviation=abs(other[cursor-1][2]-offset)/normalizer
            if math.isfinite(deviation) and deviation<=1.5:
                result.append([row,a,deviation])
    result.sort(key=lambda s:(s[0],s[1]))
    return result

def manip_detail(root,play,events):
    from .charts import build_index,normalize
    from .chart_variant import variant_key
    from .replay_geometry import full_geometry
    from .replay_rice_pilot import geometry_modifiers
    from .incremental_store import file_hash
    if geometry_modifiers(play.get("modifiers")):
        raise ValueError("Geometry-changing modifiers unsupported for MF")
    if play.get("status")=="simulated_ambiguous_variant":
        raise ValueError("Ambiguous played source")
    root=Path(root).resolve()
    entries=build_index(root).get(play["chart_key"],[])
    expected=play.get("variant_key")
    if not expected and len(entries)!=1:
        raise ValueError("No unique current chart source")
    matches=[]
    for entry in entries:
        if entry.index_error or not Path(entry.path).resolve(strict=False).is_relative_to(root/"Songs"):
            continue
        try:
            chart=normalize(entry)
            if expected and variant_key(chart["file_sha256"],chart["chart_index"])!=expected:continue
            matches.append(chart)
        except (OSError,ValueError,KeyError,TypeError,ArithmeticError):continue
    if not matches:raise ValueError("Chart timing source unavailable")
    chart=matches[0]
    geometry=full_geometry(chart)
    samples=manip_samples(events,geometry.anchors,geometry.lifts,play["rate"])
    if file_hash(Path(chart["path"]))!=chart["file_sha256"]:raise ValueError("Chart changed during MF")
    return {"policy":MF_POLICY,"samples":samples,
            "source":"published_variant" if expected else "current_unique_chart",
            "reason":None if samples else "Insufficient comparable notes in either hand"}

def verified_offset_summary(events):
    # Only called for totals-matched, hash-stable replay evidence.
    def describe(values):
        return {"hits":len(values),"median_ms":median(values),"sd_ms":pstdev(values)} if values else None
    lanes=[[e[1] for e in events if e[1] is not None and e[3]<5 and e[2]==i] for i in range(4)]
    values=[x for lane in lanes for x in lane]
    if len(values)<30:return None
    return {"policy":"matching_recorded_totals_v1","overall":describe(values),
            "by_lane":[describe(x) for x in lanes],
            "excluded_miss_or_sentinel":sum(e[3]==5 for e in events)}

def detail(root,profile,play,*,profile_sha256=None):
    # New publications carry native summary; old publications can read the
    # original XML entry on demand with score identity and saved metadata checks.
    native=play.get("native_judgments")
    if native is None or (native.get("hold_missed") is None and profile):
        if not profile:return {"native":None,"events":[],"reason":"Native profile path unavailable","complete":False}
        try:
            from .incremental_store import file_hash
            if profile_sha256 is not None and file_hash(Path(profile))!=profile_sha256:raise ValueError("Saved profile changed; Reload required for missing judgment fields")
            scores,_=read_profile(Path(profile))
            if profile_sha256 is not None and file_hash(Path(profile))!=profile_sha256:raise ValueError("Profile changed during judgment read")
            score=next((s for s in scores if s.score_key==play["score_key"]),None)
            if not score or (score.chart_key,score.rate,score.date_time,score.wife_score)!=(play["chart_key"],play["rate"],play["date_time"],play.get("wife_original")):
                raise ValueError("Saved score differs from published score")
            native=native_summary(score)
        except (OSError,ValueError,KeyError) as e:
            return {"native":None,"events":[],"reason":str(e),"complete":False}
    out={"native":native,"events":[],"complete":False,"reason":None,"evidence":{"judgments":"unavailable","offsets":"unavailable","wife3":"unavailable"}}
    try:
        key=play["score_key"]
        if not key or key in (".","..") or "/" in key or "\\" in key or Path(key).name!=key:raise ValueError("Invalid ScoreKey")
        if not root:raise ValueError("Native installation unavailable")
        save=Path(root).resolve()/"Save"
        directory=(save/"ReplaysV2").resolve()
        path=(directory/key).resolve()
        if not path.is_relative_to(save.resolve()) or path.parent!=directory:raise ValueError("Replay outside Save")
        from .incremental_store import file_hash
        replay_sha=file_hash(path)
        raw=read_text(path)
        events,_,drops,mines=parse_v2(raw)
        if file_hash(path)!=replay_sha:raise ValueError("Replay changed during reading")
        from .replay_evidence import judgment_evidence,wife_sensitivity
        evidence=judgment_evidence(Path(root).resolve(),play,raw,native,drops,mines)
        state=evidence["judgments"];complete=state=="exact_totals"
        out.update(events=events,complete=complete,reason=None if complete else
                   "Replay totals reconciled; serialized events remain unchanged." if state=="compatible_totals" else
                   "Replay totals differ from saved native judgments; section values describe recorded events only.")
        out["evidence"]["judgments"]=state
        out["evidence"]["reconciliation"]=list(evidence["reconciliation"])
        if state in ("exact_totals","compatible_totals"):
            summary=verified_offset_summary(events)
            if summary is not None:
                summary["policy"]="matching_recorded_totals_v1" if complete else "compatible_recorded_totals_v1"
                out["offset_summary"]=summary
                out["evidence"]["offsets"]="descriptive_exact_totals" if complete else "descriptive_compatible_totals"
                # Published wife is already j4_accuracy(raw profile score).
                # For old publications it is the only normalized reference;
                # raw WifeScore is never used directly here.
                saved=native.get("ssr_norm_percent")
                if saved is None:saved=play.get("wife")
                if (native.get("wife_version")==3 and not str(play.get("grade") or "").casefold().endswith("failed")
                    and type(saved) in (int,float) and math.isfinite(saved) and 0<saved<=1):
                    expected=native["normalized"] if evidence["comparison"]["reference"]=="TNSNormalized" else native["counts"]
                    try:
                        result=wife_sensitivity(raw,sum(expected),native["let_go"]+native["hold_missed"],native["mines"],saved,summary["overall"]["median_ms"])
                        out["wife3_j4"]=result
                        out["evidence"]["wife3"]=result["status"]
                        if result["status"]=="discrepant":
                            from .replay_execution import inspect_execution
                            execution=inspect_execution(root,play,events,result)
                            out["execution"]=execution
                            if execution["state"]=="incomplete_execution_compatible":
                                out["evidence"]["wife3"]="current_denominator_compatible"
                    except (ValueError,TypeError,ArithmeticError) as exc:
                        out["evidence"]["wife3_reason"]=str(exc)[:200]
        try:
            out["manip"]=manip_detail(root,play,events)
            if file_hash(path)!=replay_sha:raise ValueError("Replay changed during MF analysis")
        except (OSError,ValueError,KeyError,TypeError,ArithmeticError,RuntimeError,sqlite3.Error) as exc:
            out["manip"]={"policy":MF_POLICY,"samples":[],"reason":str(exc)[:300]}
        if file_hash(path)!=replay_sha:
            out.update(events=[],complete=False,reason="Replay changed during detail")
            out.pop("offset_summary",None);out.pop("manip",None);out.pop("wife3_j4",None);out.pop("execution",None)
            out["evidence"]={"judgments":"unavailable","offsets":"unavailable","wife3":"unavailable"}
    except (OSError,ValueError,KeyError,OverflowError) as e:
        out.update(events=[],complete=False,reason="Replay unavailable: "+str(e))
        out.pop("offset_summary",None);out.pop("manip",None);out.pop("wife3_j4",None);out.pop("execution",None)
        out["evidence"]={"judgments":"unavailable","offsets":"unavailable","wife3":"unavailable"}
    return out
