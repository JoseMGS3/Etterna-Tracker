"""Diagnostic-only simulation of a physically observed prefix of a failed play."""
from dataclasses import replace
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
import math

from .dan import classify_one, supported_rate
from .replay_clock import clock_residuals, invalid_score_modifiers
from .replay_events import load_input_timeline, inspect_timeline, canonicalize_cross_lane_order
from .replay_geometry import full_geometry, validate_full_markers
from .replay_historical_timing import read_score_v2
from .replay_inventory import audit_inventory
from .replay_native_row_offset import _all_references_match, _source_note_type
from .replay_judge import prepare_request
from .vibro import interpret_vibro


def observed_prefix(timeline, geometry, heads):
    """Pair chart heads by lane and choose only complete, observed components.

    All chart objects remain in the judge request, including future objects.
    Only the specified note indices contribute to reported partial accuracy.
    Never manufacture a release for a failed play that ended with keys held.
    """
    if geometry.rolls:
        raise ValueError("partial roll semantics not verified")
    if not _all_references_match(timeline,geometry,0):
        raise ValueError("partial replay typed references differ")
    validate_full_markers(timeline,geometry)
    if any(_source_note_type(geometry,k) is None or
           _source_note_type(geometry,k)[0]!=typ for k,(_,typ) in heads.items()):
        raise ValueError("recorded failed heads differ from source")
    diag=inspect_timeline(timeline,4)
    if diag["backwards_events"]:
        timeline=canonicalize_cross_lane_order(timeline)
        diag=inspect_timeline(timeline,4)
    if any(diag[k] for k in ("duplicate_presses","orphan_releases",
                             "outside_columns","outside_marker_columns")):
        raise ValueError("partial input state inconsistent")
    down=set()
    neutral=0
    for i,e in enumerate(timeline.events,1):
        if e.is_press:
            down.add(e.column)
        else:
            down.remove(e.column)
        if not down:
            neutral=i
    if not neutral:
        raise ValueError("no recorded neutral input boundary")
    prefix=replace(timeline,events=timeline.events[:neutral])
    h=timeline.header
    observed_end=(prefix.events[-1].song_seconds+h.global_offset*h.rate)*1000
    # One second in the slower of chart and play time is deliberately
    # conservative. The worker separately verifies its actual judge windows.
    guard=1000*max(1.,h.rate,1./h.rate)
    lanes=defaultdict(list)
    rows=defaultdict(list)
    for i,(c,start,end) in enumerate(geometry.notes):
        lanes[c].append((start,i))
    for (c,row),seconds in geometry.anchors.items():
        rows[c].append((seconds*1000,row))
    indices={}
    for c in set(lanes)|set(rows):
        notes=sorted(lanes[c])
        anchors=sorted(rows[c])
        if len(notes)!=len(anchors):
            raise ValueError("partial lane head counts differ")
        for (start,i),(ms,row) in zip(notes,anchors):
            if not math.isfinite(start-ms) or abs(start-ms)>1.000001:
                raise ValueError("partial source head pairing exceeds 1ms")
            indices[i]=(c,row)
    # A missing earlier recorded head is not assumed to be a miss. End the
    # selected prefix at the first such head or the observation boundary.
    boundary=observed_end-guard
    unrecorded=[geometry.notes[i][1] for i,k in indices.items() if k not in heads]
    if unrecorded:
        boundary=min(boundary,min(unrecorded))
    # Do not split chords or include an unfinished hold. Repeatedly move the
    # boundary before any hold crossing it until every included note ended.
    while True:
        crossing=[start for _,start,end in geometry.notes
                  if start<boundary and end is not None and end>=boundary]
        if not crossing:
            break
        boundary=min(crossing)
    selected=[i for i,(_,start,end) in enumerate(geometry.notes)
              if start<boundary and indices[i] in heads
              and (end is None or end<boundary)]
    if not selected:
        raise ValueError("no fully observed failed-play prefix")
    if len(selected)==len(geometry.notes):
        # A failed play can have all heads recorded, but this path is still
        # diagnostic and must not present a full-attempt Dan.
        complete=True
    else:
        complete=False
    return prefix,selected,{"policy":"failed_observed_prefix_v1",
                            "observed_end_ms":observed_end,"guard_ms":guard,
                            "prefix_boundary_ms":boundary,
                            "recorded_events_used":neutral,
                            "unreleased_suffix_events":len(timeline.events)-neutral,
                            "selected_heads":len(selected),"source_heads":len(geometry.notes),
                            "all_source_heads_selected":complete}


def simulate_failed(root,play,chart,candidates,engine,judge):
    from .replay_rice_pilot import geometry_modifiers
    if not supported_rate(play["rate"]):
        raise ValueError("failed play rate unsupported")
    path=play["replay_paths"].get("InputDataCompressed")
    compressed=bool(path)
    path=path or play["replay_paths"].get("InputData")
    if not path:
        raise ValueError("InputData unavailable")
    path=Path(path).resolve(strict=True)
    if not path.is_relative_to(Path(root).resolve()/"Save"):
        raise ValueError("input outside Save")
    t=load_input_timeline(path,SimpleNamespace(**play),compressed=compressed)
    if invalid_score_modifiers(play.get("modifiers"),t.header.modifiers) or geometry_modifiers(play.get("modifiers"),t.header.modifiers):
        raise ValueError("failed play geometry modifier unsupported")
    inventory,heads=audit_inventory(t,read_score_v2(root,t))
    resolution={}
    if not chart or chart.get("source_ambiguous") or chart.get("od_ambiguous"):
        if not candidates or any(c.get("stale_cache_alias_paths") for c in candidates):
            raise ValueError("failed play source unresolved")
        from .replay_recovery import prepare_candidates,resolve_candidates
        chart,geometry=resolve_candidates(prepare_candidates(candidates),t,resolution,play=play)
    else:
        geometry=full_geometry(chart)
    if chart.get("chart_key")!=t.header.chart_key:
        raise ValueError("failed play source key differs")
    prefix,indices,proof=observed_prefix(t,geometry,heads)
    clock=clock_residuals(prefix,geometry.anchors,mine_rows=geometry.mines,lift_rows=geometry.lifts)
    verdict=classify_one(chart,{play["rate"]},engine)
    row=verdict["rate_verdicts"].get(format(play["rate"],".15g"))
    if (verdict["od_source"].startswith("fallback") or not row or
        row.get("category") not in ("rice","ln","hybrid") or
        interpret_vibro(row)["vibro_display_status"]!="clean"):
        raise ValueError("failed play category/OD unresolved")
    request=prepare_request(prefix,geometry.notes,verdict["reference_od"],clock,
                            chart_category=row["category"],profile_modifiers=play.get("modifiers"))
    request["partial_note_indices"]=indices
    simulation=judge.judge(request)
    return dict(proof,source_resolution=resolution,file_sha256=chart["file_sha256"],
                chart_category=row["category"],od=verdict["reference_od"],
                simulation=simulation,full_attempt=False,credit_eligible=False,
                player_dan_credit=None,theoretical_dan_credit=None)
