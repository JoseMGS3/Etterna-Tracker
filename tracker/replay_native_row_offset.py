"""Conservative recovery of Etterna's global replay row offset.

Etterna's Replay::ValidateInputDataNoterows searches a global row displacement
from the first valid InputData reference, then checks the input references in
both directions before shifting InputData and miss-marker rows.

This implementation keeps that candidate strategy but tightens the proof:
every non-negative InputData row reference must resolve to the same lane,
note type and hold/roll subtype; every X and M marker must also resolve.
H rows are shifted with the same displacement, then their ownership is
validated independently by replay_geometry.validate_full_markers.

No event timestamps, nearest-note offsets, judgments or score values are
modified. Ambiguous or partial matches are never repaired.
"""
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class RowOffsetRecovery:
    timeline: object
    evidence: dict


def _source_note_type(geometry, key):
    """Return the Etterna TapNote type/subtype represented by a source row."""
    if key in geometry.mines:
        return 4, None
    if key in getattr(geometry, "lifts", set()):
        return 5, None
    if key in geometry.holds:
        return 2, 0
    if key in geometry.rolls:
        return 2, 1
    if key in geometry.anchors:
        return 1, None
    return None


def _matches_note(geometry, column, row, note_type, note_subtype):
    source = _source_note_type(geometry, (column, row))
    if source is None or source[0] != note_type:
        return False
    return source[1] is None or source[1] == note_subtype


def _all_references_match(timeline, geometry, offset):
    """Check all direct references forward and backward; do not sample."""
    event_refs = [event for event in timeline.events if event.nearest_row >= 0]
    direct_markers = [marker for marker in timeline.markers
                      if marker.kind in ("miss", "mine")]
    for event in event_refs:
        row = event.nearest_row + offset
        if row < 0 or not _matches_note(
                geometry, event.column, row, event.note_type, event.note_subtype):
            return False
    for event in reversed(event_refs):
        row = event.nearest_row + offset
        if row < 0 or not _matches_note(
                geometry, event.column, row, event.note_type, event.note_subtype):
            return False
    for marker in direct_markers:
        row = marker.row + offset
        if row < 0:
            return False
        if marker.kind == "mine":
            if (marker.column, row) not in geometry.mines:
                return False
        elif not _matches_note(
                geometry, marker.column, row, marker.note_type, marker.note_subtype):
            return False
    for marker in reversed(direct_markers):
        row = marker.row + offset
        if row < 0:
            return False
        if marker.kind == "mine":
            if (marker.column, row) not in geometry.mines:
                return False
        elif not _matches_note(
                geometry, marker.column, row, marker.note_type, marker.note_subtype):
            return False
    # H records are not note-head references. Their rows still move with the
    # same native displacement; their unique ownership is checked downstream.
    return all(marker.row + offset >= 0 for marker in timeline.markers
               if marker.row >= 0)


def recover_native_row_offset(timeline, geometry):
    """Return one fully evidenced non-zero global row shift, or None.

    Candidate offsets follow Etterna's native search: start at the chart's
    first source row, then consider successive source rows in the first
    valid event's lane. Offset zero is tested as well, so repeated patterns
    cannot make a non-zero offset appear unique when the unshifted mapping
    is also valid.
    """
    event_refs = [(index, event) for index, event in enumerate(timeline.events)
                  if event.nearest_row >= 0]
    if not event_refs:
        return None

    source_rows = (set(geometry.anchors) | set(geometry.mines)
                   | set(getattr(geometry, "lifts", set())))
    if not source_rows:
        return None
    chart_first_row = min(row for _, row in source_rows)
    first_index, first_event = event_refs[0]
    last_index, last_event = event_refs[-1]
    lane_rows = sorted(row for column, row in source_rows
                       if column == first_event.column and row >= chart_first_row)
    if not lane_rows:
        return None

    candidates = {0}
    candidates.update(row - first_event.nearest_row for row in lane_rows)
    matching = []
    for offset in sorted(candidates):
        if offset and (
                first_event.nearest_row + offset < 0
                or last_event.nearest_row + offset < 0):
            continue
        if not _matches_note(
                geometry, first_event.column, first_event.nearest_row + offset,
                first_event.note_type, first_event.note_subtype):
            continue
        if not _matches_note(
                geometry, last_event.column, last_event.nearest_row + offset,
                last_event.note_type, last_event.note_subtype):
            continue
        if _all_references_match(timeline, geometry, offset):
            matching.append(offset)

    if not matching or matching == [0]:
        return None
    if len(matching) != 1:
        raise ValueError("native row offset is ambiguous")

    offset = matching[0]
    shifted_events = tuple(
        replace(event, nearest_row=event.nearest_row + offset)
        if event.nearest_row >= 0 else event
        for event in timeline.events)
    shifted_markers = tuple(
        replace(marker, row=marker.row + offset)
        if marker.row >= 0 else marker
        for marker in timeline.markers)
    shifted = replace(timeline, events=shifted_events, markers=shifted_markers)

    if not _all_references_match(shifted, geometry, 0):
        raise ValueError("native row offset failed post-shift validation")

    evidence = {
        "policy": "etterna_native_row_offset_full_reference_v1",
        "offset_rows": offset,
        "chart_first_row": chart_first_row,
        "first_valid_event_index": first_index,
        "last_valid_event_index": last_index,
        "first_event_column": first_event.column,
        "first_event_row_before": first_event.nearest_row,
        "first_event_row_after": first_event.nearest_row + offset,
        "last_event_row_before": last_event.nearest_row,
        "last_event_row_after": last_event.nearest_row + offset,
        "candidate_offsets_tested": len(candidates),
        "matching_offsets": matching,
        "source_rows_in_first_lane": len(lane_rows),
        "events_forward_checked": len(event_refs),
        "events_backward_checked": len(event_refs),
        "miss_markers_forward_checked": sum(
            marker.kind == "miss" for marker in timeline.markers),
        "mine_markers_forward_checked": sum(
            marker.kind == "mine" for marker in timeline.markers),
        "direct_markers_backward_checked": sum(
            marker.kind in ("miss", "mine") for marker in timeline.markers),
        "hold_markers_shifted": sum(
            marker.kind == "hold_drop" and marker.row >= 0
            for marker in timeline.markers),
        "events_shifted": len(event_refs),
        "markers_shifted": sum(marker.row >= 0 for marker in timeline.markers),
    }
    return RowOffsetRecovery(shifted, evidence)
