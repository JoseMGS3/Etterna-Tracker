"""Conservative SM/SSC native ChartKey *candidate* reconstruction.

Based on Etterna 2d706147cc4bcf95a8ceb24dc4f4129be207f803:
Steps.cpp FillStringWithBPMs and NoteDataUtil.cpp SM note loader.
Heads of holds/rolls have the same type, tails are not separate notes.
This function is research evidence only until real native-cache parity
is established. It never confirms historical chart identity.
"""
from bisect import bisect_right
import hashlib
import math
from .replay_osu_clock import f32
from .vendor import chart_loader as loader

POLICY="sm_ssc_native_key_candidate_v1"
TYPES={"0":"0","1":"1","2":"2","3":"0","4":"2","M":"4","L":"5"}

def candidate_key(data,chart):
    if chart.get("stepstype","").strip().casefold()!="dance-single":
        raise ValueError("not dance-single")
    timing=data if data["format"]=="sm" else chart
    if data.get("xdc1_sm_timing") or chart.get("xdc1_warp_timing"):
        raise ValueError("converted timing unsupported")
    if any(timing.get(k) for k in ("stops","delays","warps","fakes")):
        raise ValueError("nonordinary timing unsupported")
    bpms=timing.get("bpms") or []
    if not bpms or bpms[0][0]!=0:raise ValueError("missing beat-zero BPM")
    changes=[]
    for beat,bpm in bpms:
        if not math.isfinite(beat) or not math.isfinite(bpm) or beat<0 or bpm<=0:
            raise ValueError("nonpositive/nonfinite timing")
        row=round(beat*48)
        if abs(beat*48-row)>1e-6 or (changes and row<=changes[-1][0]):
            raise ValueError("noncanonical BPM rows")
        # BPM is stored as float BPS, GetBPM returns BPS*60 as float.
        quant=int(f32(f32(f32(f32(bpm)/60)*60)+f32(0.374643)))
        changes.append((row,quant))
    rows=loader._parse_sm_rows(chart["note_data"])
    if not rows or any(not m.strip() for m in chart["note_data"].split(",")):
        raise ValueError("empty measure representation unsupported")
    previous=-1;open_holds=set();pieces=[]
    change_rows=[r for r,v in changes]
    for beat,symbols in rows:
        row=round(beat*48)
        if abs(beat*48-row)>1e-6 or row<=previous:
            raise ValueError("noncanonical note row")
        previous=row
        if len(symbols)!=4 or any(c not in TYPES for c in symbols):
            raise ValueError("unsupported note symbol")
        for lane,c in enumerate(symbols):
            if c=="3":
                if lane not in open_holds:raise ValueError("orphan tail")
                open_holds.remove(lane)
            elif c!="0":
                if lane in open_holds:raise ValueError("overlap in hold lane")
                if c in "24":open_holds.add(lane)
        code="".join(TYPES[c] for c in symbols)
        if code!="0000":
            pieces.append(code+str(changes[bisect_right(change_rows,row)-1][1]))
    if open_holds or not pieces:raise ValueError("unfinished hold or empty chart")
    return "X"+hashlib.sha1("".join(pieces).encode("ascii")).hexdigest()

def candidates(data):
    keys={};errors={}
    for c in data.get("charts",[]):
        if c.get("stepstype","").strip().casefold()!="dance-single":continue
        try:keys.setdefault(candidate_key(data,c),[]).append(c["index"])
        except (ValueError,KeyError,TypeError,ArithmeticError) as exc:errors[str(c.get("index"))]=str(exc)
    return keys,errors
