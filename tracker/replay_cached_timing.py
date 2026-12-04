"""Fallback for cached OSU timing, without fitting replay timestamps.

Reference Etterna 2d706147cc4bcf95a8ceb24dc4f4129be207f803:
SongCacheIndex, NotesLoaderOSU::MsToNoteRow, TimingData::GetBeatInternal,
Steps::GenerateChartKey, NoteData::SerializeNoteData2. Cache schema 248.

Require matching source timing and independently stored note masks/times,
both original and cached reconstruction keys, and exact replay inventory.
The cache's serialized tap times do not themselves prove hold tails.
"""
from bisect import bisect_right
from collections import defaultdict
from contextlib import closing
import hashlib
import math
from pathlib import Path
import re
import sqlite3
import struct

from .charts import resolve_path
from .dan import chart_source
from .replay_geometry import Geometry, osu_objects, endpoint_summary
from .replay_osu_clock import f32, osu_bpms, sections, native_stoi
from .replay_msvc_sort import MSVC_POLICY
from .replay_osu_alternate import verify_alternate_osu

POLICY = "osu_cached_timing_float32_v1"
MAX_FLOAT_ROW_ERROR = 0.125  # audit bound in rows, NOT a global ms tolerance
BLOB_CLOCK_MAX_MS = 1.0


class FloatRowClock:
    """Float32 operations in native order and independent double inverse."""
    def __init__(self,bpms, *, corroborated_precision=False):
        self.corroborated_precision=corroborated_precision
        self.max_inverse_error_ms=0.0
        self.rows = sorted(bpms)
        if not self.rows or self.rows[0] != 0:
            raise ValueError("cached BPM clock must begin at zero")
        self.bps = [f32(f32(bpms[r])/60) for r in self.rows]
        if any(b<=0 for b in self.bps):
            raise ValueError("invalid cached BPS")
        self.floats,self.exact = [0.0],[0.0]
        self.slopes = [60/(48*bpms[r]) for r in self.rows]
        for i,r in enumerate(self.rows[1:],1):
            delta = r-self.rows[i-1]
            self.floats.append(f32(self.floats[-1]+f32(f32(f32(delta)/48)/self.bps[i-1])))
            self.exact.append(self.exact[-1]+delta*self.slopes[i-1])
        if any(b<=a for a,b in zip(self.floats,self.floats[1:])):
            raise ValueError("non-increasing float32 timing")
        self.max_error = self.max_round_distance = 0.0
        self.endpoints = 0

    def row(self,ms,_bpms, *, timing_segment=False):
        t = f32(f32(ms)/1000)
        if t<0:
            raise ValueError("negative osu relative timestamp")
        i = bisect_right(self.floats,t)-1
        beat = f32(f32(f32(self.rows[i])/48)+f32(f32(t-self.floats[i])*self.bps[i]))
        value = f32(beat*48)
        rounded = math.floor(abs(value)+0.5)
        j = bisect_right(self.exact,ms/1000)-1
        ideal = self.rows[j]+(ms/1000-self.exact[j])/self.slopes[j]
        error = abs(value-ideal)
        distance = abs(rounded-value)
        if not timing_segment and self.corroborated_precision:
            # Only for the independent native-note proof. Check the float
            # coordinate against the double clock in both rows and time.
            k=bisect_right(self.rows,value)-1
            inverse=self.exact[k]+(value-self.rows[k])*self.slopes[k]
            inverse_error=abs(inverse-ms/1000)*1000
            if error>0.5 or inverse_error>BLOB_CLOCK_MAX_MS:
                raise ValueError("full precision float32 inverse proof exceeds bound")
            self.max_inverse_error_ms=max(self.max_inverse_error_ms,inverse_error)
        elif not timing_segment and error>MAX_FLOAT_ROW_ERROR:
            raise ValueError("float32 row proof exceeds audit bound")
        if distance>0.5:
            raise ValueError("float32 row proof exceeds audit bound")
        self.max_error=max(self.max_error,error)
        self.max_round_distance=max(self.max_round_distance,distance)
        self.endpoints+=1
        return rounded


def cache_bpms(value):
    if not isinstance(value,str) or not value.strip():
        raise ValueError("empty cached BPM timing")
    out={}
    for point in value.split(","):
        # This fallback covers the observed three-decimal song serializer.
        match=re.fullmatch(r"\s*(\d+\.\d{3})=(\d+\.\d{3})\s*",point)
        if not match:
            raise ValueError("unsupported cached BPM serialization")
        beat,bpm=map(float,match.groups())
        row=math.floor(beat*48+0.5)
        if (abs(beat-row/48)>0.000501 or bpm<=0 or not math.isfinite(bpm)
                or row in out or (out and row<=next(reversed(out)))):
            raise ValueError("invalid cached BPM segment")
        out[row]=bpm
    if 0 not in out:
        raise ValueError("cached BPM timing does not start at zero")
    return out


def coalesce(bpms):
    result={}
    last=None
    for row,bpm in sorted(bpms.items()):
        bps=f32(bpm/60)
        if last is None or abs(f32(bps-last))>1e-6:
            result[row]=bpm
            last=bps
    return result


def timing_matches(text,cached, *, float_segments=False):
    """Choose timing by serialized BPM evidence, not replay or accuracy."""
    matches={}
    for policy in ("stable",MSVC_POLICY):
        try:
            original=coalesce(osu_bpms(sections(text).get("TimingPoints",[]),
                                       sort_policy=policy, **({"row_mapper": segment_row}
                                       if float_segments else {})))
        except ValueError:
            continue
        if original.keys()!=cached.keys():
            continue
        # Native BPM is BPS*60; compare the actual three-decimal rounding.
        if any(abs(f32(f32(b/60)*60)-cached[r])>0.000500001
               for r,b in original.items()):
            continue
        matches.setdefault(tuple(original.items()),[]).append(
            policy + ("+float32_segments" if float_segments else ""))
    return matches


def segment_row(ms,bpms):
    # Segment placement itself is corroborated by exact serialized row/BPM
    # equality. The independent endpoint proof retains its original bound.
    return FloatRowClock(bpms).row(ms,bpms,timing_segment=True)


def source_timing(text,cached):
    matches=timing_matches(text,cached)
    if len(matches)!=1:
        raise ValueError("cached BPM timing not uniquely corroborated by source")
    pairs,policies=next(iter(matches.items()))
    return dict(pairs),policies


def extended_source_timing(text,cached,source):
    """Only fallback after legacy failure; reject distinct candidate clocks."""
    matches=timing_matches(text,cached)
    if len(matches)>1:
        raise ValueError("cached BPM timing not uniquely corroborated by source")
    if matches:
        pairs,policies=next(iter(matches.items()))
        return dict(pairs),policies,{}
    matches=timing_matches(text,cached,float_segments=True)
    if len(matches)>1:
        raise ValueError("cached BPM timing not uniquely corroborated by source")
    if matches:
        pairs,policies=next(iter(matches.items()))
        return dict(pairs),policies,{"timing_recovery":"float32_segment_placement_v1"}
    # Native Song timing may come from another difficulty in the same
    # directory. Only borrow timing, never notes, OD, or chart identity.
    source=Path(source).resolve(strict=True)
    choices={}
    for sibling in sorted(source.parent.glob("*.osu")):
        if sibling.is_symlink() or sibling.resolve().parent!=source.parent or sibling.resolve()==source:
            continue
        try:
            raw=sibling.read_bytes()
            other=raw.decode("utf-8-sig")
            data=sections(other)
            general=dict(l.split(":",1) for l in data.get("General",[]) if ":" in l)
            difficulty=dict(l.split(":",1) for l in data.get("Difficulty",[]) if ":" in l)
            if general.get("Mode","").strip()!="3" or difficulty.get("CircleSize","").strip()!="4":
                continue
            if not data.get("TimingPoints"):
                continue
            found=timing_matches(other,cached)
            if not found:
                found=timing_matches(other,cached,float_segments=True)
            for pairs,policies in found.items():
                choices.setdefault(pairs,[]).append({
                    "filename":sibling.name,"sha256":hashlib.sha256(raw).hexdigest(),
                    "policies":policies})
        except (OSError,UnicodeError,ValueError,ArithmeticError):
            continue
    if len(choices)!=1:
        raise ValueError("cached BPM timing not uniquely corroborated by source")
    pairs,siblings=next(iter(choices.items()))
    return dict(pairs),sorted({p for s in siblings for p in s["policies"]}),{
        "timing_recovery":"same_directory_song_timing_v1","timing_sources":siblings}


def precision_timing_matches(text,cached):
    """Match every ordered source BPM to the native serialized sequence.

    Native rows come from the cache; only the unrounded values come from
    source. Do not fit a tempo, insert/delete a segment or use replay data.
    """
    matches={}
    points=sections(text).get("TimingPoints",[])
    if not points:
        return matches
    for policy in ("stable",MSVC_POLICY):
        try:
            source=coalesce(osu_bpms(points,sort_policy=policy,row_mapper=segment_row))
        except (ValueError,ArithmeticError):
            continue
        if len(source)!=len(cached) or any(
                abs(f32(f32(b/60)*60)-c)>0.000500001
                for b,c in zip(source.values(),cached.values())):
            continue
        pairs=tuple(zip(cached,source.values()))
        shifts=[abs(a-b) for a,b in zip(source,cached)]
        matches.setdefault(pairs,[]).append({
            "policy":policy+"+float32_segments",
            "segment_rows_differ":sum(bool(x) for x in shifts),
            "max_segment_row_difference":max(shifts)})
    return matches


def precision_source_timing(text,cached,source):
    own=precision_timing_matches(text,cached)
    if len(own)>1:
        raise ValueError("full precision BPM sequence not unique")
    if own:
        pairs,proof=next(iter(own.items()))
        return dict(pairs),sorted({p["policy"] for p in proof}),{
            "precision_timing_sources":[{"filename":Path(source).name,
                "matches":proof}]}
    source=Path(source).resolve(strict=True)
    choices={}
    for sibling in sorted(source.parent.glob("*.osu")):
        if sibling.is_symlink() or sibling.resolve().parent!=source.parent or sibling.resolve()==source:
            continue
        try:
            raw=sibling.read_bytes()
            other=raw.decode("utf-8-sig")
            data=sections(other)
            general=dict((k.strip(),v.strip()) for k,v in
                         (l.split(":",1) for l in data.get("General",[]) if ":" in l))
            difficulty=dict((k.strip(),v.strip()) for k,v in
                            (l.split(":",1) for l in data.get("Difficulty",[]) if ":" in l))
            if general.get("Mode")!="3" or difficulty.get("CircleSize")!="4":
                continue
            for pairs,proof in precision_timing_matches(other,cached).items():
                choices.setdefault(pairs,[]).append({"filename":sibling.name,
                    "sha256":hashlib.sha256(raw).hexdigest(),"matches":proof})
        except (OSError,UnicodeError,ValueError,ArithmeticError):
            continue
    if len(choices)!=1:
        raise ValueError("full precision BPM sequence not unique")
    pairs,proof=next(iter(choices.items()))
    return dict(pairs),sorted({p["policy"] for s in proof for p in s["matches"]}),{
        "precision_timing_sources":proof}


def normalize_cached_objects(text):
    """Candidate for combo-flagged holds, accepted only by full native proof."""
    section=None
    result=[]
    count=0
    for raw in text.splitlines():
        line=raw.strip()
        if line.startswith("[") and line.endswith("]"):
            section=line[1:-1]
        elif section=="HitObjects" and line and not line.startswith("//"):
            fields=raw.split(",")
            if len(fields)>=5 and fields[3].strip()=="132":
                fields[3]="128"
                raw=",".join(fields)
                count+=1
        result.append(raw)
    return ("\n".join(result) if count else text),count


def omit_combo_flagged_holds(text):
    """Remove only exact type 132; keep original endpoint evidence."""
    section=None
    result=[]
    removed=[]
    for raw in text.splitlines():
        line=raw.strip()
        if line.startswith("[") and line.endswith("]"):
            section=line[1:-1]
        elif section=="HitObjects" and line and not line.startswith("//"):
            fields=line.split(",")
            if len(fields)>=5 and fields[3].strip()=="132":
                if len(fields)<6:
                    raise ValueError("missing flagged osu hold end")
                x,head,tail=(native_stoi(fields[i]) for i in (0,2,5))
                if not 0<=x<512 or tail<=head:
                    raise ValueError("invalid flagged osu hold")
                removed.append((x//128,head,tail))
                continue
        result.append(raw)
    return ("\n".join(result) if removed else text),removed


def key_modes(anchors,holds,bpms,key):
    modes=[]
    rows=sorted(bpms)
    for lifts in (False,True):
        cells={}
        for c,r in anchors:
            cells.setdefault(r,[0]*4)[c]=2 if (c,r) in holds else 1
        if lifts:
            for (c,_),r in holds.items():
                if cells.setdefault(r,[0]*4)[c]:
                    raise ValueError("cached lift collision")
                cells[r][c]=5
        pieces=[]
        for r,v in sorted(cells.items()):
            bpm=f32(f32(f32(bpms[rows[bisect_right(rows,r)-1]])/60)*60)
            pieces.append("".join(map(str,v))+str(int(f32(bpm+f32(0.374643)))))
        if "X"+hashlib.sha1("".join(pieces).encode("ascii")).hexdigest()==key:
            modes.append(lifts)
    return modes


def read_cache_row(root,chart):
    root=Path(root).resolve()
    source=Path(chart["path"]).resolve(strict=True)
    if not source.is_relative_to(root/"Songs"):
        raise ValueError("cached source outside Songs")
    path=(root/"Cache"/"cache.db").resolve(strict=True)
    try:
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            db.row_factory=sqlite3.Row
            if [r[0] for r in db.execute("SELECT VERSION FROM dbinfo")] != [248]:
                raise ValueError("unsupported native cache version")
            rows=db.execute("""SELECT st.ID AS step_id, st.STEPFILENAME AS STEPFILENAME,
                  st.TIMINGDATAID AS TIMINGDATAID,
                  st.SERIALIZEDNOTEDATA AS SERIALIZEDNOTEDATA,
                  s.OFFSET AS OFFSET, s.BPMS AS BPMS, s.STOPS AS STOPS,
                  s.DELAYS AS DELAYS, s.WARPS AS WARPS, s.FAKES AS FAKES
                  FROM steps st JOIN songs s ON st.SONGID=s.ID
                  WHERE st.CHARTKEY=?""",(chart["chart_key"],)).fetchall()
            matches=[dict(r) for r in rows if r["STEPFILENAME"] and
                     resolve_path(root,r["STEPFILENAME"]).resolve()==source]
    except sqlite3.Error as exc:
        raise ValueError("native timing cache query failed: "+str(exc)) from exc
    if len(matches)!=1:
        raise ValueError("native timing cache source row not unique")
    return matches[0]


def validate_blob(blob,original_heads,cached_clock):
    """Independently corroborate original head rows and relative times."""
    if not isinstance(blob,bytes) or not blob or len(blob)%8:
        raise ValueError("unsupported serialized NoteInfo layout")
    masks=defaultdict(int)
    for c,r in original_heads:
        masks[r]|=1<<c
    rows=sorted(masks)
    values=list(struct.iter_unpack("<If",blob))
    if len(values)!=len(rows) or rows[0]!=0:
        raise ValueError("serialized note row count differs")
    start=cached_clock.seconds(0)
    maximum=0.0
    for (mask,t),r in zip(values,rows):
        if mask!=masks[r] or not math.isfinite(t):
            raise ValueError("serialized note mask differs")
        delta=abs((cached_clock.seconds(r/48)-start-t)*1000)
        if delta>BLOB_CLOCK_MAX_MS:
            raise ValueError("serialized note clock differs by over 1ms")
        maximum=max(maximum,delta)
    return {"serialized_rows":len(rows),"serialized_heads":sum(m.bit_count() for m in masks.values()),
            "serialized_max_delta_ms":maximum,"serialized_sha256":hashlib.sha256(blob).hexdigest()}


def prepare_cached_geometry(root,chart, *, source_rows=False):
    if (chart.get("source_ambiguous") or chart.get("od_ambiguous")
            or chart.get("warnings") or chart.get("zero_duration_holds")):
        raise ValueError("native cache fallback requires unambiguous clean source")
    kind,text,_,_=chart_source(chart)
    if kind!="original_osu":
        raise ValueError("native cache fallback requires OSU")
    data=sections(text)
    for section,key,value in (("General","Mode","3"),("Difficulty","CircleSize","4")):
        fields=dict((k.strip(),v.strip()) for k,v in
                    (l.split(":",1) for l in data.get(section,[]) if ":" in l))
        if fields.get(key)!=value:
            raise ValueError("native cache fallback requires 4K mania")
    cache=read_cache_row(root,chart)
    if cache["TIMINGDATAID"] is not None or any(cache[k] not in ("",None)
            for k in ("STOPS","DELAYS","WARPS","FAKES")):
        raise ValueError("native cache fallback requires song BPM-only timing")
    cached=cache_bpms(cache["BPMS"])
    try:
        original,policies,timing_evidence=extended_source_timing(text,cached,chart["path"])
        return _prove_object_candidates(chart,cache,cached,original,policies,timing_evidence,text,
                                        source_rows=source_rows)
    except ValueError as exc:
        if str(exc) not in (
                "cached BPM timing not uniquely corroborated by source",
                "float32 row proof exceeds audit bound",
                "native ChartKey or lift mode not corroborated",
                "serialized note row count differs",
                "serialized note mask differs",
                "serialized note clock differs by over 1ms",
                "osu native row overlap or collision"):
            raise
        prior_failure=str(exc)
    try:
        original,policies,timing_evidence=precision_source_timing(text,cached,chart["path"])
    except ValueError:
        raise ValueError(prior_failure) from None
    timing_evidence.update(precision_recovery="osu_cache_source_precision_v1",
                           legacy_precision_failure=prior_failure)
    return _prove_object_candidates(chart,cache,cached,original,policies,
                                    timing_evidence,text,full_precision=True,
                                    source_rows=source_rows)


def _prove_object_candidates(chart,cache,cached,original,policies,timing_evidence,text,
                             *, full_precision=False, source_rows=False):
    object_text,combo_holds=normalize_cached_objects(text)
    try:
        return _prove_cached_geometry(chart,cache,cached,original,policies,
                                      timing_evidence,object_text,combo_holds,
                                      full_precision=full_precision,source_rows=source_rows)
    except ValueError as exc:
        if not combo_holds or str(exc)!="native ChartKey or lift mode not corroborated":
            raise
    # Three real source maps corroborate omission (not conversion to tap).
    # Still require all independent gates for every chart and replay.
    object_text,removed=omit_combo_flagged_holds(text)
    if len(removed)!=combo_holds:
        raise ValueError("flagged osu object inventory differs")
    return _prove_cached_geometry(chart,cache,cached,original,policies,
                                  timing_evidence,object_text,combo_holds,removed,
                                  full_precision=full_precision,source_rows=source_rows)


def _prove_cached_geometry(chart,cache,cached,original,policies,
                           timing_evidence,object_text,combo_holds,removed=(),
                           *, full_precision=False, source_rows=False):
    raw_mapper=FloatRowClock(original,corroborated_precision=full_precision)
    original_clocks=[]
    oa,oh,raw,original_objects=osu_objects(object_text,bpms_override=original,
                    row_mapper=raw_mapper.row,clock_out=original_clocks)
    mapper=FloatRowClock(original if (full_precision or source_rows) else cached,
                         corroborated_precision=full_precision)
    clocks=[]
    a,h,notes,objects=osu_objects(object_text,bpms_override=cached,row_mapper=mapper.row,
                                   clock_out=clocks)
    clock=clocks[0]
    imported=[tuple(n) for n in chart["notes"]]
    if sorted(notes)!=sorted(raw) or sorted([*notes,*removed])!=sorted(imported):
        raise ValueError("cached timing changed raw OSU endpoints")
    if removed and min(n[1] for n in imported)!=min(n[1] for n in notes):
        raise ValueError("flagged osu omission changes source origin")
    offset=float(cache["OFFSET"])
    if not math.isfinite(offset) or abs(offset+clock.seconds(0))>0.00000051:
        raise ValueError("cached song offset differs from source")
    key=chart["chart_key"]
    modes=set(key_modes(oa,oh,original,key))&set(key_modes(a,h,cached,key))
    if not modes or (h and len(modes)!=1):
        raise ValueError("native ChartKey or lift mode not corroborated")
    lifts_enabled=True in modes and bool(h)
    evidence=validate_blob(cache["SERIALIZEDNOTEDATA"],oa,clock)
    if full_precision or source_rows:
        # Same independently generated native rows, validated against both
        # clocks. The simulation uses the unrounded source clock.
        rounded_delta=evidence["serialized_max_delta_ms"]
        clock=original_clocks[0]
        evidence=validate_blob(cache["SERIALIZEDNOTEDATA"],oa,clock)
        evidence["serialized_rounded_clock_max_delta_ms"]=rounded_delta
        if full_precision:
            evidence.update(full_precision_inverse_max_ms=mapper.max_inverse_error_ms,
                            full_precision_inverse_bound_ms=BLOB_CLOCK_MAX_MS)
        a,h,objects=oa,oh,original_objects
    if source_rows:
        evidence["row_clock_recovery"]="osu_cache_source_rows_source_clock_v1"
    if set(oa)!=set(a) or oh!=h:
        # The blob corroborates import rows, not the separately generated
        # playback rows. The latter require exact typed replay verification.
        evidence.update(serialized_geometry="source_rows_rounded_clock",
                        playback_geometry="rounded_rows_rounded_clock",
                        source_playback_head_row_difference=len(set(oa)-set(a)),
                        source_playback_hold_span_difference=sum(
                            oh.get(k)!=h.get(k) for k in set(oh)|set(h)))
    evidence.update(timing_evidence)
    if combo_holds:
        evidence["combo_flagged_hold_candidates"]=combo_holds
    if removed:
        evidence.update(object_recovery="osu_type132_native_omission_v1",
                        omitted_type132_count=len(removed),
                        omitted_type132_endpoints=[list(n) for n in removed],
                        imported_source_heads=len(imported))
    # Full quantization proof has already checked every head and tail
    # in native float row space. Record time differences without using
    # the old half-row gate, which assumes exact double arithmetic.
    heads=[];tails=[]
    for (c,ms,end),(cc,head,tail,_) in zip(sorted(notes),sorted(objects)):
        if c!=cc or (end is None)!=(tail is None) or (tail is not None and tail<=head):
            raise ValueError("cached endpoint inventory differs")
        heads.append({"column":c,"imported_ms":ms,"candidate_ms":head,"delta_ms":head-ms})
        if tail is not None:
            tails.append({"column":c,"imported_ms":end,"candidate_ms":tail,"delta_ms":tail-end})
    hd,td=endpoint_summary(heads),endpoint_summary(tails)
    if mapper.endpoints!=len(notes)+len(h):
        raise ValueError("cached float row proof incomplete")
    lift_rows={(c,r) for (c,_),r in h.items()} if lifts_enabled else set()
    native_holds={k:r-1 if lifts_enabled else r for k,r in h.items()}
    evidence.update(policy=POLICY,cache_step_id=cache["step_id"],cache_version=248,
                    cache_bpms_sha256=hashlib.sha256(cache["BPMS"].encode()).hexdigest(),
                    cache_song_offset=offset,source_sort_policies=policies,
                    bpm_segments=len(cached),native_lifts=lifts_enabled,
                    verified_endpoints=mapper.endpoints,max_float_error_rows=mapper.max_error,
                    max_round_distance_rows=mapper.max_round_distance,
                    float_error_bound_rows=0.5 if full_precision else MAX_FLOAT_ROW_ERROR,
                    original_heads_matching_cached=sum(k in a for k in oa),
                    source_heads=len(a),source_holds=len(h),note_translation_ms=0,
                    heads=hd,tails=td)
    return Geometry(a,sorted(notes,key=lambda n:(n[1],n[0])),set(),{},native_holds,
                    hd["max_abs_ms"],td.get("max_abs_ms",0),lift_rows,POLICY,
                    {},clock),evidence


def verify_cached_replay(timeline,geometry,evidence):
    if abs(timeline.header.song_offset-evidence["cache_song_offset"])>0.00000051:
        raise ValueError("cached timing header offset differs")
    clock,audit=verify_alternate_osu(timeline,geometry)
    return clock,dict(evidence,inventory={k:v for k,v in audit.items()
                      if k not in ("policy","reference_revision")})


class NativeForwardRowClock(FloatRowClock):
    """Native float32 elapsed-time candidate for diagnostic failed plays.

    This clock is independent of replay timestamps. Inverse placement must
    remain nearest-row in the *same* forward clock, and callers must prove
    the entire import inventory against ChartKey and serialized NoteInfo.
    """
    def __init__(self,bpms,offset=0.):
        super().__init__(bpms)
        self.offset=offset
        # This clock is constructed only for independently verified BPM-only
        # sources. Expose the same discontinuity interface as SSCWarpTiming
        # for hold-marker ownership; never assume these are empty for a
        # source with stops, delays, warps or fakes (rejected by its factory).
        self.stops = {}
        self.delays = {}
        self.warps = {}
        self.fakes = {}

    def relative_seconds(self,row):
        if row<0:
            raise ValueError("negative native float row")
        i=bisect_right(self.rows,row)-1
        return f32(self.floats[i]+f32(f32(f32(row-self.rows[i])/48)/self.bps[i]))

    def seconds(self,beat):
        return self.relative_seconds(round(beat*48))-self.offset

    def row(self,ms,_bpms,*,timing_segment=False):
        t=f32(f32(ms)/1000)
        if t<0:
            raise ValueError("negative osu relative timestamp")
        i=bisect_right(self.floats,t)-1
        beat=f32(f32(f32(self.rows[i])/48)+f32(f32(t-self.floats[i])*self.bps[i]))
        value=f32(beat*48)
        rounded=math.floor(abs(value)+.5)
        at=self.relative_seconds(rounded)
        delta=abs(at-t)
        neighbors=[self.relative_seconds(rounded+1)]
        if rounded:
            neighbors.append(self.relative_seconds(rounded-1))
        # Native float32 rounding permits a few ULPs at segment boundaries.
        # No relaxation of recorded replay or serialized clock checks.
        epsilon=max(.000001,abs(t)*2**-21)
        if not timing_segment and delta>min(abs(v-t) for v in neighbors)+epsilon:
            raise ValueError("native float forward inverse not nearest row")
        self.max_inverse_error_ms=max(self.max_inverse_error_ms,delta*1000)
        self.max_round_distance=max(self.max_round_distance,abs(rounded-value))
        self.endpoints+=1
        return rounded


def prepare_native_float_geometry(root,chart,*,source_rows=False):
    """Diagnostic-only OSU fallback, no inferred inputs or timing fit.

    Keep import and playback coordinate models distinct. Both must
    reproduce the native key, and the import clock must independently
    reproduce all cached NoteInfo masks and times. The failed-replay caller
    must still verify every observed typed reference, offset and marker.
    """
    if (chart.get("source_ambiguous") or chart.get("od_ambiguous") or
            chart.get("warnings") or chart.get("zero_duration_holds")):
        raise ValueError("native float fallback requires unambiguous clean source")
    kind,text,_,_=chart_source(chart)
    if kind!="original_osu":
        raise ValueError("native float fallback requires OSU")
    data=sections(text)
    for section,key,value in (("General","Mode","3"),("Difficulty","CircleSize","4")):
        fields=dict((k.strip(),v.strip()) for k,v in
                    (l.split(":",1) for l in data.get(section,[]) if ":" in l))
        if fields.get(key)!=value:
            raise ValueError("native float fallback requires 4K mania")
    cache=read_cache_row(root,chart)
    if cache["TIMINGDATAID"] is not None or any(cache[k] not in ("",None)
            for k in ("STOPS","DELAYS","WARPS","FAKES")):
        raise ValueError("native float fallback requires song BPM-only timing")
    cached=cache_bpms(cache["BPMS"])
    offset=float(cache["OFFSET"])
    if not math.isfinite(offset):
        raise ValueError("invalid native float cache offset")
    candidates={}
    for resolver in (lambda:extended_source_timing(text,cached,chart["path"]),
                     lambda:precision_source_timing(text,cached,chart["path"])):
        try:
            original,policies,timing_evidence=resolver()
        except ValueError:
            continue
        candidates.setdefault(tuple(original.items()),(original,policies,timing_evidence))
    if not candidates:
        raise ValueError("no independently corroborated native float source BPMs")
    accepted=[]
    failures=[]
    for original,policies,timing_evidence in candidates.values():
        try:
            imp=NativeForwardRowClock(original,offset)
            play=NativeForwardRowClock(cached,offset)
            oa,oh,raw,_=osu_objects(text,bpms_override=original,row_mapper=imp.row)
            a,h,notes,_=osu_objects(text,bpms_override=cached,row_mapper=play.row)
            imported=[tuple(n) for n in chart["notes"]]
            if sorted(raw)!=sorted(notes) or sorted(notes)!=sorted(imported):
                raise ValueError("native float raw object inventory differs")
            if abs(offset+f32(min(n[1] for n in notes)/1000))>0.00000051:
                raise ValueError("native float source offset differs from cache")
            modes=set(key_modes(oa,oh,original,chart["chart_key"]))&set(
                key_modes(a,h,cached,chart["chart_key"]))
            if not modes or (h and len(modes)!=1):
                raise ValueError("native float ChartKey or lift mode not corroborated")
            lifts_enabled=True in modes and bool(h)
            # Cache serialization must be independently reproduced by the
            # import model, not by matching a subset of replay events.
            evidence=validate_blob(cache["SERIALIZEDNOTEDATA"],oa,imp)
            if source_rows:
                a,h=oa,oh
            anchors={k:play.seconds(k[1]/48) for k in a}
            # Build a stable raw-object to typed-row pairing in each lane.
            # The full source endpoint inventory and ordering are preserved.
            by_lane=defaultdict(list)
            row_lanes=defaultdict(list)
            for n in notes:
                by_lane[n[0]].append(n)
            for c,row in anchors:
                row_lanes[c].append(row)
            hd,td=[],[]
            for c,objects in by_lane.items():
                rows=sorted(row_lanes[c])
                objects=sorted(objects,key=lambda n:n[1])
                if len(rows)!=len(objects):
                    raise ValueError("native float lane head count differs")
                for row,(_,start,end) in zip(rows,objects):
                    tail=h.get((c,row))
                    if (end is None)!=(tail is None):
                        raise ValueError("native float typed lane order differs")
                    head_ms=anchors[c,row]*1000
                    hd.append({"column":c,"imported_ms":start,"candidate_ms":head_ms,
                               "delta_ms":head_ms-start})
                    if tail is not None:
                        tail_ms=play.seconds(tail/48)*1000
                        td.append({"column":c,"imported_ms":end,"candidate_ms":tail_ms,
                                   "delta_ms":tail_ms-end})
            heads,tails=endpoint_summary(hd),endpoint_summary(td)
            if imp.endpoints!=len(notes)+len(oh) or play.endpoints!=len(notes)+len(h):
                raise ValueError("native float endpoint proof incomplete")
            lifts={(c,r) for (c,_),r in h.items()} if lifts_enabled else set()
            holds={k:r-1 if lifts_enabled else r for k,r in h.items()}
            evidence.update(timing_evidence,policy=POLICY,
                native_forward_policy="osu_native_forward_float32_diagnostic_v1",
                cache_song_offset=offset,cache_step_id=cache["step_id"],cache_version=248,
                source_sort_policies=policies,source_heads=len(a),source_holds=len(h),
                verified_endpoints=len(notes)+len(h),heads=heads,tails=tails,
                playback_rows="source" if source_rows else "cached",
                native_lifts=lifts_enabled,bpm_segments=len(cached),
                import_inverse_max_ms=imp.max_inverse_error_ms,
                playback_inverse_max_ms=play.max_inverse_error_ms)
            geo=Geometry(anchors,sorted(notes,key=lambda n:(n[1],n[0])),set(),{},holds,
                         heads["max_abs_ms"],tails.get("max_abs_ms",0),lifts,POLICY,{},play)
            accepted.append((geo,evidence))
        except (ValueError,TypeError,KeyError,ArithmeticError,IndexError) as exc:
            failures.append(str(exc))
    if not accepted:
        raise ValueError("native float source proof rejected: "+"; ".join(failures))
    first=accepted[0]
    if any(g.anchors!=first[0].anchors or g.holds!=first[0].holds or
           g.notes!=first[0].notes or g.lifts!=first[0].lifts for g,_ in accepted[1:]):
        raise ValueError("distinct native float source proofs")
    return first
