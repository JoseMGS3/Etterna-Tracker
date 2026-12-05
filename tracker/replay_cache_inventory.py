"""Diagnostic replay geometry from independently corroborated inventories.

The cache stores chord masks and relative times, not hold tail rows.
ReplaysV2 stores typed heads, not physical inputs or complete tail geometry.
Use both together with the actual source and original InputData. A one-row
neighborhood is an explicit diagnostic correspondence constraint, not a
native timing identity claim or a relaxation of the 1 ms replay clock.
OSU simulation uses unchanged raw source endpoints. Never award credit.
"""
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import replace
import hashlib
import math
import struct

from .replay_cached_timing import read_cache_row, cache_bpms
from .replay_geometry import Geometry, full_geometry
from .replay_historical_timing import _chart_key, read_score_v2, _all_event_clock, verify_v2_inventory
from .replay_native_row_offset import _all_references_match
from .replay_geometry import validate_full_markers
from .replay_clock import clock_residuals
from .replay_origin import clock_passes
from .replay_quick_recovery import _check_source, _finish
from .replay_osu_clock import native_stoi, sections
from .vendor.stepmania_timing import SSCWarpTiming


class RelativeRows:
    def __init__(self,bpms):
        self.rows=sorted(bpms)
        self.times=[0.]
        self.slopes=[60/(48*bpms[r]) for r in self.rows]
        for i,r in enumerate(self.rows[1:],1):
            self.times.append(self.times[-1]+(r-self.rows[i-1])*self.slopes[i-1])

    def time(self,row):
        i=bisect_right(self.rows,row)-1
        return self.times[i]+(row-self.rows[i])*self.slopes[i]

    def row(self,time):
        if not math.isfinite(time) or time<0:
            raise ValueError("invalid relative row time")
        i=bisect_right(self.times,time)-1
        return math.floor(self.rows[i]+(time-self.times[i])/self.slopes[i]+.5)


def typed_v2(v2_text):
    """Parse only typed tap/hold heads; full V2 proof runs separately."""
    out={}
    for line in v2_text.splitlines():
        a=line.split()
        if a and a[0]=="H":
            continue
        if len(a) not in (3,4):
            raise ValueError("invalid cache inventory V2 record")
        r,col=int(a[0]),int(a[2])
        kind=int(a[3]) if len(a)==4 else 1
        if r<0 or not 0<=col<4 or kind not in (1,2) or (col,r) in out:
            raise ValueError("unsupported cache inventory V2 head")
        out[col,r]=kind
    if not out:
        raise ValueError("empty cache inventory V2")
    return out


def cache_heads(blob, mapper, first):
    """Decode the source-independent nearest cache rows; no replay fitting.

    A nearest-row separation of 0.05 ms excludes nearly tied inversions.
    This is an explicit diagnostic guard, not a native Etterna constant.
    """
    if not isinstance(blob,bytes) or not blob or len(blob)%8:
        raise ValueError("invalid serialized cache inventory")
    records=[]
    maximum=0.
    margin=float("inf")
    for mask,t in struct.iter_unpack("<If",blob):
        if not 0<mask<16 or not math.isfinite(t) or t<0:
            raise ValueError("invalid serialized cache entry")
        time=mapper.time(first)+t
        row=mapper.row(time)
        ds=sorted(abs(mapper.time(r)-time)*1000
                  for r in range(max(0,row-1),row+2))
        if ds[0]>1 or ds[1]-ds[0]<=.05:
            raise ValueError("cache row inversion is not sufficiently corroborated")
        if records and row<=records[-1][0]:
            raise ValueError("non-increasing serialized cache rows")
        records.append((row,mask))
        maximum=max(maximum,ds[0])
        margin=min(margin,ds[1]-ds[0])
    if records[0][0]!=first:
        raise ValueError("serialized cache first row differs")
    return records,{"cache_rows":len(records),"cache_max_abs_ms":maximum,
                    "cache_nearest_margin_ms":margin,
                    "cache_sha256":hashlib.sha256(blob).hexdigest()}


def _masks(heads):
    masks=defaultdict(int)
    for c,r in heads:
        masks[r]|=1<<c
    return sorted(masks.items())


def _compare_chords(cache_rows,replay_rows):
    if len(cache_rows)!=len(replay_rows):
        raise ValueError("cache/replay chord count differs")
    shifts=Counter()
    for (cr,cm),(rr,rm) in zip(cache_rows,replay_rows):
        if cm!=rm or abs(cr-rr)>1:
            raise ValueError("cache/replay chord identity differs")
        shifts[rr-cr]+=1
    return dict(shifts)


def _key_from_typed(heads,bpms):
    # ChartKey includes head types and BPM, not hold durations.
    g=Geometry(dict.fromkeys(heads,0.),[],set(),{},
               {k:0 for k,t in heads.items() if t==2},0,0)
    return _chart_key(g,bpms)


def recover_cache_inventory(root,timeline,chart,v2_text):
    """Read-only source/cache/V2 candidate, after ordinary paths fail."""
    if chart.get("warnings") or chart.get("zero_duration_holds"):
        raise ValueError("cache inventory requires clean source")
    raw=_check_source(chart)
    if chart["format"] not in ("sm","osu"):
        raise ValueError("cache inventory source format unsupported")
    if chart["chart_key"]!=timeline.header.chart_key:
        raise ValueError("cache inventory chart identity differs")
    cache=read_cache_row(root,chart)
    if cache["TIMINGDATAID"] is not None or any(cache[k] not in ("",None)
                for k in ("STOPS","DELAYS","WARPS","FAKES")):
        raise ValueError("cache inventory requires BPM-only timing")
    bpms=cache_bpms(cache["BPMS"])
    mapper=RelativeRows(bpms)
    replay=typed_v2(v2_text)
    replay_masks=_masks(replay)
    replay_key=_key_from_typed(replay,bpms)
    repartition=replay_key!=timeline.header.chart_key
    if repartition and chart["format"]!="osu":
        raise ValueError("cache inventory replay ChartKey differs")
    h=timeline.header
    if not math.isfinite(h.song_offset):
        raise ValueError("invalid historical song origin")
    clock=SSCWarpTiming(bpms=[(r/48,b) for r,b in bpms.items()],
                         stops=[],delays=[],warps=[],offset=h.song_offset)
    source=defaultdict(list)
    omitted=[]
    original=None
    if chart["format"]=="sm":
        # The SM fallback is deliberately tap-only, constant BPM.
        original=full_geometry(chart)
        if (original.holds or original.rolls or original.mines or original.lifts
                or len(bpms)!=1 or original.row_clock.stops or original.row_clock.delays
                or original.row_clock.warps or original.row_clock.fakes
                or any(abs(s-60/(48*bpms[0]))>1e-10 for s in original.row_clock.slopes)
                or abs(float(cache["OFFSET"])+original.row_clock.seconds(0))>.00000051):
            raise ValueError("cache inventory requires simple tap-only SM source")
        first=min(r for c,r in original.anchors)
        for c,r in original.anchors:
            source[c].append((r,original.anchors[c,r]*1000,None))
    else:
        text=raw.decode("utf-8-sig")
        data=sections(text)
        for sec,k,v in (("General","Mode","3"),("Difficulty","CircleSize","4")):
            fields=dict((a.strip(),b.strip()) for a,b in
                        (l.split(":",1) for l in data.get(sec,[]) if ":" in l))
            if fields.get(k)!=v:
                raise ValueError("cache inventory requires 4K mania source")
        objects=[]
        for line in data["HitObjects"]:
            a=line.split(",")
            x,ms,kind=native_stoi(a[0]),native_stoi(a[2]),native_stoi(a[3])
            if not 0<=x<512:
                raise ValueError("cache inventory unsupported OSU lane")
            if kind==132 and repartition:
                # NotesLoaderOSU accepts exact 128 holds or bit-1 taps;
                # exact 132 is neither. Only omit this known object type.
                tail=native_stoi(a[5])
                if tail<=ms:
                    raise ValueError("invalid omitted type132 duration")
                omitted.append((x//128,ms,tail))
                continue
            if kind!=128 and not(kind&1 and not kind&128):
                raise ValueError("cache inventory unsupported OSU object")
            tail=native_stoi(a[5]) if kind==128 else None
            if tail is not None and tail<=ms:
                raise ValueError("cache inventory unsupported hold duration")
            objects.append((x//128,ms,tail))
        if not objects or Counter(objects+omitted)!=Counter(tuple(n) for n in chart["notes"]):
            raise ValueError("cache inventory source endpoints differ from import")
        first_ms=min(ms for c,ms,t in objects)
        if abs(first_ms/1000+h.song_offset)>.00000051:
            raise ValueError("cache inventory source/replay origin differs")
        first=0
        for c,ms,t in objects:
            source[c].append((mapper.row((ms-first_ms)/1000),ms,t))
    cache_rows,proof=cache_heads(cache["SERIALIZEDNOTEDATA"],mapper,first)
    if repartition:
        # Only the distinct chord-count failure is supported. The per-lane
        # bijection, independent cache key and complete replay proof below
        # remain mandatory. Do not claim a matching playback ChartKey.
        if len(cache_rows)==len(replay_masks):
            raise ValueError("cache inventory unexplained playback key mismatch")
        shifts=None
    else:
        shifts=_compare_chords(cache_rows,replay_masks)
    cache_by_lane=defaultdict(list)
    for row,mask in cache_rows:
        for c in range(4):
            if mask&(1<<c):
                cache_by_lane[c].append(row)
    replay_by_lane=defaultdict(list)
    for (c,row),kind in replay.items():
        replay_by_lane[c].append((row,kind))
    cache_typed={}
    anchors={}
    holds={}
    notes=[]
    source_cache=Counter()
    source_replay=Counter()
    head_delta=tail_delta=0.
    for c in range(4):
        src=sorted(source[c],key=lambda n:n[1])
        cached=cache_by_lane[c]
        played=sorted(replay_by_lane[c])
        if len(src)!=len(cached) or len(src)!=len(played):
            raise ValueError("cache inventory lane counts differ")
        last_raw=-math.inf
        last_row=-1
        for (sr,ms,tail),cr,(rr,kind) in zip(src,cached,played):
            if (ms<=last_raw or rr<=last_row or kind!=(2 if tail is not None else 1)
                    or abs(sr-cr)>1 or abs(sr-rr)>1 or abs(cr-rr)>1):
                raise ValueError("cache inventory source lane/type/row differs")
            if original is not None and sr!=cr:
                raise ValueError("cache inventory SM source row differs from cache")
            source_cache[cr-sr]+=1
            source_replay[rr-sr]+=1
            cache_typed[c,cr]=kind
            anchors[c,rr]=clock.seconds(rr/48)
            if original is not None:
                notes.append((c,anchors[c,rr]*1000,None))
                last_row=rr
            else:
                # Preserve original absolute OSU timestamps for the
                # Mania Hub simulation. Native rows only validate replay
                # references/marker ownership, not invented tail times.
                notes.append((c,ms,tail))
                head_delta=max(head_delta,abs(anchors[c,rr]*1000-ms))
                last_row=rr
                if tail is not None:
                    end=mapper.row((tail-first_ms)/1000)
                    if end<=rr:
                        raise ValueError("cache inventory reconstructed hold is nonpositive")
                    holds[c,rr]=end
                    tail_delta=max(tail_delta,abs(clock.seconds(end/48)*1000-tail))
                    last_row=end
            last_raw=ms if tail is None else tail
    if _key_from_typed(cache_typed,bpms)!=timeline.header.chart_key:
        raise ValueError("cache inventory cache ChartKey differs")
    if original is not None and not any(k for k in source_replay):
        raise ValueError("cache inventory SM local row recovery not needed")
    policy=("sm_cache_v2_local_rows_v1" if original is not None
            else "osu_cache_v2_chord_repartition_v1" if repartition
            else "osu_cache_v2_local_rows_v1")
    geo=Geometry(anchors,sorted(notes,key=lambda n:(n[1],n[0])),set(),{},holds,
                 head_delta,tail_delta,set(),policy,{},clock)
    if repartition:
        # The cache key has just been independently reproduced. The
        # playback key deliberately differs; do not weaken any other gate.
        if not _all_references_match(timeline,geo,0):
            raise ValueError("cache repartition typed references differ")
        v2=verify_v2_inventory(timeline,geo,v2_text)
        audit=clock_residuals(timeline,geo.anchors)
        if not clock_passes(audit):
            raise ValueError("cache repartition press clock not passed")
        all_clock=_all_event_clock(timeline,geo)
        diag={}
        validate_full_markers(timeline,geo,diagnostics=diag)
        evidence={"chart_key":timeline.header.chart_key,"v2":v2,
                  "all_event_clock":all_clock,
                  "hold_associations":diag.get("hold_marker_associations",[]),
                  "credit_eligible":False}
    else:
        audit,evidence=_finish(timeline,geo,bpms,v2_text)
    evidence.update(proof,policy=policy,source_cache_row_shifts=dict(source_cache),
                    source_replay_row_shifts=dict(source_replay),
                    cache_replay_chord_shifts=shifts,
                    source_head_count=len(notes),cache_song_offset=float(cache["OFFSET"]),
                    header_song_offset=h.song_offset,
                    source_sha256=chart["file_sha256"],
                    osu_raw_endpoints_preserved=original is None,
                    historical_tail_identity_proven=False,
                    maximum_source_head_row_difference=1,
                    cache_chart_key=timeline.header.chart_key,playback_chart_key=replay_key,
                    playback_key_matches=not repartition,
                    cache_chord_count=len(cache_rows),playback_chord_count=len(replay_masks),
                    omitted_type132=omitted)
    return geo,audit,evidence
