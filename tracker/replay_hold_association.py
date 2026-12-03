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


def associate_hold_markers(timeline, geometry, *, diagnostics=None):
    """Require one-to-one, non-ambiguous evidence for delayed missed heads.

    An H can land in a different later hold. Prefer a unique compatible
    explicit X over interval membership; never score using H or X.
    Ordinary in-span markers retain their existing interpretation unless
    there is contradictory evidence. Unexplained out-of-span H fails.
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
    used = set()
    records = []
    if diagnostics is not None:
        diagnostics["hold_marker_associations"] = records

    for marker in (m for m in timeline.markers if m.kind == "hold_drop"):
        col, row, subtype = marker.column, marker.row, marker.note_subtype
        if subtype not in (0, 1):
            raise ValueError("unknown hold drop subtype")
        spans = by_lane[col, subtype]
        direct = [(h, t) for h, t in spans if h <= row <= t]
        candidates = []
        if rows is not None and row >= 0 and math.isfinite(rate) and rate > 0:
            now = rows.seconds(row / 48)
            # One adjacent row for nearest-row quantization, capped so
            # extremely slow BPM cannot create a wide acceptance window.
            gaps = [abs(rows.seconds((row + 1) / 48) - now)]
            if row:
                gaps.append(abs(now - rows.seconds((row - 1) / 48)))
            allowance = min(max(gaps), MAX_ROW_ALLOWANCE_SECONDS * rate)
            for head, tail in spans:
                if tail > row or not misses[col, head, subtype]:
                    continue
                # Delayed associations across stops/warps/fakes need
                # separate evidence, not this simple expiry model.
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
                  "miss_candidates": candidates, "policy": "unresolved"}
        records.append(record)
        if len(candidates) == 1:
            cand = candidates[0]
            if cand["miss_marker_count"] != 1 or cand["head_press_reference"]:
                raise ValueError("hold drop marker ownership unresolved")
            head = cand["head_row"]
            record["policy"] = "missed_head_expiry"
        elif candidates:
            raise ValueError("hold drop marker ownership unresolved")
        elif len(direct) == 1:
            head = direct[0][0]
            if rows is not None and misses[col, head, subtype]:
                # Do not override a contradictory X with interval membership.
                raise ValueError("hold drop marker ownership unresolved")
            record["policy"] = "in_span"
        else:
            raise ValueError("hold drop marker ownership unresolved")
        identity = (col, head, subtype)
        if identity in used:
            record["policy"] = "duplicate_owner"
            raise ValueError("hold drop marker ownership unresolved")
        used.add(identity)
        record["head_row"] = head
        record["outside_span"] = not any(h == head for h, _ in direct)
        record["overrides_other_span"] = bool(direct and record["outside_span"])
    return records
