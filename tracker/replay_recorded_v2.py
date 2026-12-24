"""Recorded V2 judgment evidence for nonmonotonic or prematurely ended input.

This is not a physical-input replay simulation. Never synthesize a release,
move a timestamp, assign an unplayed note a miss, or award Dan credit.
"""
from collections import Counter, defaultdict
import math
import hashlib
from .replay_events import inspect_timeline
from .replay_historical_timing import _chart_key, _all_event_clock
from .replay_native_row_offset import _all_references_match
from .replay_geometry import validate_full_markers
from .replay_quick_recovery import _check_source
from .replay_osu_clock import f32


def audit_recorded_v2(timeline, geometry, chart, v2_text, *, diagnostic_marker=False):
    """Require full source identity and independent V2 hit/miss evidence.

    For a partial attempt, require a complete row-prefix, strictly future
    unrecorded heads, no unfinished hold, and only unreleased tap keys.
    Release references to future heads can exist without a judgment.
    """
    _check_source(chart)
    if chart.get("warnings") or chart.get("zero_duration_holds"):
        raise ValueError("recorded V2 requires clean source")
    clock=geometry.row_clock
    if (clock is None or geometry.mines or geometry.rolls or
            clock.stops or clock.delays or clock.warps or clock.fakes):
        raise ValueError("recorded V2 requires simple tap/hold timing")
    bpms={r:f32(60/(48*s)) for r,s in zip(clock.rows,clock.slopes) if s>0}
    if _chart_key(geometry,bpms)!=timeline.header.chart_key:
        raise ValueError("recorded V2 source ChartKey differs")
    if not _all_references_match(timeline,geometry,0):
        raise ValueError("recorded V2 typed references differ")
    clock_proof=_all_event_clock(timeline,geometry)
    diag={}
    try:
        validate_full_markers(timeline,geometry,diagnostics=diag)
    except ValueError as exc:
        if not diagnostic_marker or str(exc)!="hold drop marker ownership unresolved":
            raise
        # The diagnostic caller independently checks the single H record.
        # All other markers were validated before H association. The original
        # H must still match V2 exactly and never becomes a judgment.
    else:
        if diagnostic_marker:
            raise ValueError("expected unresolved hold marker")
    source={k:2 if k in geometry.holds else 1 for k in geometry.anchors}
    if not source:
        raise ValueError("recorded V2 empty source")
    v2={}
    v2_h=Counter()
    for line in v2_text.splitlines():
        a=line.split()
        if a and a[0]=="H":
            if len(a) not in (3,4):
                raise ValueError("invalid recorded V2 hold marker")
            v2_h[int(a[2]),int(a[1]),int(a[3]) if len(a)==4 else 0]+=1
            continue
        if len(a) not in (3,4):
            raise ValueError("invalid recorded V2 judgment")
        row,offset,col=int(a[0]),float(a[1]),int(a[2])
        kind=int(a[3]) if len(a)==4 else 1
        k=col,row
        if k in v2 or source.get(k)!=kind or not math.isfinite(offset):
            raise ValueError("recorded V2 head differs from source")
        v2[k]=offset
    if not v2:
        raise ValueError("recorded V2 empty inventory")
    h=timeline.header
    events=timeline.events
    if not events or not 0.4<h.rate<2.5:
        raise ValueError("recorded V2 unsupported rate or empty input")
    state=inspect_timeline(timeline,4)
    if any(state[k] for k in ("duplicate_presses","orphan_releases",
                              "outside_columns","outside_marker_columns")):
        raise ValueError("recorded V2 file-order transitions invalid")
    presses=defaultdict(list)
    for e in events:
        if e.is_press and e.nearest_row>=0:
            presses[e.column,e.nearest_row].append(e)
    misses=Counter((m.column,m.row) for m in timeline.markers if m.kind=="miss")
    input_h=Counter((m.column,m.row,m.note_subtype) for m in timeline.markers
                    if m.kind=="hold_drop")
    if (input_h!=v2_h or any(n!=1 for n in misses.values()) or
            {k for k,o in v2.items() if o==1.0}!=set(misses) or
            set(presses)|set(misses)!=set(v2)):
        raise ValueError("recorded V2 hit/miss/H inventory differs")
    # Map each source head to the original simulation timestamp. OSU
    # timestamps can be sub-row, so never treat native row offset alone as
    # the offset relative to the original OSU object.
    rows=defaultdict(list)
    notes=defaultdict(list)
    for c,r in source:rows[c].append(r)
    for c,ms,tail in geometry.notes:notes[c].append((ms,tail))
    raw={}
    for c in range(4):
        rr=sorted(rows[c])
        nn=sorted(notes[c])
        if len(rr)!=len(nn):
            raise ValueError("recorded V2 source timestamp count differs")
        for r,(ms,tail) in zip(rr,nn):
            if source[c,r]!=(2 if tail is not None else 1):
                raise ValueError("recorded V2 source timestamp type differs")
            raw[c,r]=(ms,tail)
    # Require unique observed hit time, not a guessed press from the offset.
    hit_times={}
    for k,o in v2.items():
        if o==1.0:
            continue
        candidates={e.song_seconds for e in presses[k]
                    if abs(e.nearest_offset_seconds-o)<=.000002}
        if len(candidates)!=1:
            raise ValueError("recorded V2 hit not uniquely corroborated")
        hit_times[k]=next(iter(candidates))
    unrecorded=set(source)-set(v2)
    cutoff=max(e.song_seconds+h.global_offset*h.rate for e in events)
    partial=bool(unrecorded)
    if partial:
        last_row=max(r for c,r in v2)
        if ({k for k in source if k[1]<=last_row}!=set(v2) or
                state["backwards_events"] or not state["held_at_end"] or
                any(geometry.anchors[k]<=cutoff for k in unrecorded) or
                any(clock.seconds(t/48)>cutoff for k,t in geometry.holds.items()
                    if k in v2)):
            raise ValueError("recorded V2 partial prefix not proven")
        for c in state["held_at_end"]:
            e=next(e for e in reversed(events) if e.column==c)
            if not e.is_press or source.get((c,e.nearest_row))!=1:
                raise ValueError("recorded V2 open key is not a tap")
        mode="recorded_partial_prefix_v1"
    else:
        if (state["backwards_events"]!=1 and not diagnostic_marker) or state["held_at_end"]:
            raise ValueError("recorded V2 unsupported full input anomaly")
        mode="detached_marker_inventory_v1" if diagnostic_marker else "recorded_full_judgment_inventory_v1"
    tap_offsets=[]
    tap_misses=0
    for k,o in v2.items():
        if source[k]!=1:continue
        if o==1.0:tap_misses+=1
        else:tap_offsets.append((hit_times[k]+h.global_offset*h.rate)*1000-raw[k][0])
    if any(not math.isfinite(o) for o in tap_offsets):
        raise ValueError("recorded V2 invalid tap offset")
    result={"policy":mode,"source_chart_key":timeline.header.chart_key,
            "source_sha256":chart["file_sha256"],
            "v2_sha256":hashlib.sha256(v2_text.encode("utf-8")).hexdigest(),
            "source_heads":len(source),"recorded_heads":len(v2),
            "unrecorded_heads":len(unrecorded),
            "recorded_hits":len(hit_times),"recorded_misses":len(misses),
            "recorded_hold_heads":sum(source[k]==2 for k in v2),
            "recorded_hold_markers":sum(input_h.values()),
            "all_event_clock":clock_proof,"input_diagnostic":state,
            "last_observed_corrected_song_seconds":cutoff,
            "first_unrecorded_head_seconds":min((geometry.anchors[k] for k in unrecorded),default=None),
            "future_release_references":sum(not e.is_press and
                        (e.column,e.nearest_row) in unrecorded for e in events),
            "physical_input_simulated":False,"credit_eligible":False,
            "unrecorded_heads_counted_as_misses":False}
    return result,tap_offsets,tap_misses


def fixed_tap_estimate(offsets, misses, od, rate):
    """Fixed native hit assignments, classic stable tap windows only.

    Formula from pinned Mania Hub ed96e5341fa5d73d13dbccbb2556c1aedee14a68:
    getManiaReplayHitWindows, getStableHeadJudgmentForOffset, calculateReplayAccuracy.
    Not a free reassignment of physical inputs, nor a hold judgment.
    """
    if not (0<=od<=10 and 0.4<rate<2.5) or misses<0:
        raise ValueError("recorded V2 invalid OD/rate")
    windows=[math.floor((v+3*(10-od) if i else v)*rate)+.5
             for i,v in enumerate((16,34,67,97,121,158))]
    counts=[0,0,0,0,0,0,misses]
    for offset in offsets:
        if not math.isfinite(offset):
            raise ValueError("nonfinite recorded tap offset")
        o=math.floor(offset+.5) # JavaScript Math.round
        if o>=math.floor(windows[3]):
            judgment=6
        else:
            judgment=next((i+1 for i,w in enumerate(windows) if abs(o)<=w),6)
        counts[judgment]+=1
    total=sum(counts)
    if not total:
        raise ValueError("empty recorded tap estimate")
    return {"policy":"fixed_recorded_tap_assignments_stable_v1",
            "counts":counts,"tap_judgments":total,"od":od,"rate":rate,
            "accuracy_v1_percent":sum(c*w for c,w in zip(counts,(0,300,300,200,100,50,0)))/(300*total)*100,
            "accuracy_v2_percent":sum(c*w for c,w in zip(counts,(0,305,300,200,100,50,0)))/(305*total)*100,
            "holds_excluded":True,"physical_input_simulated":False,"credit_eligible":False}
