"""Non-accrediting, original-chart counterfactual for explicitly invalid mods.

Native Etterna 2d706147cc4bcf95a8ceb24dc4f4129be207f803
NoteDataUtil.cpp GetTrackMapping (dance_single) and RemoveHoldNotes.
Turns are inverted in the logical key coordinates, not in time.
NoHolds restores the original hold tails for judging; no releases invented.
"""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import math
import zlib
from .replay_clock import invalid_score_modifiers, clock_residuals
from .replay_events import load_input_timeline, inspect_timeline, canonicalize_cross_lane_order
from .replay_geometry import full_geometry, validate_full_markers
from .replay_native_row_offset import _all_references_match, recover_native_row_offset
from .replay_historical_timing import read_score_v2
from .replay_inventory import audit_inventory
from .replay_judge import prepare_request
from .dan import classify_one, supported_rate
from .vibro import interpret_vibro
from .theoretical_credit import theoretical_credit_4k

ORIGINAL_LANE={None:(0,1,2,3),"Left":(2,0,3,1),"Right":(1,3,0,2),
               "NoHolds":(0,1,2,3),"FailImmediateContinue":(0,1,2,3)}


def remove_invalid_token(value, mod):
    if mod is None or not isinstance(value,str):
        return value
    return ",".join(t for t in value.split(",") if t.strip().casefold()!=mod.casefold())


def original_coordinates(timeline, mod):
    if mod not in ORIGINAL_LANE:
        raise ValueError("unsupported invalid modifier")
    lane=ORIGINAL_LANE[mod]
    diag=inspect_timeline(timeline,4)
    if diag["outside_columns"] or diag["outside_marker_columns"]:
        raise ValueError("invalid input columns")
    return replace(timeline,
        header=replace(timeline.header,modifiers=remove_invalid_token(timeline.header.modifiers,mod)),
        events=tuple(replace(e,column=lane[e.column]) for e in timeline.events),
        markers=tuple(replace(m,column=lane[m.column]) for m in timeline.markers))


def original_v2_coordinates(v2_text, mod):
    """Derive lane-projected V2 text only for corroboration; never write it."""
    lane=ORIGINAL_LANE[mod]
    out=[]
    for line in v2_text.splitlines():
        fields=line.split()
        if len(fields) not in (3,4):
            raise ValueError("unsupported projected V2 record")
        c=int(fields[2])
        if not 0<=c<4:
            raise ValueError("invalid projected V2 lane")
        fields[2]=str(lane[c])
        out.append(" ".join(fields))
    return "\n".join(out)+"\n"


def project_original(timeline, geometry, mod, heads):
    """Validate played references in original lane coordinates; preserve time.

    A NoHolds play must match the source with only ordinary holds flattened.
    The final judge still receives the ORIGINAL geometry and all its tails.
    """
    if mod not in ORIGINAL_LANE:
        raise ValueError("unsupported invalid modifier")
    lane=ORIGINAL_LANE[mod]
    if inspect_timeline(timeline,4)["outside_columns"] or inspect_timeline(timeline,4)["outside_marker_columns"]:
        raise ValueError("invalid input columns")
    played=replace(geometry,holds={}) if mod=="NoHolds" else geometry
    projected=original_coordinates(timeline,mod)
    typed={(c,r):2 if (c,r) in played.holds or (c,r) in played.rolls else 1 for c,r in played.anchors}
    if any(not 0<=c<4 for c,r in heads):
        raise ValueError("invalid recorded head column")
    observed={(lane[c],r):t for (c,r),(o,t) in heads.items()}
    recovery=None
    if observed!=typed or not _all_references_match(projected,played,0):
        recovery=recover_native_row_offset(projected,played)
        if recovery is not None:
            shift=recovery.evidence["offset_rows"]
            if {(c,r+shift):t for (c,r),t in observed.items()}!=typed:
                raise ValueError("invalid-mod translated full played inventory differs from source")
            projected=recovery.timeline
            observed=typed
    if observed!=typed:
        raise ValueError("invalid-mod full played inventory differs from source")
    if not _all_references_match(projected,played,0):
        raise ValueError("invalid-mod typed played references differ")
    validate_full_markers(projected,played)
    errors=[]
    for e in projected.events:
        if e.nearest_row<0:
            continue
        k=e.column,e.nearest_row
        expected=played.anchors.get(k)
        if expected is None:
            expected=played.row_clock.seconds(e.nearest_row/48)
        residual=(e.song_seconds-e.nearest_offset_seconds*projected.header.rate+
                  projected.header.global_offset*projected.header.rate-expected)*1000
        if not math.isfinite(residual) or abs(residual)>1:
            raise ValueError("invalid-mod all-event clock exceeds 1ms")
        errors.append(abs(residual))
    if not errors:
        raise ValueError("invalid-mod empty reference clock")
    diag=inspect_timeline(projected,4)
    edge_proof=None
    if any(diag[k] for k in ("backwards_events","orphan_releases","duplicate_presses","held_at_end")):
        try:
            projected=canonicalize_cross_lane_order(projected)
            after=inspect_timeline(projected,4)
            if any(after[k] for k in ("orphan_releases","duplicate_presses","held_at_end")):
                raise ValueError("unsupported input sequence")
        except ValueError as prior:
            from .replay_edges import recover_isolated_edges
            try:
                projected,edge_proof=recover_isolated_edges(projected,geometry.notes)
            except ValueError:
                raise prior
    proof={"all_event_references":len(errors),"max_abs_ms":max(errors),
           "played_to_original_lanes":list(lane),
           "original_hold_tails_restored":mod=="NoHolds"}
    if edge_proof is not None:
        proof["input_edge_recovery"]=edge_proof
    if recovery is not None:
        proof["native_row_offset_recovery"]=recovery.evidence
    return projected,played,proof


def recover_projected_source(root,timeline,chart,geometry,mod,v2_text,prior):
    """Retry existing historical source proofs in original lane coordinates.

    Full typed V2 and the original all-event clock remain required. Do not
    silently use source difficulty if historical endpoints change shape.
    """
    if mod not in ("Left","Right"):
        raise ValueError(prior)
    from .replay_historical_timing import recover_historical_sm, recover_osu_exact_tap_hold_collision
    from .replay_quick_recovery import recover_osu_typed_source, recover_constant_osu
    from .replay_cache_inventory import recover_cache_inventory
    from .replay_msvc_sort import MSVC_POLICY
    mapped=original_coordinates(timeline,mod)
    mapped_v2=original_v2_coordinates(v2_text,mod)
    _,mapped_heads=audit_inventory(mapped,mapped_v2)
    methods=[]
    if chart["format"]=="sm" and geometry is not None:
        methods.append(("historical_sm",lambda:recover_historical_sm(mapped,geometry,chart,mapped_v2)))
    if chart["format"]=="osu":
        methods.extend([
            ("typed_osu_stable",lambda:recover_osu_typed_source(mapped,chart,mapped_v2,sort_policy="stable")),
            ("typed_osu_msvc",lambda:recover_osu_typed_source(mapped,chart,mapped_v2,sort_policy=MSVC_POLICY)),
            ("constant_osu",lambda:recover_constant_osu(root,mapped,chart,mapped_v2)),
            ("exact_osu_collision",lambda:recover_osu_exact_tap_hold_collision(mapped,chart,mapped_v2)),
            ("cache_inventory",lambda:recover_cache_inventory(root,mapped,chart,mapped_v2))])
    failures=[]
    for name,run in methods:
        try:
            candidate,_,history=run()
            projected,played,proof=project_original(mapped,candidate,None,mapped_heads)
        except (OSError,ValueError,TypeError,KeyError,ArithmeticError,IndexError) as exc:
            failures.append({"method":name,"reason":str(exc)})
            continue
        original=sorted(tuple(n) for n in chart["notes"])
        recovered=sorted(tuple(n) for n in candidate.notes)
        comparable=len(original)==len(recovered) and bool(original)
        if comparable:
            delta=min(n[1] for n in recovered)-min(n[1] for n in original)
            comparable=all(c==cc and (t is None)==(tt is None) and
                           abs(h+delta-hh)<=1.000001 and
                           (t is None or abs(t+delta-tt)<=1.000001)
                           for (c,h,t),(cc,hh,tt) in zip(original,recovered))
        proof.update(played_to_original_lanes=list(ORIGINAL_LANE[mod]),
                     historical_source_recovery=history,
                     historical_recovery_method=name,
                     prior_failure=prior,historical_trials_failed=failures,
                     source_difficulty_geometry_comparable=comparable)
        return projected,played,candidate,proof
    raise ValueError(prior+"; historical recovery: "+("; ".join(
        f["method"]+": "+f["reason"] for f in failures) or "no applicable method"))


def evaluate_invalid(root,play,chart,engine,judge):
    """Fail closed; the caller always retains native status invalid."""
    from .replay_rice_pilot import geometry_modifiers
    path=play["replay_paths"].get("InputDataCompressed")
    compressed=bool(path)
    path=path or play["replay_paths"].get("InputData")
    if not path:
        raise ValueError("InputData unavailable")
    path=Path(path).resolve(strict=True)
    if not path.is_relative_to(Path(root).resolve()/"Save"):
        raise ValueError("input outside Save")
    timeline=load_input_timeline(path,SimpleNamespace(**play),compressed=compressed)
    blocked=invalid_score_modifiers(play.get("modifiers"),timeline.header.modifiers)
    outside=not supported_rate(play["rate"])
    if (outside and (not math.isfinite(play["rate"]) or play["rate"]<=0)):
        raise ValueError("invalid played rate")
    if len(blocked)>1 or (blocked and blocked[0] not in ORIGINAL_LANE) or (not blocked and not outside):
        raise ValueError("supported invalidating modifier or out-of-range rate required")
    mod=blocked[0] if blocked else None
    reason=" + ".join(([mod] if mod else [])+(["rate_outside_interval"] if outside else []))
    if invalid_score_modifiers(play.get("modifiers"))!=blocked or invalid_score_modifiers(timeline.header.modifiers)!=blocked:
        raise ValueError("profile and replay modifier evidence differs")
    mods=remove_invalid_token(play.get("modifiers"),mod)
    if geometry_modifiers(mods,remove_invalid_token(timeline.header.modifiers,mod)):
        raise ValueError("additional geometry modifier unsupported")
    if not chart or chart.get("source_ambiguous") or chart.get("od_ambiguous"):
        raise ValueError("original chart unavailable or ambiguous")
    if chart.get("chart_key")!=timeline.header.chart_key or timeline.header.rate!=play["rate"]:
        raise ValueError("original chart/rate identity differs")
    v2_text=read_score_v2(root,timeline)
    inventory,heads=audit_inventory(timeline,v2_text)
    geometry=None
    try:
        geometry=full_geometry(chart)
        projected,played,proof=project_original(timeline,geometry,mod,heads)
    except ValueError as prior:
        if str(prior)=="same-lane input timestamps go backwards":
            raise
        projected,played,geometry,proof=recover_projected_source(
            root,timeline,chart,geometry,mod,v2_text,str(prior))
    proof.update(geometry_max_delta_ms=geometry.head_delta_ms,
                 geometry_tail_max_delta_ms=geometry.tail_delta_ms)
    clock=clock_residuals(projected,played.anchors,mine_rows=played.mines,lift_rows=played.lifts)
    verdict=classify_one(chart,{play["rate"]},engine,theoretical_rates=outside)
    rate_label=format(play["rate"],".15g")
    row=verdict["rate_verdicts"].get(rate_label)
    if outside and not row:
        raise ValueError(verdict["rate_errors"].get(rate_label,"exact theoretical rate unavailable"))
    if outside and (row.get("theoretical_rate") is not True or row.get("classifier_rate")!=play["rate"]):
        raise ValueError("exact played rate not corroborated")
    if (verdict["od_source"].startswith("fallback") or not row or
            not row.get("chart_dan_candidate_sides") or
            interpret_vibro(row)["vibro_display_status"]!="clean"):
        raise ValueError("original chart reference Dan/OD unresolved")
    od=verdict["reference_od"]
    category=row["category"]
    request=prepare_request(projected,geometry.notes,od,clock,chart_category=category,
                            profile_modifiers=mods,theoretical_rate=outside)
    simulation=judge.judge(request)
    result={"policy":"invalid_rate_original_chart_v1" if outside else "invalid_modifier_original_chart_v1",
            "invalidating_modifier":mod,"exclusion_reason":reason,"played_rate":play["rate"],
            "outside_credit_interval":outside,
            "file_sha256":chart["file_sha256"],"original_chart_key":chart["chart_key"],
            "chart_index":chart["chart_index"],
            "chart_category":category,"od":od,"od_source":verdict["od_source"],
            "raw_chart_dan":row["primary"]["raw_dan"],"recorded_inventory":inventory,
            "geometry_evidence":proof,"simulation":simulation,
            "credit_eligible":False,"player_dan_credit":None}
    if outside:
        result["theoretical_rate_evidence"]={"classifier_rate":row["classifier_rate"],
            "replay_rate":simulation["rate"],"msd":row["msd"],
            "upstream_revision":row["upstream_revision"]}
    from .replay_judge import attach_rice_tiles
    attach_rice_tiles(result,verdict,row,judge)
    if proof.get("source_difficulty_geometry_comparable") is False:
        result.update(theoretical_dan_credit=None,theoretical_dan_credit_range=None,
                      reason="historical geometry difficulty not independently certified")
    elif category in ("rice","ln"):
        side="rc" if category=="rice" else "ln"
        credit=theoretical_credit_4k(chart_dan=row["primary"]["raw_dan"],side=side,
            simulation=simulation,primary_tile=result.get("rice_tile_evidence",{}).get("primary_tile"),
            od_assigned=True,full_attempt=True,exclusion_reason=reason)
        result.update(theoretical_dan_credit=credit["theoretical_dan_credit"],
                      theoretical_dan_credit_range=credit["theoretical_dan_credit_range"],
                      credit_formula=credit)
    else:
        from .hybrid_credit import evaluate_hybrid_sides
        try:
            evidence=evaluate_hybrid_sides(verdict,row,request,simulation,judge,exclusion_reason=reason)
        except (OSError,ValueError,TypeError,KeyError,AttributeError,ArithmeticError) as exc:
            result.update(theoretical_dan_credit=None,theoretical_dan_credit_range=None,
                          reason="hybrid side assignment unavailable: "+str(exc))
        else:
            result["hybrid_side_evidence"]=evidence
            result["theoretical_dan_by_side"]={side:item["credit_formula"] for side,item in
                evidence["sides"].items() if "credit_formula" in item}
            primary=evidence["primary_side"]
            formula=result["theoretical_dan_by_side"].get(primary)
            result.update(theoretical_dan_credit=(formula or {}).get("theoretical_dan_credit"),
                          theoretical_dan_credit_range=(formula or {}).get("theoretical_dan_credit_range"),
                          hybrid_primary_side=primary)
            if formula is not None:
                result["credit_formula"]=formula
            else:
                result["reason"]=evidence["unavailable_sides"].get(primary,
                    evidence["sides"].get(primary,{}).get("unavailable","primary Hybrid credit unavailable"))
    return result


def evaluate_invalid_sources(root,play,chart,candidates,engine,judge):
    """Recover invalid-mod candidates independently; never issue actual credit.

    Unresolved alternatives stay in the audit. A selected what-if is not
    evidence that its historical source was the one played.
    """
    if chart and not chart.get("source_ambiguous") and not chart.get("od_ambiguous"):
        return evaluate_invalid(root,play,chart,engine,judge)
    if not candidates:
        raise ValueError("original chart unavailable or ambiguous")
    from .chart_variant import variant_key
    from .replay_variant_trials import select_best_accuracy
    trials, failures, seen = [], [], set()
    for candidate in candidates:
        key=variant_key(candidate["file_sha256"],candidate["chart_index"])
        if key in seen:
            continue
        seen.add(key)
        source=dict(candidate,variants=[],source_ambiguous=False,od_ambiguous=False)
        try:
            result=evaluate_invalid(root,play,source,engine,judge)
        except (OSError,ValueError,TypeError,KeyError,ArithmeticError,EOFError,zlib.error) as exc:
            failures.append({"variant_key":key,"reason":str(exc)})
            continue
        trials.append(dict(result,variant_key=key))
    if not trials:
        return {"policy":"invalid_modifier_ambiguous_source_v1",
                "source_identity_resolved":False,"credit_eligible":False,
                "player_dan_credit":None,"theoretical_dan_credit":None,
                "theoretical_dan_credit_range":None,"variant_trials":[],
                "variant_failures":sorted(failures,key=lambda t:t["variant_key"]),
                "reason":"no fully validated invalid-mod candidate"}
    semantics={(t["chart_category"],t["od"],t["simulation"]["total_judgments"])
               for t in trials}
    audit={"variant_trials":sorted(trials,key=lambda t:t["variant_key"]),
           "variant_failures":sorted(failures,key=lambda t:t["variant_key"]),
           "source_identity_resolved":False}
    if len(semantics)!=1:
        return dict(audit,policy="invalid_modifier_ambiguous_source_v1",
                    credit_eligible=False,player_dan_credit=None,
                    theoretical_dan_credit=None,theoretical_dan_credit_range=None,
                    reason="incomparable counterfactual candidate semantics")
    if len(trials)==1:
        selected=trials[0]
        selection={"tie_breaker":"only_validated_counterfactual",
                   "variant_key":selected["variant_key"]}
    else:
        adapted=[dict(t,status="simulated",
                      clock={"global_corrected_max_abs_ms":t["geometry_evidence"]["max_abs_ms"]},
                      geometry_max_delta_ms=t["geometry_evidence"]["geometry_max_delta_ms"],
                      geometry_tail_max_delta_ms=t["geometry_evidence"]["geometry_tail_max_delta_ms"])
                 for t in trials]
        selection=select_best_accuracy({"variant_simulations":adapted,
                                       "source_identity_resolved":False})
        selected=next(t for t in trials if t["variant_key"]==selection["variant_key"])
        selection={k:v for k,v in selection.items() if k!="selected_trial"}
    return dict(selected,**audit,variant_selection=selection,
                policy="invalid_modifier_ambiguous_source_v1")
