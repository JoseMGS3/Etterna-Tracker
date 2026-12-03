"""Replay-only source resolution: no title matching or offset fitting."""
from .dan import chart_source
from .replay_geometry import full_geometry
from .replay_clock import clock_residuals


def prepare_candidates(candidates):
    # All candidates must be verified before another can be ruled out.
    # A parser failure is not evidence that the chart was not played.
    unique = {}
    for c in candidates:
        key = (c["file_sha256"], c["chart_index"])
        if key not in unique:
            chart = dict(c, variants=[], source_ambiguous=False, od_ambiguous=False)
            unique[key] = (chart, full_geometry(chart), chart_source(chart))
    return list(unique.values())


def resolve_candidates(prepared, timeline, diagnostics):
    viable = []
    evidence = []
    for chart, geo, source in prepared:
        clock = clock_residuals(timeline, geo.anchors, mine_rows=geo.mines,
                                lift_rows=geo.lifts)
        passed = (clock.get("anchors", 0) > 0
                  and clock.get("unmatched_press_references") == 0
                  and clock.get("global_corrected_max_abs_ms", float("inf")) <= 1)
        evidence.append({"file_sha256": chart["file_sha256"],
                         "chart_index": chart["chart_index"],
                         "original_od": chart.get("original_od"), "clock": clock,
                         "clock_passed": passed})
        if passed:
            viable.append((chart, geo, source))
    diagnostics["source_candidate_diagnostics"] = evidence
    if not viable:
        raise ValueError("ambiguous chart source: no candidate passes clock")
    first = viable[0]
    # A clock cannot distinguish identical heads but different tails or OD.
    # Accept ties only when all judgment geometry AND exact Dan source agree.
    if any(g != first[1] or s != first[2] or c.get("original_od") != first[0].get("original_od")
           for c, g, s in viable[1:]):
        raise ValueError("ambiguous chart source: multiple distinct candidates pass clock")
    diagnostics["source_resolution"] = ("unique_clock_candidate" if len(viable) == 1
                                        else "equivalent_verified_candidates")
    return first[0], first[1]
