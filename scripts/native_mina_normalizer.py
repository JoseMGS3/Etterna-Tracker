"""Experimental, isolated Etterna 0.75.1 native row parser.

Reference 2d706147cc4bcf95a8ceb24dc4f4129be207f803:
NoteTypes.h, NoteDataUtil.cpp, TimingData.cpp, TimingSegments.h,
NotesLoaderSM/SSC/OSU.cpp. No Ethan timing, no rating/cache writes.
Fail closed on unsupported syntax instead of emitting approximate rows.
"""
from bisect import bisect_right
import math
from pathlib import Path
import re
import struct

POLICY="native-simfile-527-v1"
MAX_ROWS=250000
MAX_ROW=48*100000
MAX_BYTES=32*1024*1024

def f32(x):
    v=struct.unpack("<f",struct.pack("<f",x))[0]
    if not math.isfinite(v):raise ValueError("Nonfinite float32")
    return v

def add(a,b):return f32(a+b)
def sub(a,b):return f32(a-b)
def mul(a,b):return f32(a*b)
def div(a,b):return f32(a/b)
def beat(r):return div(f32(r),48.)
def row(b):
    n=mul(f32(b),48.)
    r=math.floor(n+.5) if n>=0 else math.ceil(n-.5)
    if abs(r)>MAX_ROW:raise ValueError("Note row out of range")
    return r

def clean(text):
    return re.sub(r"//[^\n]*","",text)

def tags(text):
    return [(k.upper(),v.strip()) for k,v in re.findall(r"#([A-Za-z0-9_]+)\s*:\s*(.*?);",text,re.S)]

def unique_tags(items):
    result={}
    for k,v in items:
        if k in result and k in TIMING_TAGS:raise NotImplementedError("Repeated timing tag: "+k)
        result[k]=v
    return result

TIMING_TAGS={"OFFSET","BPMS","STOPS","FREEZES","DELAYS","WARPS","FAKES","TIMESIGNATURES","TICKCOUNTS","COMBOS","SPEEDS","SCROLLS","LABELS"}

def pairs(raw,*,row_notation=False):
    out=[]
    for item in clean(raw or "").split(","):
        if not item.strip():continue
        b,v=map(str.strip,item.split("="))
        if row_notation and b[-1:].lower()=="r":b=beat(int(b[:-1]))
        out.append((f32(float(b)),f32(float(v))))
    return out

def points(values,kind):
    out={}
    for b,v in values:
        r=row(b)
        if r<0 or v<0 or (kind=="bpm" and not 0<v<=9999999):
            raise NotImplementedError("Negative or extreme timing: "+kind)
        if r in out:raise NotImplementedError("Duplicate timing row: "+kind)
        if v:out[r]=v
        else:raise NotImplementedError("Zero duration timing segment: "+kind)
    return out

def bpm_segments(values):
    p=points(values,"bpm")
    if not p:p={0:60.}
    start=min(p)
    if start!=0:p[0]=p.pop(start)
    # BPMSegment stores BPS; AddSegment removes redundant changes.
    out={}
    for r,v in sorted(p.items()):
        bps=div(v,60.)
        if not out or abs(sub(bps,next(reversed(out.values()))))>1e-6:out[r]=bps
    return out

class Timing:
    def __init__(self, bpms, offset=0., stops=(), delays=(), warps=(), fakes=()):
        self.bps=bpm_segments(bpms)
        self.offset=f32(offset)
        self.stops=points(stops,"stop")
        self.delays=points(delays,"delay")
        self.warps={r:row(v) for r,v in points(warps,"warp").items()}
        self.fakes={r:row(v) for r,v in points(fakes,"fake").items()}
        if any(v<=0 for v in (*self.warps.values(),*self.fakes.values())):
            raise NotImplementedError("Zero-length quantized range")
        self.warp_keys=sorted(self.warps);self.fake_keys=sorted(self.fakes)

    def judgable(self,r):
        def inside(keys,values):
            i=bisect_right(keys,r)-1
            if i<0:return False
            start=keys[i]
            return beat(r)<add(beat(start),beat(values[start]))
        return not inside(self.fake_keys,self.fakes) and (
            not inside(self.warp_keys,self.warps) or r in self.stops or r in self.delays)

    @staticmethod
    def native_bps(bps):
        # GetBPMAtRow() returns stored BPS * 60, then /60.
        return div(mul(bps,60.),60.)

    def elapsed(self,rows):
        if not rows:return []
        if self.stops or self.delays or self.warps:
            return self.event_elapsed(rows)
        # BuildAndGetEtaner fast path. Each arithmetic operation is float32.
        bps=self.native_bps(self.bps[0])
        if len(self.bps)==1:return [sub(div(beat(r),bps),self.offset) for r in rows]
        out=[];last_time=0.;last_row=0;i=0
        for r,b in list(self.bps.items())[1:]:
            duration=div(beat(r-last_row),bps)
            while i<len(rows) and rows[i]<=r:
                fraction=div(f32(rows[i]-last_row),f32(r-last_row))
                out.append(sub(add(last_time,mul(duration,fraction)),self.offset));i+=1
            last_time=add(last_time,duration);last_row=r;bps=self.native_bps(b)
        if i<len(rows):
            duration=div(beat(rows[-1]-last_row),bps)
            while i<len(rows):
                fraction=div(f32(rows[i]-last_row),f32(rows[-1]-last_row))
                out.append(sub(add(last_time,mul(duration,fraction)),self.offset));i+=1
        return out

    def event_elapsed(self,rows):
        # TimingData::FindEvent tie order: warp destination, BPM, delay,
        # marker, stop, warp. Marker doesn't advance the persistent event
        # state (each native GetElapsedTimeFromBeat call starts afresh).
        events=[]
        for kind,m in ((1,self.bps),(2,self.delays),(4,self.stops),(5,self.warps)):
            events.extend((r,kind,v) for r,v in m.items())
        events.sort()
        i=0;last_row=0;last_time=-self.offset;bps=self.native_bps(self.bps[0]);dest=None
        out=[]
        for target in rows:
            while True:
                e=events[i] if i<len(events) else (MAX_ROW+1,9,0)
                if dest is not None and dest<=e[0]:e=(dest,0,0)
                if (e[0],e[1])>(target,3):break
                r,kind,v=e
                last_time=add(last_time,0. if dest is not None else div(beat(r-last_row),bps))
                last_row=r
                if kind==0:dest=None
                else:
                    i+=1
                    if kind==1:bps=v
                    elif kind in (2,4):last_time=add(last_time,v)
                    elif kind==5:
                        end=row(add(beat(r),beat(v)))
                        if end<=r:raise NotImplementedError("Collapsed warp")
                        dest=max(dest or 0,end)
            out.append(add(last_time,0. if dest is not None else div(beat(target-last_row),bps)))
        return out

def note_masks(data):
    out={};held=[None]*4;seen=set()
    # Etterna skips literal empty comma fields; whitespace-only measures
    # still count. Remove comment text including its newline as native does.
    data=re.sub(r"//[^\n]*(?:\n|$)","",data)
    measures=[m for m in data.split(",") if m!=""]
    for m,measure in enumerate(measures):
        lines=[s.strip() for s in measure.splitlines() if s.strip()]
        for i,line in enumerate(lines):
            # Known keysound suffixes only; no guessing on unknown syntax.
            line=re.sub(r"\[[+-]?\d+\]","",line)
            if len(line)!=4 or any(c not in "01234MKLF" for c in line):
                raise NotImplementedError("Unsupported note syntax")
            r=row(mul(add(f32(m),div(f32(i),f32(len(lines)))),4.))
            if r in seen:raise NotImplementedError("Multiple simfile rows quantize to one native row")
            seen.add(r)
            mask=0;nonempty=False
            for lane,c in enumerate(line):
                if c=="3":
                    if held[lane] is None:raise NotImplementedError("Orphan hold tail")
                    held[lane]=None;continue
                if c!="0":
                    if held[lane] is not None:raise NotImplementedError("Overlapping hold data")
                    nonempty=True
                if c in "124":mask|=1<<lane
                if c in "24":held[lane]=r
            if nonempty:out[r]=mask
    if any(v is not None for v in held):raise NotImplementedError("Unclosed hold")
    return out

def sm_ssc(text,fmt,ordinal):
    if type(ordinal) is not int or ordinal<0:raise ValueError("Missing simfile chart ordinal")
    # Ignore full-line comments before scanning tags; preserve note newlines.
    items=tags(re.sub(r"(?m)^\s*//[^\n]*","",text))
    if fmt=="sm":
        blocks=[v for k,v in items if k=="NOTES"]
        parts=blocks[ordinal].split(":",5)
        if len(parts)!=6 or parts[0].strip().lower()!="dance-single":raise ValueError("Not selected 4K SM chart")
        data=parts[5];global_tags=unique_tags((k,v) for k,v in items if k!="NOTES")
        timing=global_tags;offset=f32(float(timing.get("OFFSET","0")))
    else:
        header=[];blocks=[]
        for k,v in items:
            if k=="NOTEDATA":blocks.append([])
            elif blocks:blocks[-1].append((k,v))
            else:header.append((k,v))
        global_tags=unique_tags(header);local=unique_tags(blocks[ordinal])
        if local.get("STEPSTYPE","").lower()!="dance-single":raise ValueError("Not selected 4K SSC chart")
        if "STEPFILENAME" in local:raise NotImplementedError("External SSC note data")
        data=local.get("NOTES",local.get("NOTES2"))
        if data is None:raise ValueError("No SSC notes")
        version=f32(float(global_tags.get("VERSION","0.83")))
        own=version>=f32(.7) and bool(TIMING_TAGS & local.keys())
        timing=local if own else global_tags
        offset=f32(float(timing.get("OFFSET",global_tags.get("OFFSET","0"))))
        if own and not timing.get("BPMS"):raise NotImplementedError("Chart-local timing without explicit BPM")
    get=lambda key:pairs(timing.get(key),row_notation=fmt=="sm")
    bpms=get("BPMS");stops=get("STOPS") or get("FREEZES")
    if fmt=="sm":
        if any(v<=0 or v>9999999 for _,v in bpms) or any(v<0 for _,v in stops):
            raise NotImplementedError("Legacy SM negative timing requires native warp conversion")
        initial=[v for b,v in sorted(bpms) if b<=0]
        if not initial and bpms:raise NotImplementedError("SM BPM starts after beat zero")
        if initial:bpms=[(0.,initial[-1])]+[(b,v) for b,v in bpms if b>0]
        for b,v in sorted(stops):
            if b<0:offset=sub(offset,v)
        stops=[(b,v) for b,v in stops if b>=0]
        if timing.get("WARPS") or timing.get("FAKES") or timing.get("DELAYS"):
            raise NotImplementedError("Nonstandard SM timing tags require loader audit")
        warps=[];fakes=[];delays=[]
    else:
        warps=get("WARPS");fakes=get("FAKES");delays=get("DELAYS")
        if version<f32(.7):warps=[(b,sub(v,b) if v>b else v) for b,v in warps]
    return note_masks(data),Timing(bpms,offset,stops,delays,warps,fakes)

def osu(text,path):
    # The native loader shares song timing across .osu files. Do not guess
    # which sibling supplied timing/offset. Single-file folders only in v1.
    if sum(p.suffix.lower()==".osu" for p in path.parent.iterdir() if p.is_file())!=1:
        raise NotImplementedError("Shared osu song timing not yet resolved")
    sections={};section=""
    for line in text.splitlines():
        line=line.strip()
        if not line or line.startswith("//"):continue
        if line.startswith("[") and line.endswith("]"):section=line[1:-1]
        else:sections.setdefault(section,[]).append(line)
    def fields(k):return dict(tuple(map(str.strip,l.split(":",1))) for l in sections.get(k,[]) if ":" in l)
    if fields("General").get("Mode")!="3" or fields("Difficulty").get("CircleSize")!="4":raise ValueError("Not 4K osu mania")
    tp=[];last=None
    timing_lines=set(sections.get("TimingPoints",[]))
    if len({int(l.split(",")[0]) for l in timing_lines})!=len(timing_lines):
        raise NotImplementedError("osu timing points share timestamp")
    for line in sorted(timing_lines,key=lambda l:int(l.split(",")[0])):
        v=line.split(",");offset=max(0,int(v[0]));period=f32(float(v[1]))
        if period>0:last=div(60000.,period);bpm=last
        elif last is not None and period<0:bpm=mul(last,abs(div(period,100.)))
        else:raise NotImplementedError("Unsupported osu timing")
        tp.append((offset,bpm))
    # The native loader converts milliseconds into rows using song timing,
    # not original millisecond timestamps. Restrict v1 to a constant BPM.
    if tp and (any(b<=0 for _,b in tp) or any(abs(sub(div(b,60.),div(tp[0][1],60.)))>1e-6 for _,b in tp)):
        raise NotImplementedError("osu variable or inherited timing changes")
    bpm=tp[0][1] if tp else 120.
    bps=div(bpm,60.)
    objects=[]
    for line in set(sections.get("HitObjects",[])):
        v=line.split(",");x=int(v[0]);ms=int(v[2]);kind=int(v[3])
        if not 0<=x<512:raise ValueError("Invalid osu lane")
        if kind==128:raise NotImplementedError("osu holds need LiftsOnOsuHolds and overlap verification")
        if kind&1:objects.append((ms,x//128))
        else:raise NotImplementedError("Unsupported osu object")
    if not objects:raise ValueError("No osu taps")
    first=min(t for t,_ in objects);out={}
    for t,lane in objects:
        r=row(mul(div(f32(t-first),1000.),bps))
        out[r]=out.get(r,0)|(1<<lane)
    return out,Timing([(0.,bpm)],div(f32(-first),1000.))

def normalize(path,ordinal):
    path=Path(path);fmt=path.suffix.lower().lstrip(".")
    if path.stat().st_size>MAX_BYTES:raise ValueError("Simfile too large")
    raw=path.read_bytes();text=raw.decode("utf-8-sig")
    if fmt in ("sm","ssc"):masks,timing=sm_ssc(text,fmt,ordinal)
    elif fmt=="osu" and ordinal is None:masks,timing=osu(text,path)
    else:raise NotImplementedError("Unsupported native format or variant")
    rows=[r for r in sorted(masks) if timing.judgable(r)]
    if not rows or len(rows)>MAX_ROWS:raise ValueError("Native row count out of bounds")
    absolute=[[r,masks[r],t] for r,t in zip(rows,timing.elapsed(rows))]
    origin=absolute[0][2]
    serialized=[[m,sub(t,origin)] for _,m,t in absolute if m]
    if not serialized or any(t<0 or t>3600 for _,t in serialized) or any(b[1]<a[1] for a,b in zip(serialized,serialized[1:])):
        raise ValueError("Invalid serialized native times")
    if raw!=path.read_bytes():raise ValueError("Source changed during normalization")
    return {"policy":POLICY,"format":fmt,"raw_rows":absolute,"rows":serialized}
