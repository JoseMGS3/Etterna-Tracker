"""Diagnostic rejudgment only. Never turn a marker hypothesis into Dan credit."""
import math
from .replay_events import inspect_timeline, canonicalize_cross_lane_order
from .replay_input_diagnostics import chronological_candidate
from .replay_geometry import validate_full_markers, full_geometry
from .replay_historical_timing import read_score_v2, verify_v2_inventory
from .replay_recorded_v2 import audit_recorded_v2
from .replay_clock import clock_residuals
from .replay_judge import prepare_request
from .replay_transform import mirror_enabled

INPUT = "unsupported input sequence"
DROP = "hold drop marker ownership unresolved"


def diagnostic_inventory(timeline, geometry, chart, v2_text):
    """Verify recorded heads and fixed tap assignments without ordering inputs."""
    if chart.get("source_ambiguous") or chart.get("od_ambiguous"):
        raise ValueError("ambiguous diagnostic chart")
    evidence = {"policy":"r41_physical_diagnostic_v1", "credit_eligible":False,
                "historical_order_confirmed":False, "source_sha256":chart["file_sha256"]}
    try:
        validate_full_markers(timeline, geometry)
    except ValueError as exc:
        if str(exc) != DROP:
            raise
        drops = [m for m in timeline.markers if m.kind == "hold_drop"]
        if len(drops) != 1 or drops[0].note_subtype != 0:
            raise ValueError("requires one ordinary hold marker")
        marker = drops[0]
        lane = marker.column
        spans = [(h,t) for (c,h),t in geometry.holds.items() if c == lane]
        missed = [m.row for m in timeline.markers if m.kind == "miss" and
                  m.note_type == 2 and m.column == lane]
        if (len(missed) != 1 or any(h <= marker.row <= t for h,t in spans)
                or not any(h == missed[0] and t < marker.row for h,t in spans)
                or any(missed[0] < h <= marker.row for h,t in spans)
                or marker.row > max(r for _,r in geometry.anchors)
                or any(e.is_press and e.column == lane and e.nearest_row == missed[0]
                       for e in timeline.events)):
            raise ValueError("detached marker lacks a unique preceding missed hold")
        evidence["detached_marker"] = {"column":lane, "row":marker.row,
            "missed_head_row":missed[0], "ownership_confirmed":False}
    proof, offsets, misses = audit_recorded_v2(timeline,geometry,chart,v2_text,
                                    diagnostic_marker="detached_marker" in evidence)
    missed={(m.column,m.row) for m in timeline.markers if m.kind=="miss"}
    if any(not math.isfinite(e.nearest_offset_seconds) or abs(e.nearest_offset_seconds)<=.181
           for e in timeline.events if e.is_press and (e.column,e.nearest_row) in missed):
        raise ValueError("in-window press on missed head")
    if not proof["unrecorded_heads"]:
        verify_v2_inventory(timeline,geometry,v2_text)
    return proof, offsets, misses, evidence


def diagnostic_timeline(timeline, geometry, chart, v2_text):
    """Require exact chart, clock and complete typed V2 evidence before projecting."""
    proof,_,_,evidence=diagnostic_inventory(timeline,geometry,chart,v2_text)
    if proof["unrecorded_heads"]:
        raise ValueError("incomplete recorded attempt")
    evidence["v2_sha256"] = proof["v2_sha256"]
    evidence["all_event_clock"] = proof["all_event_clock"]
    if inspect_timeline(timeline,4)["backwards_events"]:
        try:
            timeline = canonicalize_cross_lane_order(timeline)
        except ValueError:
            timeline, evidence["input_order"] = chronological_candidate(timeline)
    if not ("detached_marker" in evidence or "input_order" in evidence):
        raise ValueError("no diagnostic recovery needed")
    if any(v for k,v in inspect_timeline(timeline,4).items() if k != "event_count"):
        raise ValueError(INPUT)
    return timeline,evidence


def reconstruct(root, timeline, chart, mods):
    if mirror_enabled(mods,timeline.header.modifiers):
        raise ValueError("diagnostic fallback requires unchanged lanes")
    geometry = full_geometry(chart)
    timeline,evidence = diagnostic_timeline(timeline,geometry,chart,read_score_v2(root,timeline))
    clock = clock_residuals(timeline,geometry.anchors,mine_rows=geometry.mines,
                            lift_rows=geometry.lifts)
    return timeline, geometry, clock, evidence


def simulate(root, play, timeline, chart, engine, judge):
    from .chart_variant import variant_key
    from .dan import classify_one
    from .vibro import interpret_vibro
    rate = play["rate"]
    if (timeline.header.rate != rate or timeline.header.chart_key != play["chart_key"]
            or timeline.header.score_key != play["score_key"]):
        raise ValueError("replay identity differs")
    mods = play.get("modifiers")
    candidate,geo,clock,evidence = reconstruct(root,timeline,chart,mods)
    verdict = classify_one(chart,{rate},engine)
    row = verdict["rate_verdicts"][format(rate,".15g")]
    if (verdict["od_source"].startswith("fallback") or not row["chart_dan_candidate_sides"]
            or interpret_vibro(row)["vibro_display_status"] != "clean"):
        raise ValueError("diagnostic classification unresolved")
    od = verdict["reference_od"]
    request = prepare_request(candidate,geo.notes,od,clock,chart_category=row["category"],
                              profile_modifiers=mods)
    simulation = judge.judge(request)
    if simulation.get("full_attempt") is False or simulation.get("player_dan_credit") is not None:
        raise ValueError("invalid diagnostic response")
    return dict(status="diagnostic_simulated",credit_eligible=False,player_dan_credit=None,
                simulation=simulation,r41_diagnostic=evidence,clock=clock,od=od,
                od_source=verdict["od_source"],chart_category=row["category"],
                variant_key=variant_key(chart["file_sha256"],chart["chart_index"]),
                variant_identity_scope="simulation_source",file_sha256=chart["file_sha256"],
                note_count=len(geo.notes),source_holds=len(geo.holds),source_rolls=0,
                source_mines=0,source_lift_rows=len(geo.lifts),format=chart["format"],
                geometry_policy=geo.geometry_policy,date_time=play.get("date_time"))

def recorded_diagnostic(root,play,timeline,chart,engine):
    """Publish only a covered tap estimate and verified V2 inventory, never Dan."""
    from .replay_recorded_v2 import fixed_tap_estimate
    from .replay_transform import blocked_transforms
    from .replay_clock import invalid_score_modifiers
    from .dan import classify_one
    mods=(play.get("modifiers"),timeline.header.modifiers)
    if invalid_score_modifiers(*mods) or blocked_transforms(*mods) or mirror_enabled(*mods):
        raise ValueError("diagnostic requires unchanged valid inputs")
    if (timeline.header.score_key!=play["score_key"] or timeline.header.chart_key!=play["chart_key"]
            or timeline.header.rate!=play["rate"]):
        raise ValueError("replay identity differs")
    proof,offsets,misses,evidence=diagnostic_inventory(timeline,full_geometry(chart),chart,
                                                       read_score_v2(root,timeline))
    report={k:proof[k] for k in ("source_heads","recorded_heads","unrecorded_heads",
                               "recorded_hold_heads","recorded_hold_markers","v2_sha256")}
    report.update(policy="recorded_inventory_only",credit_eligible=False,
                  physical_input_simulated=False,full_attempt=False)
    if "detached_marker" in evidence:
        report["detached_marker"]=evidence["detached_marker"]
    try:
        verdict=classify_one(chart,{play["rate"]},engine)
        if verdict["od_source"].startswith("fallback"):
            raise ValueError("reference OD unresolved")
        estimated=fixed_tap_estimate(offsets,misses,verdict["reference_od"],play["rate"])
        report["fixed_taps"]={k:estimated[k] for k in ("tap_judgments","od","accuracy_v1_percent")}
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as exc:
        report["fixed_taps_unavailable"]=str(exc)
    return report
