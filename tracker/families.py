"""Conservative, geometry-only 4K chart families (no titles or OD)."""
from collections import defaultdict
import hashlib
import json


def geometry(notes):
    # Pair by lane and chronological order, not by rounded chord order.
    ordered = sorted(notes, key=lambda n: (n[0], n[1], n[2] is not None,
                                           n[2] if n[2] is not None else 0))
    shape = tuple((c, t is not None) for c, h, t in ordered)
    if not ordered:
        return shape, (), 0
    first = min(h for c, h, t in ordered)
    last = max(t if t is not None else h for c, h, t in ordered)
    times = tuple(x - first for c, h, t in ordered
                  for x in ((h,) if t is None else (h, t)))
    return shape, times, last - first


def equivalent(a, b):
    shape_a, times_a, span_a = a
    shape_b, times_b, span_b = b
    if shape_a != shape_b or not times_a:
        return False
    if times_a == times_b:
        return True
    # Short charts lack enough evidence for a tolerant rate-edit match.
    if len(shape_a) < 32 or min(span_a, span_b) < 5000:
        return False
    if not 0.5 <= span_b / span_a <= 2:
        return False
    # Bound error in BOTH coordinate systems, no transitive fuzzy chaining.
    # Integer arithmetic avoids floating point boundary drift.
    return all(abs(x * span_b - y * span_a) <= 3 * min(span_a, span_b)
               for x, y in zip(times_a, times_b))


def assign_families(charts):
    buckets = defaultdict(list)
    for key, chart in sorted(charts.items()):
        g = geometry(chart["notes"])
        # Match only if every member agrees. Ambiguous matches stay separate.
        groups = buckets[g[0]]
        matches = [group for group in groups if all(equivalent(g, v) for _, v in group)]
        if len(matches) == 1:
            matches[0].append((key, g))
        else:
            groups.append([(key, g)])
    result = {}
    for groups in buckets.values():
        for group in groups:
            # Stable for a fixed corpus, not promised across added charts.
            family = "geometry-v1:" + hashlib.sha256(
                json.dumps([key for key, _ in group], separators=(",", ":")).encode()
            ).hexdigest()
            for key, _ in group:
                result[key] = family
    return result
