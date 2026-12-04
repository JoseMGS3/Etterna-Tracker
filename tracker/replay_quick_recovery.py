"""Conservative diagnostic fallbacks after the existing full-pilot gates fail.

Do not modify raw inputs, the original source or cached geometry. No credit.
Native rules: NotesLoaderOSU and NoteDataUtil at Etterna revision
2d706147cc4bcf95a8ceb24dc4f4129be207f803.
"""
from collections import Counter
from dataclasses import replace
from pathlib import Path
import hashlib
import math

from .dan import chart_source
from .replay_cached_timing import read_cache_row, cache_bpms, validate_blob, coalesce
from .replay_geometry import Geometry, full_geometry, osu_objects, simfile_objects, compare_geometry
from .replay_historical_timing import (
    _chart_key, _all_event_clock, verify_v2_inventory, read_score_v2)
from .replay_native_row_offset import _all_references_match
from .replay_geometry import validate_full_markers
from .replay_clock import clock_residuals, sm_timing_clock
from .replay_origin import clock_passes
from .replay_msvc_sort import MSVC_POLICY
from .replay_osu_clock import osu_bpms, sections, f32, native_stoi
from .vendor import chart_loader as loader
from .vendor.stepmania_timing import SSCWarpTiming, note_row


def _finish(timeline, geometry, bpms, v2_text, *, lifts=False):
    if _chart_key(geometry,bpms,lifts=lifts)!=timeline.header.chart_key:
        raise ValueError("quick recovery ChartKey differs")
    if not _all_references_match(timeline,geometry,0):
        raise ValueError("quick recovery typed references differ")
    v2=verify_v2_inventory(timeline,geometry,v2_text)
    clock=clock_residuals(timeline,geometry.anchors,mine_rows=geometry.mines,
                          lift_rows=geometry.lifts)
    if not clock_passes(clock):
        raise ValueError("quick recovery press clock not passed")
    all_clock=_all_event_clock(timeline,geometry)
    diag={}
    validate_full_markers(timeline,geometry,diagnostics=diag)
    return clock,{"chart_key":timeline.header.chart_key,"v2":v2,
        "all_event_clock":all_clock,"hold_associations":diag.get("hold_marker_associations",[]),
        "credit_eligible":False}


def _check_source(chart):
    if chart.get("source_ambiguous") or chart.get("od_ambiguous"):
        raise ValueError("quick recovery source is ambiguous")
    path=Path(chart["path"])
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=chart["file_sha256"]:
        raise ValueError("quick recovery source changed")
    return raw


def recover_constant_osu(root,timeline,chart,v2_text):
    """Source red BPM, native cache blob and historical header corroborate
    a translated constant-BPM chart. No BPM or time fitting.
    """
    if chart["format"]!="osu" or chart.get("warnings") or chart.get("zero_duration_holds"):
        raise ValueError("constant OSU requires clean source")
    raw=_check_source(chart)
    text=raw.decode("utf-8-sig")
    data=sections(text)
    for sec,key,val in (("General","Mode","3"),("Difficulty","CircleSize","4")):
        fields=dict((k.strip(),v.strip()) for k,v in
                    (l.split(":",1) for l in data.get(sec,[]) if ":" in l))
        if fields.get(key)!=val:
            raise ValueError("constant OSU requires 4K mania")
    cache=read_cache_row(root,chart)
    if cache["TIMINGDATAID"] is not None or any(cache[k] not in ("",None)
             for k in ("STOPS","DELAYS","WARPS","FAKES")):
        raise ValueError("constant OSU requires BPM-only native cache")
    bpms=cache_bpms(cache["BPMS"])
    if set(bpms)!={0}:
        raise ValueError("constant OSU requires a single cached BPM")
    red=set()
    for line in data.get("TimingPoints",[]):
        fields=line.split(",")
        length=f32(float(fields[1]))
        if length>0:
            red.add(f32(60000/length))
    if len(red)!=1 or abs(next(iter(red))-bpms[0])>.000501:
        raise ValueError("constant OSU BPM not independently corroborated")
    # Reconstruct source rows independently, not from replay row timestamps.
    clocks=[]
    quant={}
    anchors,holds,notes,objects=osu_objects(text,bpms_override=bpms,
                       clock_out=clocks,quantization=quant)
    if Counter(tuple(n) for n in chart["notes"])!=Counter(notes):
        raise ValueError("constant OSU source endpoints differ from import")
    if abs(float(cache["OFFSET"])+clocks[0].seconds(0))>.00000051:
        raise ValueError("constant OSU cache origin differs from source")
    blob=validate_blob(cache["SERIALIZEDNOTEDATA"],anchors,clocks[0])
    # The full typed inventory must determine one translation: minimum
    # playable row equals minimum press-or-X row. Reject partial evidence.
    observed={ (e.column,e.nearest_row) for e in timeline.events
               if e.is_press and e.nearest_row>=0}
    observed.update((m.column,m.row) for m in timeline.markers if m.kind=="miss")
    if not observed:
        raise ValueError("constant OSU missing input inventory")
    delta=min(r for c,r in observed)-min(r for c,r in anchors)
    if delta<=0 or {(c,r+delta) for c,r in anchors}!=observed:
        raise ValueError("constant OSU translated row inventory differs")
    clock=SSCWarpTiming(bpms=[(0,bpms[0])],stops=[],delays=[],warps=[],
                       offset=timeline.header.song_offset)
    # Preserve raw OSU subrow timing and durations, translate the entire
    # source by the independently reconstructed first-note clock.
    shift=clock.seconds(delta/48)*1000-min(n[1] for n in notes)
    if not math.isfinite(shift):
        raise ValueError("constant OSU invalid note translation")
    new_notes=sorted([(c,h+shift,None if t is None else t+shift)
                      for c,h,t in notes],key=lambda n:(n[1],n[0]))
    new_anchors={(c,r+delta):clock.seconds((r+delta)/48) for c,r in anchors}
    new_holds={(c,r+delta):t+delta for (c,r),t in holds.items()}
    # Every original endpoint is independently quantized. Source timestamps
    # may be off-row; only accept the already established local-row bound.
    hd,td=compare_geometry(notes,objects,osu_quantization=quant)
    geo=Geometry(new_anchors,new_notes,set(),{},new_holds,hd,td,set(),
                 "osu_cached_constant_historical_v1",quant,clock)
    audit,proof=_finish(timeline,geo,bpms,v2_text)
    proof.update(policy="osu_cached_constant_historical_v1",offset_rows=delta,
                 note_translation_ms=shift,cache_song_offset=float(cache["OFFSET"]),
                 header_song_offset=timeline.header.song_offset,
                 bpm=bpms[0],cache_blob=blob)
    return geo,audit,proof


def recover_osu_typed_source(timeline,chart,v2_text,*,sort_policy):
    """Existing source geometry plus full V2/ChartKey proof, including
    generated-lift identity if uniquely corroborated. No lift judgments
    synthesized; inputs referencing lifts are unsupported by this fallback.
    """
    raw=_check_source(chart)
    if chart["format"]!="osu":
        raise ValueError("typed OSU requires OSU source")
    geo=full_geometry(chart,sort_policy=sort_policy)
    bpms=osu_bpms(sections(raw.decode("utf-8-sig"))["TimingPoints"],sort_policy=sort_policy)
    modes=[l for l in (False,True) if _chart_key(geo,bpms,lifts=l)==timeline.header.chart_key]
    if not modes or (geo.holds and len(modes)!=1):
        raise ValueError("typed OSU native lift identity unresolved")
    lifts=bool(geo.holds) and True in modes
    if abs(timeline.header.song_offset+geo.row_clock.seconds(0))>.00000051:
        raise ValueError("typed OSU header origin differs")
    if lifts:
        geo=replace(geo,holds={k:r-1 for k,r in geo.holds.items()})
    else:
        geo=replace(geo,lifts=set())
    geo=replace(geo,geometry_policy="osu_typed_source_v2_v1")
    audit,proof=_finish(timeline,geo,bpms,v2_text,lifts=lifts)
    proof.update(policy="osu_typed_source_v2_v1",sort_policy=sort_policy,native_lifts=lifts)
    return geo,audit,proof


def resolve_diagnostic_sources(root,timeline,candidates,play,diagnostics):
    """Run only after the ordinary resolver fails. Try all known sources;
    do not rank by accuracy or residual. If successful geometries differ,
    leave pending. Recorded pack distinguishes otherwise equivalent copies.
    """
    v2=read_score_v2(root,timeline)
    viable=[]
    evidence=[]
    seen=set()
    for c in candidates:
        key=c["file_sha256"],c["chart_index"]
        if key in seen:
            continue
        seen.add(key)
        chart=dict(c,variants=[],source_ambiguous=False,od_ambiguous=False)
        if chart["format"]!="osu":
            evidence.append({"file_sha256":key[0],"failure":"non-OSU candidate not promoted"})
            continue
        methods=(("stable",lambda:recover_osu_typed_source(timeline,chart,v2,sort_policy="stable")),
                 (MSVC_POLICY,lambda:recover_osu_typed_source(timeline,chart,v2,sort_policy=MSVC_POLICY)),
                 ("constant_cache",lambda:recover_constant_osu(root,timeline,chart,v2)))
        for policy,run in methods:
            try:
                geo,audit,proof=run()
            except (OSError,ValueError,TypeError,KeyError,ArithmeticError) as exc:
                evidence.append({"file_sha256":key[0],"policy":policy,"failure":str(exc)})
            else:
                viable.append((chart,geo,audit,proof))
                evidence.append({"file_sha256":key[0],"policy":policy,"passed":True})
    # Only after all earlier methods fail. Never add new competing
    # geometry to an existing successful source resolution.
    if not viable:
        from .replay_cache_inventory import recover_cache_inventory
        for c in candidates:
            chart=dict(c,variants=[],source_ambiguous=False,od_ambiguous=False)
            key=chart["file_sha256"],chart["chart_index"]
            if chart["format"]!="osu":
                continue
            try:
                geo,audit,proof=recover_cache_inventory(root,timeline,chart,v2)
            except (OSError,ValueError,TypeError,KeyError,ArithmeticError,IndexError) as exc:
                evidence.append({"file_sha256":key[0],"policy":"cache_v2_inventory","failure":str(exc)})
            else:
                viable.append((chart,geo,audit,proof))
                evidence.append({"file_sha256":key[0],"policy":"cache_v2_inventory","passed":True})
    diagnostics["diagnostic_source_trials"]=evidence
    if not viable:
        raise ValueError("no fully corroborated diagnostic source")
    first=viable[0]
    # Equivalent judgment geometry is compared explicitly, not just key.
    def identity(item):
        c,g,_,_=item
        return (g.anchors,g.holds,g.rolls,g.mines,g.lifts,g.notes,c.get("original_od"))
    if any(identity(v)!=identity(first) for v in viable[1:]):
        raise ValueError("distinct diagnostic source geometries remain")
    pack=play.get("pack")
    if not pack:
        raise ValueError("recorded pack unavailable")
    matching=[v for v in viable if pack.casefold() in
              [p.casefold() for p in Path(v[0]["path"]).parts]]
    if not matching or len({v[0]["file_sha256"] for v in matching})!=1:
        raise ValueError("diagnostic source not unique within recorded pack")
    chart,geo,audit,proof=matching[0]
    diagnostics["diagnostic_source_recovery"]=dict(proof,recorded_pack=pack,
                                  source_sha256=chart["file_sha256"])
    return chart,geo,audit


def recover_orphan_sm_tails(timeline,chart,v2_text):
    """Native NoteDataUtil ignores a tail with no preceding hold.
    No other malformed symbol, overlapping head or unclosed hold allowed.
    """
    if chart["format"]!="sm" or not chart.get("warnings") or chart.get("zero_duration_holds"):
        raise ValueError("orphan-tail recovery requires warned SM source")
    _check_source(chart)
    path=Path(chart["path"])
    data=loader.load_chart_file(path)
    selected=[c for c in data["charts"] if c["index"]==chart["chart_index"]]
    if len(selected)!=1:
        raise ValueError("orphan-tail chart index unresolved")
    clock=sm_timing_clock(data,selected[0])
    if clock.stops or clock.delays or clock.warps or clock.fakes:
        raise ValueError("orphan-tail timing unsupported")
    raw=data.get("xdc1_sm_timing") or data
    bpms={note_row(b):f32(v) for b,v in raw["bpms"]}
    if not bpms or min(bpms)!=0 or any(v<=0 for v in bpms.values()):
        raise ValueError("orphan-tail BPM unsupported")
    active=set()
    rows=[]
    removed=[]
    for beat,symbols in loader._parse_sm_rows(selected[0]["note_data"]):
        if len(symbols)!=4 or any(c not in "0123" for c in symbols):
            raise ValueError("orphan-tail source symbol unsupported")
        row=list(symbols)
        for c,s in enumerate(row):
            if s=="2":
                if c in active:
                    raise ValueError("orphan-tail overlapping hold")
                active.add(c)
            elif s=="1" and c in active:
                raise ValueError("orphan-tail overlapping tap")
            elif s=="3":
                if c not in active:
                    removed.append((c,note_row(beat)))
                    row[c]="0"
                else:
                    active.remove(c)
        rows.append((beat,"".join(row)))
    if active or not removed:
        raise ValueError("orphan-tail source does not meet policy")
    anchors,mines,rolls,holds,objects,lifts=simfile_objects(rows,clock)
    imported=chart["notes"]
    hd,td=compare_geometry(imported,objects)
    notes=sorted([(c,h,t) for c,h,t,_ in objects],key=lambda n:(n[1],n[0]))
    geo=Geometry(anchors,notes,mines,rolls,holds,hd,td,lifts,
                 "sm_native_orphan_tail_v1",{},clock)
    audit,proof=_finish(timeline,geo,bpms,v2_text)
    proof.update(policy="sm_native_orphan_tail_v1",ignored_orphan_tails=removed)
    return geo,audit,proof


def recover_zero_duration_osu(root,timeline,chart,v2_text):
    """Exact zero-duration OSU holds become taps in NotesLoaderOSU.
    Require independent original-precision import and rounded playback
    clocks. Every native cache mask/time is proven by the former; every
    typed replay row and clock by the latter. Do not fit endpoints.
    """
    count=chart.get("zero_duration_holds",0)
    if chart["format"]!="osu" or not count or not chart.get("warnings"):
        raise ValueError("zero-hold recovery requires normalized OSU source")
    raw=_check_source(chart)
    text=raw.decode("utf-8-sig")
    data=sections(text)
    cache=read_cache_row(root,chart)
    if cache["TIMINGDATAID"] is not None or any(cache[k] not in ("",None)
               for k in ("STOPS","DELAYS","WARPS","FAKES")):
        raise ValueError("zero-hold native cache not BPM-only")
    rounded=cache_bpms(cache["BPMS"])
    red_lines=[line for line in data["TimingPoints"] if float(line.split(",")[1])>0]
    original=coalesce(osu_bpms(red_lines))
    if original.keys()!=rounded.keys() or any(
            abs(f32(f32(b/60)*60)-rounded[r])>.000500001 for r,b in original.items()):
        raise ValueError("zero-hold BPM sequence not corroborated")
    removed=[]
    kept=[]
    for line in data["HitObjects"]:
        fields=line.split(",")
        if native_stoi(fields[3])==128:
            head,tail=native_stoi(fields[2]),native_stoi(fields[5])
            if tail<head:
                raise ValueError("negative OSU hold duration")
            if tail==head:
                removed.append((native_stoi(fields[0])//128,head))
                fields[3]="1"
                line=",".join(fields)
        kept.append(line)
    if len(removed)!=count or len(set(removed))!=count:
        raise ValueError("zero-hold warning inventory differs")
    clean=text.split("[HitObjects]",1)[0]+"[HitObjects]\n"+"\n".join(kept)
    clocks=[]
    oa,oh,raw_notes,original_objects=osu_objects(clean,bpms_override=original,clock_out=clocks)
    qc={}
    ca,ch,notes,objects=osu_objects(clean,bpms_override=rounded,clock_out=clocks,quantization=qc)
    if Counter(tuple(n) for n in chart["notes"])!=Counter(notes) or Counter(raw_notes)!=Counter(notes):
        raise ValueError("zero-hold normalized endpoint inventory differs")
    if abs(float(cache["OFFSET"])+clocks[0].seconds(0))>.00000051 or abs(
            timeline.header.song_offset+clocks[1].seconds(0))>.00000051:
        raise ValueError("zero-hold origin mismatch")
    # Prove cache import rows using the original-precision mapper and
    # serialized (rounded) clock, as in the existing cache proof.
    blob=validate_blob(cache["SERIALIZEDNOTEDATA"],oa,clocks[1])
    og=Geometry(oa,raw_notes,set(),{},oh,0,0,set(),row_clock=clocks[0])
    if _chart_key(og,original)!=timeline.header.chart_key:
        raise ValueError("zero-hold import ChartKey differs")
    hd,td=compare_geometry(notes,objects,osu_quantization=qc)
    geo=Geometry(ca,sorted(notes,key=lambda n:(n[1],n[0])),set(),{},ch,hd,td,set(),
                 "osu_zero_hold_dual_clock_v1",qc,clocks[1])
    audit,proof=_finish(timeline,geo,rounded,v2_text)
    proof.update(policy="osu_zero_hold_dual_clock_v1",converted_zero_holds=removed,
                 cache_blob=blob,original_bpm_segments=sorted(original.items()),
                 playback_bpm_segments=sorted(rounded.items()),
                 source_playback_head_row_difference=len(set(oa)-set(ca)))
    return geo,audit,proof
