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
INITIAL_RELEASE_POLICY = "isolated_unknown_initial_state_v2"
ISSUES = ("backwards_events", "duplicate_presses", "orphan_releases",
          "outside_columns", "outside_marker_columns", "held_at_end")


def clean(diag):
    return not any(diag[k] for k in ISSUES)


def _audit_unknown_initial_prefix(events):
    """Validate file-order transitions with unknown initial state per lane.

    Only a lane's first recorded release can resolve an unknown initial
    state to up. This is an audit of an already isolated prefix, not a
    fabricated press or a reconstruction of the physical keyboard state.
    """
    seen, down, initial_releases = set(), set(), []
    for i, event in enumerate(events):
        c = event.column
        if event.is_press:
            if c in down:
                raise ValueError("duplicate press in isolated prefix")
            down.add(c)
        else:
            if c not in down:
                if c in seen:
                    raise ValueError("noninitial orphan release in isolated prefix")
                initial_releases.append({"column": c, "event_index": i,
                                         "song_seconds": event.song_seconds})
            down.discard(c)
        seen.add(c)
    if down:
        raise ValueError("key held across isolated prefix boundary")
    return initial_releases


def recover_isolated_edges(timeline, notes):
    """Preserve v9 successes; try unknown initial state only on rejection."""
    try:
        return _recover_isolated_edges(timeline, notes, allow_initial_release=False)
    except ValueError as original:
        failure = original
        if inspect_timeline(timeline, 4)["orphan_releases"]:
            try:
                return _recover_isolated_edges(timeline, notes, allow_initial_release=True)
            except ValueError as alternate:
                failure = ValueError(f"{original}; initial-state audit: {alternate}")
        try:
            return recover_neutral_edge_boundaries(timeline, notes)
        except ValueError as boundary_failure:
            raise failure from boundary_failure


def _recover_isolated_edges(timeline, notes, *, allow_initial_release):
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
    # Boundary state from original file order. Preserve the strict v9
    # check unless the fallback explicitly audits unknown initial state.
    initial_releases = []
    if start:
        prefix = replace(timeline, events=events[:start])
        diag = inspect_timeline(prefix, 4)
        if allow_initial_release:
            initial_releases = _audit_unknown_initial_prefix(prefix.events)
        if (diag["duplicate_presses"]
                or (diag["orphan_releases"] and not allow_initial_release)
                or diag["held_at_end"] or start == len(events)
                or max(times[:start]) >= min(times[start:])):
            start = 0
    if allow_initial_release and (not start or not initial_releases):
        raise ValueError("no isolated prefix with first-transition releases")
    if end < len(events):
        # In the fallback the prefix has already been audited to end up.
        # Starting at that proven boundary avoids counting its initial
        # releases as gameplay orphan releases when checking a suffix.
        retained_prefix = replace(timeline, events=events[start if allow_initial_release else 0:end])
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
    if end < len(events) and not allow_initial_release:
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
        evidence = {
            "policy": INITIAL_RELEASE_POLICY if allow_initial_release else POLICY,
            "guard_real_seconds": GUARD_REAL_SECONDS,
            "first_head_ms": first * 1000, "last_endpoint_ms": last * 1000,
            "prefix_events": a, "suffix_events": len(events) - b,
            "prefix_latest_ms": max(times[:a])*1000 if a else None,
            "suffix_earliest_ms": min(times[b:])*1000 if b < len(events) else None,
            "retained_events": len(kept.events), "cross_lane_merge": reordered,
            "before": before, "after": after,
            "excluded_referenced_events": 0}
        if allow_initial_release:
            evidence["initial_release_audit"] = initial_releases
            evidence["initial_release_columns"] = sorted(r["column"] for r in initial_releases)
            evidence["initial_release_count"] = len(initial_releases)
        return kept, evidence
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


def recover_neutral_edge_boundaries(timeline, notes):
    """Find a neutral boundary inside an isolated unreferenced edge.

    The maximal preroll/postroll block need not be a safe cut. Retain
    all gameplay transitions, including a release after the guard for a
    key pressed during gameplay. A discarded suffix may end with keys
    down, since it starts neutral and lies strictly beyond every scoring
    endpoint plus the guard. Never synthesize a release or reorder within
    a retained lane. Preserve older accepted projections first.
    """
    h, events = timeline.header, timeline.events
    before = inspect_timeline(timeline, 4)
    if (clean(before) or not notes or not events or not 0.4 < h.rate < 2.5
            or not math.isfinite(h.global_offset)
            or before["outside_columns"] or before["outside_marker_columns"]):
        raise ValueError("neutral edge proof requires valid bounds and columns")
    first = min(n[1] for n in notes)/1000
    last = max(n[1] if n[2] is None else n[2] for n in notes)/1000
    if not all(map(math.isfinite,(first,last))) or last < first:
        raise ValueError("invalid scoring bounds")
    guard = GUARD_REAL_SECONDS*h.rate
    times = [e.song_seconds+h.global_offset*h.rate for e in events]
    if not all(map(math.isfinite,times)):
        raise ValueError("nonfinite input time")
    def unreferenced(e):
        return e.nearest_row == -1 and e.nearest_offset_seconds == 0
    # Require strict temporal separation as well as file-order contiguity.
    n = len(events)
    prior_max = [float("-inf")]
    for t in times:
        prior_max.append(max(prior_max[-1],t))
    later_min = [float("inf")]*(n+1)
    for i in range(n-1,-1,-1):
        later_min[i] = min(later_min[i+1],times[i])
    prefixes = [(0,[])]
    for a,e in enumerate(events,1):
        if times[a-1] >= first-guard or not unreferenced(e):
            break
        if a==n or prior_max[a]>=later_min[a]:
            continue
        try:
            initial = _audit_unknown_initial_prefix(events[:a])
        except ValueError:
            continue
        prefixes.append((a,initial))
    suffixes = [n]
    for b in range(n-1,-1,-1):
        if times[b] <= last+guard or not unreferenced(events[b]):
            break
        if not b or prior_max[b]>=later_min[b]:
            continue
        diag=inspect_timeline(replace(timeline,events=events[b:]),4)
        if not diag["duplicate_presses"] and not diag["orphan_releases"]:
            suffixes.append(b)
    # Smallest proven exclusion first, independent of score/accuracy.
    for a,b,initial in sorted(((a,b,initial) for a,initial in prefixes
                                for b in suffixes if a<b and (a or b<n)),
                               key=lambda x:(x[0]+n-x[1],x[0],x[1])):
        kept=replace(timeline,events=events[a:b])
        reordered=False
        if inspect_timeline(kept,4)["backwards_events"]:
            try:
                kept=canonicalize_cross_lane_order(kept)
            except ValueError:
                continue
            reordered=True
        after=inspect_timeline(kept,4)
        if not clean(after):
            continue
        crossing_releases = []
        if a:
            # A retained press may cross the audit guard, but must have
            # its actual release still well before scoring. No event
            # inside the original one-second guard is ever discarded.
            # The 0.9s bound is deliberately conservative (not a native
            # timing constant); it is only for retained boundary state.
            pre_guard=tuple(e for e in kept.events
                            if e.song_seconds+h.global_offset*h.rate < first-guard)
            state=inspect_timeline(replace(kept,events=pre_guard),4)
            if any(state[k] for k in ISSUES if k != "held_at_end"):
                continue
            crossing=set(state["held_at_end"])
            for e in kept.events[len(pre_guard):]:
                corrected=e.song_seconds+h.global_offset*h.rate
                if corrected>=first-0.9*h.rate:
                    break
                if e.column in crossing and not e.is_press:
                    if not unreferenced(e):
                        break
                    crossing.remove(e.column)
                    crossing_releases.append({"column":e.column,
                                              "song_seconds":e.song_seconds,
                                              "seconds_before_first_head_at_rate":
                                                  (first-corrected)/h.rate})
            if crossing:
                continue
        suffix=inspect_timeline(replace(timeline,events=events[b:]),4)
        return kept,{"policy":("isolated_neutral_retained_release_v4" if crossing_releases
                               else "isolated_neutral_edge_boundaries_v3"),
                     "guard_real_seconds":GUARD_REAL_SECONDS,
                     "first_head_ms":first*1000,"last_endpoint_ms":last*1000,
                     "prefix_events":a,"suffix_events":n-b,
                     "prefix_latest_ms":prior_max[a]*1000 if a else None,
                     "suffix_earliest_ms":later_min[b]*1000 if b<n else None,
                     "retained_events":len(kept.events),"cross_lane_merge":reordered,
                     "before":before,"after":after,"excluded_referenced_events":0,
                     "initial_release_audit":initial,
                     "initial_release_columns":sorted(r["column"] for r in initial),
                     "initial_release_count":len(initial),
                     "discarded_suffix_held_at_end":suffix["held_at_end"],
                     **({"retained_guard_crossing_releases":crossing_releases,
                         "retained_release_min_real_seconds_before_head":0.9}
                        if crossing_releases else {})}
    raise ValueError("no isolated neutral edge boundary")


def recover_failed_preroll(timeline, notes):
    """Isolate only a proven neutral unreferenced preroll, retaining an open
    ending for failed plays. Never drop an in-song event or guess key state.
    """
    h=timeline.header
    before=inspect_timeline(timeline,4)
    if (not notes or not timeline.events or not 0.4<h.rate<2.5 or
            before["outside_columns"] or before["outside_marker_columns"]):
        raise ValueError("preroll requires valid notes and columns")
    first=min(n[1] for n in notes)/1000
    times=[e.song_seconds+h.global_offset*h.rate for e in timeline.events]
    if not all(map(math.isfinite,times)):
        raise ValueError("nonfinite preroll time")
    prior=-math.inf
    for i,e in enumerate(timeline.events,1):
        prior=max(prior,times[i-1])
        if (times[i-1]>=first-GUARD_REAL_SECONDS*h.rate or e.nearest_row!=-1
                or e.nearest_offset_seconds!=0):
            break
        if i==len(times) or prior>=min(times[i:]):
            continue
        try:
            initial=_audit_unknown_initial_prefix(timeline.events[:i])
        except ValueError:
            continue
        kept=replace(timeline,events=timeline.events[i:])
        diag=inspect_timeline(kept,4)
        if any(diag[k] for k in ISSUES if k!="held_at_end"):
            continue
        return kept,{"policy":"failed_neutral_preroll_v1","prefix_events":i,
                     "excluded_referenced_events":0,"initial_release_audit":initial,
                     "prefix_latest_ms":prior*1000,"first_head_ms":first*1000,
                     "retained_events":len(kept.events),"held_at_end":diag["held_at_end"]}
    raise ValueError("no proven neutral failed preroll boundary")
