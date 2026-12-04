"""Non-accrediting alternatives for incompatible native input histories.

The original timeline, source assignments and recorded V2 evidence remain
untouched. Sorting within a lane is a hypothesis, never native history proof.
"""
from dataclasses import replace
from collections import defaultdict
import math

from .replay_events import inspect_timeline
from .replay_clock import clock_residuals
from .replay_geometry import validate_full_markers
from .replay_judge import prepare_request
from .replay_failed_prefix import judge_partial
from .replay_inventory import audit_inventory


def chronological_candidate(timeline):
    before=inspect_timeline(timeline,4)
    if (not before["backwards_events"] or any(before[k] for k in
            ("duplicate_presses","orphan_releases","outside_columns",
             "outside_marker_columns","held_at_end"))):
        raise ValueError("chronological hypothesis requires complete alternating file-order keys")
    seen=set()
    for e in timeline.events:
        k=e.column,e.song_seconds
        if not math.isfinite(e.song_seconds) or k in seen:
            raise ValueError("nonfinite or tied same-lane input time")
        seen.add(k)
    order=sorted(range(len(timeline.events)),key=lambda i:timeline.events[i].song_seconds)
    candidate=replace(timeline,events=tuple(timeline.events[i] for i in order))
    after=inspect_timeline(candidate,4)
    if any(after[k] for k in ("backwards_events","duplicate_presses",
            "orphan_releases","outside_columns","outside_marker_columns","held_at_end")):
        raise ValueError("chronological order does not preserve alternating key state")
    lane_moves=0
    for c in range(4):
        original=[i for i,e in enumerate(timeline.events) if e.column==c]
        new=[i for i in order if timeline.events[i].column==c]
        lane_moves+=sum(a!=b for a,b in zip(original,new))
    return candidate,{"policy":"chronological_input_hypothesis_v1",
        "source_event_count":len(order),"reordered_positions":sum(i!=j for i,j in enumerate(order)),
        "same_lane_reordered_positions":lane_moves,"timestamps_modified":0,
        "events_added":0,"events_removed":0,"historical_order_confirmed":False,
        "credit_eligible":False,"player_dan_credit":None}


def diagnose_incompatible(play,timeline,geometry,chart,v2_text,proof,verdict,row,engine,judge):
    if (proof.get("source_chart_key")!=timeline.header.chart_key or
            proof.get("source_sha256")!=chart["file_sha256"] or
            proof.get("credit_eligible") is not False or
            proof.get("all_event_clock",{}).get("max_abs_ms",math.inf)>1):
        raise ValueError("verified V2 source and clock required")
    if chart.get("source_ambiguous") or chart.get("od_ambiguous"):
        raise ValueError("incompatible input source not unique")
    if proof["policy"]=="recorded_full_judgment_inventory_v1":
        try:
            candidate,evidence=chronological_candidate(timeline)
            validate_full_markers(candidate,geometry)
            clock=clock_residuals(candidate,geometry.anchors,mine_rows=geometry.mines,
                                  lift_rows=geometry.lifts)
            request=prepare_request(candidate,geometry.notes,verdict["reference_od"],clock,
                       chart_category=row["category"],profile_modifiers=play.get("modifiers"))
            sim=judge.judge(request)
            return dict(evidence,simulation=sim,chart_category=row["category"],
                        od=verdict["reference_od"],full_attempt=True,
                        historical_performance_confirmed=False)
        except (ValueError,OSError,TypeError,KeyError,ArithmeticError,IndexError) as exc:
            prior=str(exc)
    elif proof["policy"]=="recorded_partial_prefix_v1":
        prior="recorded timeline ends before chart completion"
    else:
        raise ValueError("unsupported recorded inventory policy")
    _,heads=audit_inventory(timeline,v2_text)
    partial=judge_partial(play,timeline,chart,geometry,heads,
        {"policy":"incompatible_input_verified_source_v1"},engine,judge,allow_recovery=True)
    result={"policy":"incompatible_input_observed_prefix_v1","prior_failure":prior,
            "partial":partial,"full_attempt":False,"historical_performance_confirmed":False,
            "credit_eligible":False,"player_dan_credit":None}
    if proof["policy"]=="recorded_full_judgment_inventory_v1":
        from .replay_suffix import diagnose_suffix
        try:
            result["post_conflict_suffix"]=diagnose_suffix(
                play,timeline,geometry,proof,verdict,row,partial,judge)
        except (OSError,ValueError,TypeError,KeyError,ArithmeticError,IndexError) as exc:
            result["post_conflict_suffix_unavailable"]=str(exc)
    return result
