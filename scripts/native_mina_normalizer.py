"""Experimental, isolated Etterna 0.75.1 native row parser.

Reference 2d706147cc4bcf95a8ceb24dc4f4129be207f803:
NoteTypes.h, NoteDataUtil.cpp, TimingData.cpp, TimingSegments.h,
NotesLoaderSM/SSC/OSU.cpp. No Ethan timing, no rating/cache writes.
Fail closed on unsupported syntax instead of emitting approximate rows.
"""
from bisect import bisect_right
from itertools import groupby, permutations
import math
from pathlib import Path
import re
import struct

POLICY="native-simfile-527-v10-rc1"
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

def cache_roundtrip(timing,*,decimals):
    """Emulate the relevant SongCacheIndex timing fields, without SQLite.

    The cache stores float32 GetBPM() (BPS * 60), row beats, pauses and
    range lengths as decimal strings; offset is bound as a numeric SQLite value.
    SongCacheIndex uses ToVectorString(..., 3) for song timing and
    InsertStepsTimingData uses %.6f for chart-local timing.
    Reparse those strings before constructing the new timing segments.
    This is a separate candidate for cached-load parity, not a fitted
    correction or a claim about every native load path.
    """
    if decimals not in (3,6):raise ValueError("Unsupported cache precision")
    def segment_pairs(values, convert):
        return pairs(",".join(f"{beat(r):.{decimals}f}={convert(v):.{decimals}f}"
                              for r,v in sorted(values.items())))
    bpms=segment_pairs(timing.bps,lambda v:mul(v,60.))
    stops=segment_pairs(timing.stops,lambda v:v)
    delays=segment_pairs(timing.delays,lambda v:v)
    warps=segment_pairs(timing.warps,beat)
    fakes=segment_pairs(timing.fakes,beat)
    # A rounded-to-zero segment is ignored by native cache loaders.
    # Refuse these unusual inputs until their removal is independently audited.
    if any(v<=0 for group in (bpms,stops,delays,warps,fakes) for _,v in group):
        raise NotImplementedError("Cache roundtrip collapsed timing segment")
    return Timing(bpms,timing.offset,stops,delays,warps,fakes)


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

def legacy_sm_timing(bpms,stops,offset):
    """Finite legacy warps: SMLoader::ProcessBPMsAndStops at v0.75.1.
    Preserve event order and float32 operation boundaries. Fail closed for
    initial/terminal infinite BPM and ambiguous quantized segment collisions.
    """
    bpms=sorted((b,v) for b,v in bpms if v)
    stops=sorted((b,v) for b,v in stops if v)
    for b,v in stops:
        if b<0:offset=sub(offset,v)
    initial=[v for b,v in bpms if b<=0]
    if not bpms:initial=[60.]
    if not initial or not 0<initial[-1]<=9999999:
        raise NotImplementedError("Legacy warp requires finite positive initial BPM")
    bpm=initial[-1];prev=0.;start=None;pre=bpm;debt=0.
    out_bpm=[(0.,bpm)];out_stop=[];warps=[]
    def end_warp(end):
        length=sub(end,start)
        if length<=0 or row(length)<=0:
            raise NotImplementedError("Collapsed legacy warp")
        warps.append((start,length))
    events=sorted([(b,0,v) for b,v in bpms if b>0]+
                  [(b,1,v) for b,v in stops if b>=0],key=lambda x:(x[0],x[1]))
    if len({(b,k) for b,k,v in events})!=len(events):
        raise NotImplementedError("Duplicate legacy timing event")
    for b,kind,v in events:
        if bpm<=9999999:
            debt=add(debt,div(mul(sub(b,prev),60.),bpm))
            if start is not None and bpm>0 and debt>0:
                end_warp(sub(b,div(mul(debt,bpm),60.)))
                if bpm!=pre:out_bpm.append((start,bpm))
                start=None
        prev=b
        if kind==0:
            if start is None and (v<0 or v>9999999):
                start=b;pre=bpm;debt=0.
            elif start is None:out_bpm.append((b,v))
            bpm=v
        elif start is None:
            if v<0:start=b;pre=bpm;debt=v
            else:out_stop.append((b,v))
        else:
            debt=add(debt,v)
            if v>0 and debt>0:
                end_warp(b);out_stop.append((b,debt))
                if bpm<0 or bpm>9999999:start=b;debt=0.
                else:
                    if bpm!=pre:out_bpm.append((start,bpm))
                    start=None
    if start is not None:
        if not 0<bpm<=9999999:
            raise NotImplementedError("Unbounded terminal legacy warp")
        end_warp(sub(prev,div(mul(debt,bpm),60.)))
        if bpm!=pre:out_bpm.append((start,bpm))
    return out_bpm,out_stop,warps,offset


def sm_ssc(text,fmt,ordinal,*,emulate_cache=False):
    if type(ordinal) is not int or ordinal<0:raise ValueError("Missing simfile chart ordinal")
    # Ignore full-line comments before scanning tags; preserve note newlines.
    items=tags(re.sub(r"(?m)^\s*//[^\n]*","",text))
    own=False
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
        bpms=[(b,v) for b,v in bpms if v]
        stops=[(b,v) for b,v in stops if v]
        if timing.get("WARPS") or timing.get("FAKES") or timing.get("DELAYS"):
            raise NotImplementedError("Nonstandard SM timing tags require loader audit")
        warps=[];fakes=[];delays=[]
        if any(v<0 or v>9999999 for _,v in bpms) or any(v<0 for _,v in stops):
            bpms,stops,warps,offset=legacy_sm_timing(bpms,stops,offset)
        else:
            initial=[v for b,v in sorted(bpms) if b<=0]
            if not initial and bpms:raise NotImplementedError("SM BPM starts after beat zero")
            if initial:bpms=[(0.,initial[-1])]+[(b,v) for b,v in bpms if b>0]
            for b,v in sorted(stops):
                if b<0:offset=sub(offset,v)
            stops=[(b,v) for b,v in stops if b>=0]
    else:
        warps=get("WARPS");fakes=get("FAKES");delays=get("DELAYS")
        if version<f32(.7):
            if emulate_cache and warps:raise NotImplementedError("Legacy SSC cache warp interpretation")
            warps=[(b,sub(v,b) if v>b else v) for b,v in warps]
    parsed=Timing(bpms,offset,stops,delays,warps,fakes)
    if emulate_cache:parsed=cache_roundtrip(parsed,decimals=6 if own else 3)
    return note_masks(data),parsed

def stoi(value):
    """std::stoi accepts an integer prefix, including decimal timestamps."""
    m=re.match(r"\s*[+-]?[0-9]+",value)
    if not m:raise ValueError("Invalid osu integer: "+value)
    n=int(m.group())
    if not -(2**31)<=n<2**31:raise ValueError("osu integer out of range")
    return n

def osu_sections(text):
    sections={};section=""
    for line in text.splitlines():
        line=line.strip()
        if not line or line.startswith("//"):continue
        if line.startswith("[") and line.endswith("]"):section=line[1:-1]
        else:sections.setdefault(section,[]).append(line)
    return sections

def osu_fields(sections,key):
    return dict(tuple(map(str.strip,l.split(":",1))) for l in sections.get(key,[]) if ":" in l)

def osu_effective_bpms(sections):
    """SetTimingData: order by original integer offset, then clamp and
    overwrite. std::sort does not specify tie order. Explore only bounded
    distinct tie permutations and accept if the final result is invariant.
    """
    tp=[]
    for line in sorted(set(sections.get("TimingPoints",[]))):
        v=line.split(",");tp.append((stoi(v[0]),f32(float(v[1]))))
    tp.sort(key=lambda x:x[0])
    # (last positive BPM, immutable list of effective offset/BPM pairs).
    states={(0.,())}
    for offset,group in groupby(tp,key=lambda x:x[0]):
        periods=tuple(v for _,v in group)
        if len(set(periods))==1:
            orders=[periods]
        elif len(periods)<=6:
            orders=set(permutations(periods))
        else:raise NotImplementedError("Too many tied osu timing points")
        next_states=set()
        for last,history in states:
            for order in orders:
                positive=last
                for period in order:
                    if period>0:positive=div(60000.,period);bpm=positive
                    else:bpm=mul(positive,abs(div(period,100.)))
                ms=max(0,offset)
                # Intermediate zero BPMs at clamped/repeated offsets are
                # overwritten in the original vector before AddSegment.
                entries=history[:-1] if history and history[-1][0]==ms else history
                next_states.add((positive,entries+((ms,bpm),)))
                if len(next_states)>256:raise NotImplementedError("Order-dependent osu timing points")
        states=next_states
    alternatives={history for _,history in states}
    if len(alternatives)!=1:raise NotImplementedError("Order-dependent osu timing points at same offset")
    bpms=next(iter(alternatives))
    if any(not 0<v<=9999999 for _,v in bpms):
        raise NotImplementedError("Effective zero or extreme osu BPM")
    return bpms


def osu_bpm_timing(sections):
    bpms=osu_effective_bpms(sections)
    timing=Timing([(0.,bpms[0][1] if bpms else 120.)])
    for ms,bpm in bpms:
        r=osu_ms_row(ms,timing)
        if r==0:continue
        bps=div(bpm,60.)
        last_row=next(reversed(timing.bps))
        if r<last_row:raise NotImplementedError("Nonmonotonic osu BPM rows")
        # TimingData::AddSegment indefinite segment replacement at the
        # final row, including removal when equal to preceding segment.
        if r==last_row:
            if abs(sub(bps,timing.bps[r]))<=1e-6:continue
            previous=list(timing.bps)[-2]
            if abs(sub(bps,timing.bps[previous]))<=1e-6:del timing.bps[r]
            else:timing.bps[r]=bps
        elif abs(sub(bps,timing.bps[last_row]))>1e-6:timing.bps[r]=bps
    return timing

def osu_ms_row(ms,timing):
    # GetBeatInternal with offset temporarily zero, starting at BPM row 0.
    # Uses stored BPS after each event, NOT the GetBPM()/60 fast-path BPS.
    if timing.stops or timing.delays or timing.warps:
        raise NotImplementedError("Nonlinear cached osu timing")
    seconds=div(f32(ms),1000.)
    last_time=0.;last_row=0;bps=timing.bps[0]
    for r,b in list(timing.bps.items())[1:]:
        next_time=add(last_time,div(beat(r-last_row),bps))
        if seconds<next_time:break
        last_time=next_time;last_row=r;bps=b
    return row(abs(add(beat(last_row),mul(sub(seconds,last_time),bps))))

def osu_add_hold(notes,start,end):
    """Port of NoteData::GetTapNoteRangeInclusive/AddHoldNote.
    Track map entries: (kind, duration); kind 1 tap, 2 hold, 0 lift.
    The original iterator range is fixed before merging; do not erase
    every note in a recomputed union or relocate the loader's lift.
    """
    keys=sorted(notes)
    lo=bisect_right(keys,start-1);hi=bisect_right(keys,end-1)
    if lo>0:
        r=keys[lo-1];kind,duration=notes[r]
        if kind==2 and r+duration+1>start:lo-=1
    if hi<len(keys) and keys[hi]==end and notes[end][0]==2:hi+=1
    selected=keys[lo:hi]
    for r in selected:
        kind,duration=notes[r]
        if kind==2:start=min(start,r);end=max(end,r+duration)
    for r in selected:del notes[r]
    notes.pop(end,None)
    notes[start]=(2,end-start)


def osu(text,path,*,timing_override=None,use_lifts=False,emulate_cache=False):
    sections=osu_sections(text)
    if stoi(osu_fields(sections,"General").get("Mode","0"))!=3 or stoi(osu_fields(sections,"Difficulty").get("CircleSize","0"))!=4:
        raise ValueError("Not 4K osu mania")
    # OsuLoader::LoadFromDir sets song timing from the first parsed file.
    # FileSet::GetFilesMatching iterates std::set<File> ordered by lowercase
    # filename (RageUtil_FileDB.h). Reproduce the ASCII loose-file case;
    # refuse ambiguous filename folds and mixed loader formats.
    snapshots={}
    if timing_override is None:
        siblings=[p for p in path.parent.iterdir() if p.is_file() and p.suffix.lower()==".osu"]
        candidates={path:sections}
        for sibling in siblings:
            if sibling==path:continue
            if sibling.stat().st_size>MAX_BYTES:raise ValueError("Sibling simfile too large")
            raw=sibling.read_bytes();snapshots[sibling]=raw
            other=osu_sections(raw.decode("utf-8-sig"))
            if other:candidates[sibling]=other
        names=[p.name.lower() for p in siblings]
        ordered=(emulate_cache and all(p.name.isascii() and not p.is_symlink() for p in siblings)
                 and len(names)==len(set(names)) and not any(p.is_file() and p.suffix.lower() in (".sm",".ssc") for p in path.parent.iterdir()))
        if ordered:
            # Non-owner files do not construct song timing in LoadFromDir.
            first=min(candidates,key=lambda p:p.name.lower())
            timing=osu_bpm_timing(candidates[first])
        else:
            timing=osu_bpm_timing(sections)
            for other in candidates.values():
                candidate=osu_bpm_timing(other)
                if candidate.bps!=timing.bps and (not emulate_cache or cache_roundtrip(candidate,decimals=3).bps!=cache_roundtrip(timing,decimals=3).bps):
                    raise NotImplementedError("Ambiguous shared osu timing; compare cache timing separately")
    else:
        timing=timing_override
    # Cached-load OSU note parsing maps milliseconds using the reloaded
    # shared song timing, then sets offset from the first hit object.
    if emulate_cache:timing=cache_roundtrip(timing,decimals=3)
    taps=[];holds=[]
    for line in sorted(set(sections.get("HitObjects",[]))):
        v=line.split(",");x=stoi(v[0]);ms=stoi(v[2]);kind=stoi(v[3])
        # Native loader ignores objects other than exact type 128 or bit 1.
        if kind!=128 and not kind&1:continue
        if not 0<=x<512:raise ValueError("Invalid osu lane")
        if kind==128:holds.append((ms,stoi(v[5]),x//128))
        else:taps.append((ms,x//128))
    if not taps and not holds:raise ValueError("No osu notes")
    first=min([t for t,_ in taps]+[s for s,_,_ in holds])
    timing.offset=div(f32(-first),1000.)
    lanes=[{} for _ in range(4)]
    for t,lane in taps:
        lanes[lane][osu_ms_row(t-first,timing)]=(1,0)
    # Native std::sort compares start only. Do not choose a potentially
    # platform-dependent order for different holds with equal start/lane.
    tied={}
    for s,e,lane in holds:
        if (s,lane) in tied and tied[s,lane]!=e:
            raise NotImplementedError("Order-dependent equal-start osu holds")
        tied[s,lane]=e
    for s,e,lane in sorted(holds,key=lambda h:h[0]):
        start=osu_ms_row(s-first,timing);end=osu_ms_row(e-first,timing)
        if end>start and use_lifts:end-=1
        if end<=start:
            lanes[lane][start]=(1,0);continue
        osu_add_hold(lanes[lane],start,end)
        if use_lifts:lanes[lane][end+1]=(0,0)
    out={}
    for lane,notes in enumerate(lanes):
        for r,(kind,_) in notes.items():out[r]=out.get(r,0)|((1 if kind else 0)<<lane)
    if any(s.read_bytes()!=raw for s,raw in snapshots.items()):
        raise ValueError("Sibling source changed")
    return out,timing

def source_ordinals(path):
    """Enumerate 4K variants using the same ordinals as sm_ssc.
    Matching geometry is evidence, not a derivation of the ChartKey.
    """
    path=Path(path)
    if path.stat().st_size>MAX_BYTES:raise ValueError("Simfile too large")
    text=path.read_bytes().decode("utf-8-sig")
    fmt=path.suffix.lower()
    if fmt==".osu":
        sections=osu_sections(text)
        if stoi(osu_fields(sections,"General").get("Mode","0"))==3 and stoi(osu_fields(sections,"Difficulty").get("CircleSize","0"))==4:
            return [None]
        return []
    items=tags(re.sub(r"(?m)^\s*//[^\n]*","",text))
    if fmt==".sm":
        blocks=[v for k,v in items if k=="NOTES"]
        result=[i for i,v in enumerate(blocks) if v.split(":",1)[0].strip().lower()=="dance-single"]
    elif fmt==".ssc":
        blocks=[]
        for k,v in items:
            if k=="NOTEDATA":blocks.append([])
            elif blocks:blocks[-1].append((k,v))
        result=[i for i,b in enumerate(blocks) if any(k=="STEPSTYPE" and v.lower()=="dance-single" for k,v in b)]
    else:raise NotImplementedError("Unknown source format")
    if len(result)>128:raise NotImplementedError("Too many source variants for diagnostic")
    return result


def source_features(path):
    """Source-level inventory only; not proof that a special event survives
    native loading or contributes to difficulty. Never modifies the file.
    """
    path=Path(path)
    if path.stat().st_size>MAX_BYTES:raise ValueError("Simfile too large")
    text=path.read_bytes().decode("utf-8-sig")
    features=set()
    if path.suffix.lower()==".sm":
        for key,value in tags(text):
            if key not in ("BPMS","STOPS","FREEZES"):continue
            entries=pairs(value,row_notation=True)
            if key=="BPMS":
                if any(v<0 for _,v in entries):features.add("sm_negative_bpm")
                if any(v>9999999 for _,v in entries):features.add("sm_fast_bpm")
            elif any(v<0 for _,v in entries):features.add("sm_negative_stop")
    elif path.suffix.lower()==".osu":
        sections=osu_sections(text);ranges=[[] for _ in range(4)]
        for line in sections.get("HitObjects",[]):
            v=line.split(",")
            if stoi(v[3])!=128:continue
            lane=stoi(v[0])//128
            if not 0<=lane<4:continue
            start=stoi(v[2]);end=stoi(v[5])
            if end>start:ranges[lane].append((start,end))
        if any(ranges):features.add("osu_holds")
        for lane in ranges:
            previous=None
            for start,end in sorted(lane):
                if previous is not None:
                    if start<previous:features.add("osu_overlapping_holds")
                    elif start==previous:features.add("osu_touching_holds")
                previous=end if previous is None else max(end,previous)
    return sorted(features)


def normalize(path,ordinal,*,timing_override=None,use_lifts=False,emulate_cache=False):
    if timing_override is not None and emulate_cache:raise ValueError("Timing modes are mutually exclusive")
    path=Path(path);fmt=path.suffix.lower().lstrip(".")
    if path.stat().st_size>MAX_BYTES:raise ValueError("Simfile too large")
    raw=path.read_bytes();text=raw.decode("utf-8-sig")
    if fmt in ("sm","ssc"):masks,timing=sm_ssc(text,fmt,ordinal,emulate_cache=emulate_cache)
    elif fmt=="osu" and ordinal is None:masks,timing=osu(text,path,timing_override=timing_override,use_lifts=use_lifts,emulate_cache=emulate_cache)
    else:raise NotImplementedError("Unsupported native format or variant")
    if timing_override is not None and fmt!="osu":timing=timing_override
    rows=[r for r in sorted(masks) if timing.judgable(r)]
    if not rows or len(rows)>MAX_ROWS:raise ValueError("Native row count out of bounds")
    absolute=[[r,masks[r],t] for r,t in zip(rows,timing.elapsed(rows))]
    origin=absolute[0][2]
    serialized=[[m,sub(t,origin)] for _,m,t in absolute if m]
    if not serialized or any(t<0 or t>3600 for _,t in serialized) or any(b[1]<a[1] for a,b in zip(serialized,serialized[1:])):
        raise ValueError("Invalid serialized native times")
    if raw!=path.read_bytes():raise ValueError("Source changed during normalization")
    return {"policy":POLICY,"format":fmt,"raw_rows":absolute,"rows":serialized,
            "timing_source":"native_cache" if timing_override is not None else ("emulated_cache" if emulate_cache else "simfile")}
