"""Replay-only source resolution: no title matching or offset fitting."""
from .dan import chart_source
from .replay_geometry import full_geometry, validate_full_markers
from .replay_osu_clock import f32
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


def resolve_candidates(prepared, timeline, diagnostics, *, play=None):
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
        if passed and chart.get("key_source") == "osu_native_key_stable_v1":
            try:
                from .replay_discovery import verify_discovered_replay
                _, proof = verify_discovered_replay(chart,geo,timeline)
                evidence[-1]["discovery_evidence"] = proof
            except ValueError as exc:
                evidence[-1]["discovery_failure"] = str(exc)
                passed = False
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
        # Preserve the v10 path for existing successes. Only on a distinct
        # tie, test complete marker ownership and the recorded source offset.
        compatible = []
        for c,g,s in viable:
            try:
                validate_full_markers(timeline,g)
            except ValueError:
                continue
            compatible.append((c,g,s))
        if len(compatible)==1 and not compatible[0][0].get("key_independently_verified"):
            diagnostics["source_resolution"] = "unique_clock_and_marker_candidate"
            return compatible[0][0],compatible[0][1]
        # Header offset is a snapshot. Restrict this tie-break to ordinary
        # SM/SSC timing and identical row inventories, with corroboration
        # from the recorded pack. No ranking by residual or accuracy.
        if len(compatible)>1 and play and all(
                c.get("format") in ("sm","ssc") and g.row_clock is not None
                and not (g.row_clock.stops or g.row_clock.delays or g.row_clock.warps
                         or g.row_clock.fakes)
                for c,g,s in compatible):
            from pathlib import Path
            base = compatible[0][1]
            same_rows = all((g.anchors.keys(),g.holds,g.rolls,g.mines,g.lifts)==
                            (base.anchors.keys(),base.holds,base.rolls,base.mines,base.lifts)
                            for c,g,s in compatible)
            offsets = [(c,g,s,f32(-g.row_clock.seconds(0))) for c,g,s in compatible]
            matching = [(c,g,s) for c,g,s,off in offsets
                        if abs(off-timeline.header.song_offset)<=0.00000051]
            diagnostics["source_offset_evidence"] = [
                {"file_sha256":c["file_sha256"],"source_song_offset":off}
                for c,g,s,off in offsets]
            if (same_rows and len(matching)==1 and play.get("pack")
                    and play["pack"].casefold() in
                    [part.casefold() for part in Path(matching[0][0]["path"]).parts]):
                diagnostics["source_resolution"] = "unique_header_offset_and_pack"
                return matching[0][0],matching[0][1]
        raise ValueError("ambiguous chart source: multiple distinct candidates pass clock")
    diagnostics["source_resolution"] = ("unique_clock_candidate" if len(viable) == 1
                                        else "equivalent_verified_candidates")
    return first[0], first[1]
