"""Observe piecewise reference-clock offsets without modifying replay inputs.

A plateau is descriptive, not an independently recorded synchronization
history. Boundaries are bracketed by reference-bearing events, not invented
at a midpoint. No score, Dan credit, or simulated judgment is emitted.
"""
import math
from statistics import median


def summarize_reference_segments(refs, *, max_spread_ms=.1):
    """refs: ordered (event_index, song_seconds, row, column, residual_ms)."""
    if not math.isfinite(max_spread_ms) or max_spread_ms<=0:
        raise ValueError("invalid segment spread")
    segments=[]
    current=[]
    lo=hi=0.
    previous_index=-1
    def finish(items):
        values=[r[4] for r in items]
        a,b=items[0],items[-1]
        return {"first_event_index":a[0],"last_event_index":b[0],
                "first_song_seconds":a[1],"last_song_seconds":b[1],
                "references":len(items),"distinct_rows":len({r[2] for r in items}),
                "lanes":sorted({r[3] for r in items}),
                "median_residual_ms":median(values),
                "min_residual_ms":min(values),"max_residual_ms":max(values),
                "spread_ms":max(values)-min(values),
                "well_supported":len(items)>=8 and len({r[2] for r in items})>=4
                                  and len({r[3] for r in items})>=2}
    for record in refs:
        i,t,row,lane,value=record
        if i<=previous_index or not math.isfinite(t) or not math.isfinite(value):
            raise ValueError("invalid reference sequence")
        previous_index=i
        if current and max(hi,value)-min(lo,value)>max_spread_ms:
            segments.append(finish(current))
            current=[]
        if not current:
            lo=hi=value
        else:
            lo=min(lo,value);hi=max(hi,value)
        current.append(record)
    if current:
        segments.append(finish(current))
    if not segments:
        raise ValueError("no reference segments")
    transitions=[]
    for a,b in zip(segments,segments[1:]):
        transitions.append({"last_previous_reference_index":a["last_event_index"],
            "first_next_reference_index":b["first_event_index"],
            "last_previous_song_seconds":a["last_song_seconds"],
            "first_next_song_seconds":b["first_song_seconds"],
            "unreferenced_event_count":b["first_event_index"]-a["last_event_index"]-1,
            "delta_median_residual_ms":b["median_residual_ms"]-a["median_residual_ms"]})
    return {"policy":"piecewise_reference_clock_diagnostic_v1",
            "segment_spread_threshold_ms":max_spread_ms,"segments":segments,
            "transitions":transitions,"reference_count":sum(s["references"] for s in segments),
            "all_segments_well_supported":all(s["well_supported"] for s in segments),
            "historical_sync_confirmed":False,"timestamps_modified":0,
            "physical_input_simulated":False,"credit_eligible":False,"player_dan_credit":None}


def audit_clock_segments(timeline,geometry):
    from .replay_native_row_offset import _all_references_match
    if not _all_references_match(timeline,geometry,0):
        raise ValueError("segmented clock requires verified typed references")
    h=timeline.header
    refs=[]
    for i,e in enumerate(timeline.events):
        if e.nearest_row<0:
            continue
        expected=geometry.anchors.get((e.column,e.nearest_row))
        if expected is None:
            if geometry.row_clock is None:
                raise ValueError("missing source row clock")
            expected=geometry.row_clock.seconds(e.nearest_row/48)
        residual=(e.song_seconds-e.nearest_offset_seconds*h.rate+
                  h.global_offset*h.rate-expected)*1000
        refs.append((i,e.song_seconds,e.nearest_row,e.column,residual))
    return summarize_reference_segments(refs)


def load_failed_clock_source(root,play,chart):
    """Use the exact source, native inventory and all typed references.
    Only a failed static-clock recovery calls this reporting path.
    """
    from pathlib import Path
    from types import SimpleNamespace
    from .replay_events import load_input_timeline
    from .replay_geometry import full_geometry
    from .replay_historical_timing import read_score_v2
    from .replay_inventory import audit_inventory
    from .replay_native_row_offset import _source_note_type
    from .replay_quick_recovery import _check_source
    if not chart or chart.get("source_ambiguous") or chart.get("od_ambiguous"):
        raise ValueError("segmented clock source unresolved")
    _check_source(chart)
    paths=play.get("replay_paths",{})
    path=paths.get("InputDataCompressed") or paths.get("InputData")
    if not path:
        raise ValueError("InputData unavailable")
    path=Path(path).resolve(strict=True)
    if not path.is_relative_to(Path(root).resolve()/"Save"):
        raise ValueError("input outside Save")
    timeline=load_input_timeline(path,SimpleNamespace(**play),compressed=bool(paths.get("InputDataCompressed")))
    _,heads=audit_inventory(timeline,read_score_v2(root,timeline))
    geometry=full_geometry(chart)
    if any(_source_note_type(geometry,k) is None or
           _source_note_type(geometry,k)[0]!=typ for k,(_,typ) in heads.items()):
        raise ValueError("segmented clock V2 heads differ from source")
    return timeline,geometry,heads


def audit_failed_clock_segments(root,play,chart):
    timeline,geometry,heads=load_failed_clock_source(root,play,chart)
    evidence=audit_clock_segments(timeline,geometry)
    return dict(evidence,source_sha256=chart["file_sha256"],source_chart_key=chart["chart_key"],
                recorded_heads=len(heads),source_heads=len(geometry.notes),
                hold_marker_ownership_not_certified=True)
