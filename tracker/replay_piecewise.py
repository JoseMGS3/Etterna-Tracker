"""Bounded hypotheses for piecewise clock recovery, strictly diagnostic.

Enumerate every integer event boundary in the observed transition brackets.
Test median and every combination of observed min/max plateau offsets.
This is a finite sensitivity analysis, not proof of continuous historical
clock accuracy. The raw timeline is immutable. No Dan or native score status
is changed, even if every tested per-note judgment agrees.
"""
from dataclasses import replace
from itertools import product
import math

from .replay_clock_segments import audit_clock_segments
from .replay_events import inspect_timeline
from .replay_failed_prefix import observed_prefix
from .replay_clock import clock_residuals
from .replay_judge import prepare_request
from .dan import classify_one
from .vibro import interpret_vibro

MAX_TRIALS=512


def hypotheses(evidence,event_count):
    segments=evidence["segments"]
    if not evidence["all_segments_well_supported"] or len(segments)<2:
        raise ValueError("insufficient piecewise clock support")
    if not 0<=segments[0]["first_event_index"]<=segments[-1]["last_event_index"]<event_count:
        raise ValueError("invalid piecewise clock extent")
    cuts=[range(a["last_event_index"]+1,b["first_event_index"]+1)
          for a,b in zip(segments,segments[1:])]
    if any(not len(x) for x in cuts):
        raise ValueError("invalid transition bracket")
    levels=[]
    for s in segments:
        lo,mid,hi=(s[k] for k in ("min_residual_ms","median_residual_ms","max_residual_ms"))
        if not all(map(math.isfinite,(lo,mid,hi))) or not lo<=mid<=hi or hi-lo>.1:
            raise ValueError("invalid plateau offset range")
        levels.append((lo,mid,hi))
    mid=tuple(x[1] for x in levels)
    count=math.prod(len(x) for x in cuts)*(1+math.prod(len(set((x[0],x[2]))) for x in levels))
    if count>MAX_TRIALS:
        raise ValueError("piecewise hypothesis budget exceeded")
    offsets=list(dict.fromkeys([mid,*product(*(tuple(sorted({x[0],x[2]})) for x in levels))]))
    return [(tuple(c),o) for c in product(*cuts) for o in offsets]


def project(timeline,cuts,offsets):
    if len(offsets)!=len(cuts)+1:
        raise ValueError("piecewise offset count differs")
    from bisect import bisect_right
    events=tuple(replace(e,song_seconds=e.song_seconds-offsets[bisect_right(cuts,i)]/1000)
                 for i,e in enumerate(timeline.events))
    projected=replace(timeline,events=events)
    diag=inspect_timeline(projected,4)
    if any(diag[k] for k in ("backwards_events","duplicate_presses","orphan_releases",
                              "outside_columns","outside_marker_columns")):
        raise ValueError("piecewise projected physical order incompatible")
    return projected


def diagnose_piecewise(play,timeline,geometry,chart,heads,engine,judge):
    evidence=audit_clock_segments(timeline,geometry)
    variants=hypotheses(evidence,len(timeline.events))
    verdict=classify_one(chart,{play["rate"]},engine)
    row=verdict["rate_verdicts"].get(format(play["rate"],".15g"))
    if (verdict["od_source"].startswith("fallback") or not row or
        row.get("category") not in ("rice","ln","hybrid") or
        interpret_vibro(row)["vibro_display_status"]!="clean"):
        raise ValueError("piecewise chart category/OD unresolved")
    first=None
    trials=[]
    signatures=set()
    import hashlib,json
    for cuts,offsets in variants:
        record={"cuts":list(cuts),"offsets_ms":list(offsets)}
        try:
            projected=project(timeline,cuts,offsets)
            prefix,indices,proof=observed_prefix(projected,geometry,heads,allow_recovery=True)
            clock=clock_residuals(prefix,geometry.anchors,mine_rows=geometry.mines,lift_rows=geometry.lifts)
            request=prepare_request(prefix,geometry.notes,verdict["reference_od"],clock,
                chart_category=row["category"],profile_modifiers=play.get("modifiers"))
            request["partial_note_indices"]=indices
            request["diagnostic_judgment_signature"]=True
            simulation=judge.judge(request)
            signature=simulation["diagnostic_judgment_signature"]
            fingerprint=hashlib.sha256(json.dumps([indices,signature],separators=(",",":")).encode()).hexdigest()
            signatures.add(fingerprint)
            record.update(status="simulated",selected_heads=len(indices),signature_sha256=fingerprint,
                          counts=simulation["counts"],accuracy_percent=simulation["accuracy_percent"])
            if first is None:
                first={"proof":proof,"simulation":simulation}
        except (OSError,ValueError,TypeError,KeyError,ArithmeticError,IndexError) as exc:
            record.update(status="rejected",reason=str(exc))
        trials.append(record)
    successes=sum(t["status"]=="simulated" for t in trials)
    agrees=successes==len(trials) and len(signatures)==1
    result={"policy":"piecewise_clock_sensitivity_v1","trials":trials,"trial_count":len(trials),
            "successful_trials":successes,"distinct_judgment_signatures":len(signatures),
            "all_tested_hypotheses_agree":agrees,"continuous_offset_uncertainty_proven":False,
            "edge_offset_policy":"extrapolate_first_and_last_plateau_in_hypothesis_only",
            "leading_unreferenced_events":evidence["segments"][0]["first_event_index"],
            "trailing_unreferenced_events":len(timeline.events)-1-evidence["segments"][-1]["last_event_index"],
            "raw_timestamps_modified":0,"projected_timestamps_adjusted":True,
            "historical_sync_confirmed":False,"full_attempt":False,
            "credit_eligible":False,"player_dan_credit":None}
    if agrees:
        result["conditional_partial"]=first
    return result
