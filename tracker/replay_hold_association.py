"""Conservative native H/X association. Never supply judgments to Mania Hub.

Player.cpp UpdateTapNotesMissedOlderThan, UpdateHoldNotes and
SetHoldJudgment use the current song row after head miss expiry.
The native expiry is 180ms in real time, scaled by music rate.
The additional 30ms is an explicit conservative audit policy, NOT a
native engine constant or a claim about historical frame cadence.
"""
from collections import Counter, defaultdict
import math

MISS_WINDOW_SECONDS = 0.180
MAX_FRAME_DELAY_SECONDS = 0.030
MAX_ROW_ALLOWANCE_SECONDS = 0.020


def _unique_one_to_one_assignment(candidate_sets):
    """Return at most two complete assignments to prove uniqueness."""
    solutions = []

    def visit(assigned, used):
        if len(solutions) >= 2:
            return
        if len(assigned) == len(candidate_sets):
            solutions.append(dict(assigned))
            return
        remaining = []
        for index, choices in enumerate(candidate_sets):
            if index in assigned:
                continue
            available = [head for head in choices if head not in used]
            remaining.append((len(available), index, available))
        _, index, available = min(remaining, key=lambda item: (item[0], item[1]))
        if not available:
            return
        for head in available:
            assigned[index] = head
            used.add(head)
            visit(assigned, used)
            used.remove(head)
            del assigned[index]
            if len(solutions) >= 2:
                return

    visit({}, set())
    return solutions


def associate_hold_markers(timeline, geometry, *, diagnostics=None,
                           corroborated_early_misses=frozenset()):
    """Require one unique global assignment of H markers to hold/roll heads.

    A marker may have several individually compatible missed-head-expiry
    candidates. Resolve those only when the complete set of markers has
    exactly one one-to-one assignment. Zero or multiple complete assignments
    remain pending; no nearest-head or greedy tie-break is used.
    """
    rows = geometry.row_clock
    rate = timeline.header.rate
    misses = Counter((m.column, m.row, m.note_subtype)
                     for m in timeline.markers
                     if m.kind == "miss" and m.note_type == 2)
    presses = {(e.column, e.nearest_row) for e in timeline.events
               if e.is_press and e.nearest_row >= 0}
    by_lane = defaultdict(list)
    for subtype, spans in ((0, geometry.holds), (1, geometry.rolls)):
        for (col, head), tail in spans.items():
            by_lane[col, subtype].append((head, tail))

    records = []
    if diagnostics is not None:
        diagnostics["hold_marker_associations"] = records
    pending = []

    for marker in (m for m in timeline.markers if m.kind == "hold_drop"):
        col, row, subtype = marker.column, marker.row, marker.note_subtype
        if subtype not in (0, 1):
            raise ValueError("unknown hold drop subtype")
        spans = by_lane[col, subtype]
        direct = [(h, t) for h, t in spans if h <= row <= t]
        candidates = []
        if rows is not None and row >= 0 and math.isfinite(rate) and rate > 0:
            now = rows.seconds(row / 48)
            gaps = [abs(rows.seconds((row + 1) / 48) - now)]
            if row:
                gaps.append(abs(now - rows.seconds((row - 1) / 48)))
            allowance = min(max(gaps), MAX_ROW_ALLOWANCE_SECONDS * rate)
            for head, tail in spans:
                if tail > row or not misses[col, head, subtype]:
                    continue
                if any(head <= x <= row for x in (*rows.stops, *rows.delays)) or any(
                    start <= row and end > head for start, end in
                    (*rows.warps.items(), *rows.fakes.items())):
                    continue
                head_time = rows.seconds(head / 48)
                tail_time = rows.seconds(tail / 48)
                expected = max(head_time + MISS_WINDOW_SECONDS * rate, tail_time)
                residual = now - expected
                if (-allowance - 0.000001 <= residual <=
                        MAX_FRAME_DELAY_SECONDS * rate + allowance + 0.000001):
                    candidates.append({
                        "head_row": head, "tail_row": tail,
                        "head_to_marker_ms": (now - head_time) * 1000 / rate,
                        "tail_to_marker_ms": (now - tail_time) * 1000 / rate,
                        "expiry_residual_ms": residual * 1000 / rate,
                        "row_allowance_ms": allowance * 1000 / rate,
                        "miss_marker_count": misses[col, head, subtype],
                        "head_press_reference": (col, head) in presses})

        record = {"column": col, "row": row, "subtype": subtype,
                  "direct_heads": [h for h, _ in direct],
                  "miss_candidates": candidates, "candidate_heads": [],
                  "policy": "unresolved"}
        records.append(record)
        # This optional set comes only from the separate full V2 inventory
        # and early-window proof. Do not remove any physical input.
        for candidate in candidates:
            if (col, candidate["head_row"]) in corroborated_early_misses:
                candidate["head_press_nonhit_v2"] = True

        if candidates:
            # Every possible expiry owner must carry the same explicit proof.
            # An invalid competing candidate cannot be silently discarded.
            if any(c["miss_marker_count"] != 1 or (c["head_press_reference"]
                   and not c.get("head_press_nonhit_v2")) for c in candidates):
                raise ValueError("hold drop marker ownership unresolved")
            choices = sorted({(col, subtype, c["head_row"]) for c in candidates})
            record["candidate_heads"] = [choice[2] for choice in choices]
            pending.append((record, choices, "missed_head_expiry"))
        elif direct:
            direct_heads = sorted({head for head, _ in direct})
            if any(misses[col, head, subtype] for head in direct_heads):
                raise ValueError("hold drop marker ownership unresolved")
            choices = [(col, subtype, head) for head in direct_heads]
            record["candidate_heads"] = direct_heads
            pending.append((record, choices, "in_span"))
        else:
            raise ValueError("hold drop marker ownership unresolved")

    solutions = _unique_one_to_one_assignment(
        [choices for _, choices, _ in pending])
    if len(solutions) != 1:
        for record, choices, _ in pending:
            record["policy"] = ("ambiguous_global_assignment"
                                if len(choices) > 1 else
                                "no_unique_global_assignment")
        raise ValueError("hold drop marker ownership unresolved")

    assignment = solutions[0]
    for index, (record, choices, policy) in enumerate(pending):
        _, _, head = assignment[index]
        record["policy"] = policy
        record["head_row"] = head
        record["outside_span"] = head not in record["direct_heads"]
        record["overrides_other_span"] = bool(
            record["direct_heads"] and record["outside_span"])
    return records
