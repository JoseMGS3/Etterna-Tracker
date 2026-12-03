"""Exclude only unreferenced, isolated input edges outside the scoring region.

For the pinned stable / stable-scorev2 engine with legacy rounding disabled,
head selection skips segments starting before the miss window. The real-time
1s guard is deliberately wider than the supported head/tail windows (OD 0-10,
0.4 < rate < 2.5); it is an audit policy, not an Etterna timing constant.
No timestamps or input transitions are invented. Original timeline immutable.
"""
from dataclasses import replace
import math
from .replay_events import inspect_timeline, canonicalize_cross_lane_order

GUARD_REAL_SECONDS = 1.0
POLICY = "isolated_unreferenced_edges_v1"
ISSUES = ("backwards_events", "duplicate_presses", "orphan_releases",
          "outside_columns", "outside_marker_columns", "held_at_end")


def clean(diag):
    return not any(diag[k] for k in ISSUES)


def recover_isolated_edges(timeline, notes):
    """Return a safe scoring projection and audit, or fail closed.

    Only attempt when the original sequence cannot pass. Prefix must be
    balanced in recorded order; suffix must start with all keys released.
    Do not delete a late release of a key pressed inside gameplay.
    No change to markers or referenced events, including releases.
    """
    before = inspect_timeline(timeline, 4)
    if clean(before):
        raise ValueError("input sequence already compatible")
    h = timeline.header
    events = timeline.events
    if (not notes or not events or not 0.4 < h.rate < 2.5
            or not math.isfinite(h.global_offset)
            or before["outside_columns"] or before["outside_marker_columns"]):
        raise ValueError("edge recovery requires valid bounds and columns")
    first = min(head for _, head, _ in notes) / 1000
    last = max(head if tail is None else tail for _, head, tail in notes) / 1000
    if not math.isfinite(first) or not math.isfinite(last) or last < first:
        raise ValueError("invalid scoring bounds")
    guard = GUARD_REAL_SECONDS * h.rate
    lo, hi = first - guard, last + guard
    times = [e.song_seconds + h.global_offset * h.rate for e in events]
    if not all(map(math.isfinite, times)):
        raise ValueError("nonfinite input time")
    def unreferenced(e):
        return e.nearest_row == -1 and e.nearest_offset_seconds == 0

    # Only contiguous edge blocks in file order; never delete interior events.
    start = 0
    while start < len(events) and times[start] < lo and unreferenced(events[start]):
        start += 1
    end = len(events)
    while end > start and times[end - 1] > hi and unreferenced(events[end - 1]):
        end -= 1
    # Boundary state from original file order. Prefix can have backward
    # timestamps but must consist of complete, alternating key transitions.
    if start:
        prefix = replace(timeline, events=events[:start])
        diag = inspect_timeline(prefix, 4)
        if (diag["duplicate_presses"] or diag["orphan_releases"]
                or diag["held_at_end"] or start == len(events)
                or max(times[:start]) >= min(times[start:])):
            start = 0
    if end < len(events):
        retained_prefix = replace(timeline, events=events[:end])
        state = inspect_timeline(retained_prefix, 4)
        suffix = inspect_timeline(replace(timeline, events=events[end:]), 4)
        if (not end or state["held_at_end"] or state["duplicate_presses"]
                or state["orphan_releases"] or suffix["duplicate_presses"]
                or suffix["orphan_releases"]
                or max(times[:end]) >= min(times[end:])):
            end = len(events)
    # Try the smallest safe edge exclusion first. No slicing to optimize score.
    options = []
    if start:
        options.append((start, len(events)))
    if end < len(events):
        options.append((0, end))
    if start and end < len(events):
        options.append((start, end))
    for a,b in sorted(options, key=lambda ab: ab[0] + len(events) - ab[1]):
        if a >= b:
            continue
        kept = replace(timeline, events=events[a:b])
        reordered = False
        if inspect_timeline(kept, 4)["backwards_events"]:
            try:
                kept = canonicalize_cross_lane_order(kept)
            except ValueError:
                continue
            reordered = True
        after = inspect_timeline(kept, 4)
        if not clean(after):
            continue
        return kept, {
            "policy": POLICY, "guard_real_seconds": GUARD_REAL_SECONDS,
            "first_head_ms": first * 1000, "last_endpoint_ms": last * 1000,
            "prefix_events": a, "suffix_events": len(events) - b,
            "prefix_latest_ms": max(times[:a])*1000 if a else None,
            "suffix_earliest_ms": min(times[b:])*1000 if b < len(events) else None,
            "retained_events": len(kept.events), "cross_lane_merge": reordered,
            "before": before, "after": after,
            "excluded_referenced_events": 0}
    raise ValueError("no isolated edge exclusion yields a compatible timeline")


def input_anomaly_details(timeline, notes, *, limit=12):
    """Bounded diagnostics, without attempting to repair gameplay events."""
    h = timeline.header
    first = min(n[1] for n in notes)
    last = max(n[1] if n[2] is None else n[2] for n in notes)
    prior, down, previous = {}, set(), None
    examples, counts = [], {}
    def report(kind, index, event, prev=None):
        counts[kind] = counts.get(kind, 0) + 1
        if len(examples) >= limit:
            return
        ms = (event.song_seconds + h.global_offset * h.rate) * 1000
        region = "before_chart" if ms < first else "after_chart" if ms > last else "during_chart"
        lane = [(head, tail) for c, head, tail in notes if c == event.column]
        near = min(lane, key=lambda n: abs(n[0]-ms)) if lane else None
        examples.append({"kind": kind, "event_index": index, "column": event.column,
                         "is_press": event.is_press, "corrected_ms": ms,
                         "region": region, "nearest_row": event.nearest_row,
                         "previous_song_seconds": prev.song_seconds if prev else None,
                         "backward_ms": (prev.song_seconds-event.song_seconds)*1000 if prev else None,
                         "nearest_source_head_ms": near[0] if near else None,
                         "nearest_source_tail_ms": near[1] if near else None})
    for i,e in enumerate(timeline.events):
        if previous is not None and e.song_seconds < previous.song_seconds:
            report("global_backwards", i, e, previous)
        if e.column in prior and e.song_seconds < prior[e.column].song_seconds:
            report("same_lane_backwards", i, e, prior[e.column])
        if e.is_press:
            if e.column in down:
                report("duplicate_press", i, e)
            down.add(e.column)
        else:
            if e.column not in down:
                report("orphan_release", i, e)
            down.discard(e.column)
        previous = e
        prior[e.column] = e
    for c in sorted(down):
        report("held_at_end", len(timeline.events)-1, prior[c])
    return {"counts": counts, "examples": examples, "first_head_ms": first,
            "last_endpoint_ms": last, "examples_limit": limit}
