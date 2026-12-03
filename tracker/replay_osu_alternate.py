"""Validate one deterministic alternative, never fit timestamps to scores."""
from .replay_clock import clock_residuals
from .replay_geometry import validate_full_markers
from .replay_origin import clock_passes
from .replay_msvc_sort import MSVC_REFERENCE, MSVC_POLICY


def verify_alternate_osu(timeline, geometry):
    # Exact complete typed inventory is deliberately stricter than the
    # ordinary gate. No inferred rows, offset adjustment or score search.
    source = {key: 2 if key in geometry.holds else 1 for key in geometry.anchors}
    press, misses = {}, {}
    if not source or not geometry.notes:
        raise ValueError("alternate osu source empty")
    if abs(timeline.header.song_offset * 1000 + min(n[1] for n in geometry.notes)) > 1:
        raise ValueError("alternate osu header song offset differs")
    for event in timeline.events:
        if not event.is_press or event.nearest_row < 0:
            continue
        key = event.column, event.nearest_row
        if event.note_type == 5 and key in geometry.lifts and key not in source:
            continue
        if (source.get(key) != event.note_type
                or (event.note_type == 2 and event.note_subtype != 0)):
            raise ValueError("alternate osu press reference differs")
        press[key] = event.note_type
    for m in timeline.markers:
        if m.kind != "miss":
            continue
        key = m.column, m.row
        if m.note_type == 5 and key in geometry.lifts and key not in source:
            continue
        if (key in misses or source.get(key) != m.note_type
                or (m.note_type == 2 and m.note_subtype != 0)):
            raise ValueError("alternate osu miss reference differs")
        misses[key] = m.note_type
    if not press or press.keys() & misses.keys() or (press | misses) != source:
        raise ValueError("alternate osu head inventory incomplete or contradictory")
    clock = clock_residuals(timeline, geometry.anchors, mine_rows=geometry.mines,
                            lift_rows=geometry.lifts)
    if not clock_passes(clock):
        raise ValueError("alternate osu clock diagnostic not passed")
    validate_full_markers(timeline, geometry)
    return clock, {
        "policy": MSVC_POLICY, "reference_revision": MSVC_REFERENCE,
        "source_heads": len(source), "unique_press_heads": len(press),
        "unique_miss_heads": len(misses), "uncovered_heads": 0,
        "note_translation_ms": 0, "clock": clock,
        "source_holds": len(geometry.holds)}
