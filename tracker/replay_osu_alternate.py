"""Validate one deterministic alternative, never fit timestamps to scores."""
import math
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
    if not press or (press | misses) != source:
        raise ValueError("alternate osu head inventory incomplete or contradictory")
    overlap = press.keys() & misses.keys()
    outside = []
    late_outside = []
    if overlap:
        # Native Player.cpp (2d706147): InputData is appended before
        # judgment; an early tap beyond MISS_WINDOW_BEGIN_SEC cannot hit.
        # GameConstantsAndTypes.h fixes that window at 0.18 real seconds.
        # Player.cpp lines 2112, 2156-2172 use fabsf(fNoteOffset)
        # and a capped W5 window in BOTH directions for ordinary taps.
        # A recorded reference outside the window is not a hit.
        # Preserve the original 1ms additional guard on both sides.
        # Hold heads have separate judgment rules and stay excluded.
        by_key = {k: [] for k in overlap}
        miss_subtypes = {(m.column, m.row): m.note_subtype
                         for m in timeline.markers if m.kind == "miss"}
        for e in timeline.events:
            k = (e.column, e.nearest_row)
            if not e.is_press or k not in overlap:
                continue
            if (source[k] != 1 or e.note_type != 1
                    or e.note_subtype != miss_subtypes[k]
                    or not math.isfinite(e.nearest_offset_seconds)
                    or abs(e.nearest_offset_seconds) <= 0.181):
                raise ValueError("alternate osu head inventory incomplete or contradictory")
            by_key[k].append(e.nearest_offset_seconds)
        for k, offsets in sorted(by_key.items()):
            if not offsets:
                raise ValueError("alternate osu head inventory incomplete or contradictory")
            for dest, group in ((outside,[v for v in offsets if v < 0]),
                                (late_outside,[v for v in offsets if v > 0])):
                if group:
                    dest.append({"column": k[0], "row": k[1],
                                 "press_offsets_seconds": group})

    clock = clock_residuals(timeline, geometry.anchors, mine_rows=geometry.mines,
                            lift_rows=geometry.lifts)
    if not clock_passes(clock):
        raise ValueError("alternate osu clock diagnostic not passed")
    validate_full_markers(timeline, geometry)
    evidence = {
        "policy": MSVC_POLICY, "reference_revision": MSVC_REFERENCE,
        "source_heads": len(source), "unique_press_heads": len(press),
        "unique_miss_heads": len(misses), "uncovered_heads": 0,
        "note_translation_ms": 0, "clock": clock,
        "source_holds": len(geometry.holds)}
    if outside or late_outside:
        evidence.update(press_miss_policy=("native_tap_outside_window_v2" if late_outside
                                           else "native_early_tap_outside_window_v1"),
                        press_miss_reference_revision="2d706147cc4bcf95a8ceb24dc4f4129be207f803",
                        native_miss_window_seconds=0.18,
                        additional_guard_seconds=0.001,
                        early_nonhit_press_miss=outside,
                        unique_press_only_heads=len(press.keys()-misses.keys()))
    if late_outside:
        evidence["late_nonhit_press_miss"] = late_outside
    return clock, evidence
