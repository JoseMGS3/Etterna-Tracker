"""Historical OSU row origin audit, not a native loader identity claim.

Only a complete, typed head inventory and a constant source row clock
can establish this candidate. Header song offset is used as recorded;
never estimate a continuous offset from input residuals.
"""
from dataclasses import replace
import math

from .replay_clock import clock_residuals
from .vendor.stepmania_timing import SSCWarpTiming


def clock_passes(clock):
    return (clock.get("anchors", 0) > 0
            and clock.get("unmatched_press_references") == 0
            and clock.get("global_corrected_max_abs_ms", float("inf")) <= 1)


def recover_historical_osu_origin(timeline, geometry):
    """Return a per-replay diagnostic geometry and evidence, or reject.

    Do not mutate chart, events, source file, or cached base geometry.
    The complete head inventory makes the integer translation unique:
    its smallest row must equal the smallest source row plus the shift.
    """
    clock = geometry.row_clock
    h = timeline.header
    if (clock is None or not clock.slopes or clock.stops or clock.delays
            or clock.warps or clock.fakes or geometry.mines or geometry.rolls):
        raise ValueError("historical origin requires simple osu timing")
    step = clock.slopes[0]
    if step <= 0 or any(abs(s - step) > 1e-12 for s in clock.slopes):
        raise ValueError("historical origin requires constant BPM")
    if not math.isfinite(h.song_offset) or not math.isfinite(h.rate) or h.rate <= 0:
        raise ValueError("invalid historical header")
    source = {key: 2 if key in geometry.holds else 1 for key in geometry.anchors}
    observed = {}
    press_keys, miss_keys = set(), set()

    def add(col, row, kind, subtype, keys):
        if (not 0 <= col < 4 or row < 0 or kind not in (1, 2)
                or (kind == 2 and subtype != 0)):
            raise ValueError("unsupported historical head reference")
        key = (col, row)
        if key in observed and observed[key] != kind:
            raise ValueError("historical reference type conflict")
        observed[key] = kind
        keys.add(key)

    for e in timeline.events:
        if e.is_press and e.nearest_row >= 0:
            add(e.column, e.nearest_row, e.note_type, e.note_subtype, press_keys)
    for m in timeline.markers:
        if m.kind == "miss":
            if (m.column, m.row) in miss_keys:
                raise ValueError("duplicate historical miss")
            add(m.column, m.row, m.note_type, m.note_subtype, miss_keys)
        elif m.kind != "hold_drop":
            raise ValueError("unsupported historical marker")
    if (not source or not press_keys or len(observed) != len(source)
            or press_keys.intersection(miss_keys)):
        raise ValueError("historical head inventory incomplete or contradictory")
    shift = min(r for _, r in observed) - min(r for _, r in source)
    if shift < 0:
        raise ValueError("negative historical row origin")
    if {(c, r + shift): t for (c, r), t in source.items()} != observed:
        raise ValueError("historical head inventory differs")
    historical = SSCWarpTiming(bpms=[(0, 60 / (48 * step))],
                               stops=[], delays=[], warps=[], offset=h.song_offset)
    anchors = {(c, r + shift): historical.seconds((r + shift) / 48)
               for c, r in source}
    # Translation is determined solely by header and row inventory.
    # Keep original osu sub-row geometry and durations rather than
    # replacing source objects by the native rounded rows.
    first_row = min(r for _, r in source)
    shift_ms = historical.seconds((first_row + shift) / 48) * 1000 - min(
        head for _, head, _ in geometry.notes)
    if not math.isfinite(shift_ms):
        raise ValueError("invalid historical origin translation")
    notes = [(c, head + shift_ms, None if tail is None else tail + shift_ms)
             for c, head, tail in geometry.notes]
    recovered = replace(
        geometry, anchors=anchors, notes=notes,
        holds={(c, r + shift): end + shift for (c, r), end in geometry.holds.items()},
        lifts={(c, r + shift) for c, r in geometry.lifts}, row_clock=historical,
        geometry_policy="osu_historical_origin_diagnostic")
    audit = clock_residuals(timeline, anchors, mine_rows=recovered.mines,
                            lift_rows=recovered.lifts)
    if not clock_passes(audit):
        raise ValueError("historical header clock diagnostic not passed")
    from .replay_geometry import validate_full_markers
    validate_full_markers(timeline, recovered)
    return recovered, audit, {
        "policy": "complete_typed_inventory_constant_bpm",
        "row_shift": shift, "note_translation_ms": shift_ms,
        "header_song_offset_seconds": h.song_offset,
        "source_heads": len(source), "unique_press_heads": len(press_keys),
        "unique_miss_heads": len(miss_keys), "uncovered_heads": 0,
        "row_interval_ms": step * 1000, "credit_eligible": False}
