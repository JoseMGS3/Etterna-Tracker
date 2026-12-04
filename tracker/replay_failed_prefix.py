"""Diagnostic-only simulation of a physically observed prefix of a failed play."""
from dataclasses import replace
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
import math

from .dan import classify_one, supported_rate
from .replay_clock import clock_residuals, invalid_score_modifiers
from .replay_events import load_input_timeline, inspect_timeline, canonicalize_cross_lane_order
from .replay_geometry import full_geometry, validate_full_markers
from .replay_historical_timing import read_score_v2
from .replay_inventory import audit_inventory
from .replay_native_row_offset import _all_references_match, _source_note_type, recover_native_row_offset
from .replay_judge import prepare_request
from .vibro import interpret_vibro


def safe_neutral_prefix(timeline):
    """Keep the last neutral boundary before the first inconsistent key history.

    Cross-lane sorting is allowed only inside the retained prefix. A later
    out-of-order event can constrain the observation boundary, never extend it.
    """
    previous={}
    down=set()
    cut=len(timeline.events)
    neutral=0
    for i,e in enumerate(timeline.events):
        p=previous.get(e.column)
        if p is not None and e.song_seconds<p[1]:
            cut=p[0]
            break
        if not 0<=e.column<4 or (e.column in down)==e.is_press:
            cut=i
            break
        if e.is_press:
            down.add(e.column)
        else:
            down.remove(e.column)
        previous[e.column]=(i,e.song_seconds)
    down=set()
    for i,e in enumerate(timeline.events[:cut],1):
        if e.is_press:
            down.add(e.column)
        else:
            down.remove(e.column)
        if not down:
            neutral=i
    if not neutral:
        raise ValueError("no clean recorded neutral boundary before input fault")
    prefix=replace(timeline,events=timeline.events[:neutral])
    prefix=canonicalize_cross_lane_order(prefix)
    omitted=timeline.events[neutral:]
    end=min([prefix.events[-1].song_seconds]+[e.song_seconds for e in omitted])
    return prefix,neutral,end,{"policy":"clean_neutral_prefix_before_input_fault_v1",
                              "first_fault_cut_index":cut,"omitted_events":len(omitted),
                              "earliest_omitted_song_seconds":min((e.song_seconds for e in omitted),default=None)}


def reference_clock_spread(timeline):
    """Source-independent evidence against a single static replay clock.

    Repeated references to one native row should give the same inferred
    reference time. A spread above 2 ms plus text rounding cannot fit a
    static clock within the existing 1 ms per-event tolerance. This
    diagnostic never fits offsets or rewrites input timestamps.
    """
    by_row=defaultdict(list)
    for e in timeline.events:
        if e.nearest_row<0:
            continue
        value=e.song_seconds-e.nearest_offset_seconds*timeline.header.rate
        if not math.isfinite(value):
            raise ValueError("nonfinite reference time")
        by_row[e.nearest_row].append(value)
    spreads={row:(max(values)-min(values))*1000
             for row,values in by_row.items() if len(values)>1}
    inconsistent=sorted(row for row,spread in spreads.items() if spread>2.002)
    return {"policy":"static_reference_clock_spread_v1",
            "rows_with_repeated_references":len(spreads),
            "inconsistent_rows":len(inconsistent),
            "max_spread_ms":max(spreads.values(),default=0.),
            "example_rows":inconsistent[:10]}


def validate_partial_source(timeline,geometry,heads,*,allow_recovery=False):
    """Validate every recorded reference; never infer unplayed heads."""
    proof={}
    if not _all_references_match(timeline,geometry,0):
        if not allow_recovery:
            raise ValueError("partial replay typed references differ")
        recovery=recover_native_row_offset(timeline,geometry)
        if recovery is None:
            from .replay_native_row_offset import _matches_note
            examples=[{"column":e.column,"row":e.nearest_row,"type":e.note_type,
                       "subtype":e.note_subtype,"time":e.song_seconds}
                      for e in timeline.events if e.nearest_row>=0 and
                      not _matches_note(geometry,e.column,e.nearest_row,e.note_type,e.note_subtype)][:6]
            raise ValueError("partial replay typed references differ; examples="+str(examples))
        shift=recovery.evidence["offset_rows"]
        timeline=recovery.timeline
        heads={(c,r+shift):v for (c,r),v in heads.items()}
        proof["native_row_offset_recovery"]=recovery.evidence
    if any(_source_note_type(geometry,k) is None or
           _source_note_type(geometry,k)[0]!=typ for k,(_,typ) in heads.items()):
        raise ValueError("recorded failed heads differ from source")
    if allow_recovery:
        errors=[]
        h=timeline.header
        for e in timeline.events:
            if e.nearest_row<0:
                continue
            k=e.column,e.nearest_row
            expected=geometry.anchors.get(k)
            if expected is None:
                if geometry.row_clock is None:
                    raise ValueError("partial reference clock missing")
                expected=geometry.row_clock.seconds(e.nearest_row/48)
            residual=(e.song_seconds-e.nearest_offset_seconds*h.rate+
                      h.global_offset*h.rate-expected)*1000
            if not math.isfinite(residual) or abs(residual)>1:
                raise ValueError("partial recovered all-event clock exceeds 1ms; "
                    f"lane={e.column}, row={e.nearest_row}, residual_ms={residual:.6f}, "
                    f"song_offset={h.song_offset:.6f}, rate={h.rate:.6f}")
            errors.append(abs(residual))
        if not errors:
            raise ValueError("partial recovered reference clock empty")
        proof["all_event_clock"]={"references":len(errors),"max_abs_ms":max(errors)}
    try:
        validate_full_markers(timeline,geometry)
    except ValueError as prior:
        if not allow_recovery:
            raise
        # Source-independent audit_inventory already checked the exact X/H
        # multiset and V2 hit offsets. Only V2-confirmed missed ordinary
        # holds with exclusively outside-window presses can own expiry H.
        presses=defaultdict(list)
        for e in timeline.events:
            if e.is_press and e.nearest_row>=0:
                presses[e.column,e.nearest_row].append(e)
        early=frozenset(k for k,(o,typ) in heads.items() if
            o==1 and typ==2 and k in geometry.holds and presses[k] and
            all(e.note_type==2 and e.note_subtype==0 and
                abs(e.nearest_offset_seconds)>.181 for e in presses[k]))
        if not early:
            raise
        marker_diag={}
        validate_full_markers(timeline,geometry,diagnostics=marker_diag,
                              corroborated_early_misses=early)
        used={(r["column"],r["head_row"]) for r in marker_diag.get("hold_marker_associations",[])
              if any(c.get("head_press_nonhit_v2") and c["head_row"]==r["head_row"]
                     for c in r["miss_candidates"])}
        if used!=early:
            raise ValueError("partial early hold overlap not fully explained") from prior
        proof["early_hold_miss_corroboration"]={"policy":"partial_v2_outside_window_hold_miss_v1",
                    "heads":[list(k) for k in sorted(early)],
                    "hold_associations":marker_diag["hold_marker_associations"]}
    return timeline,heads,proof


def observed_prefix(timeline, geometry, heads, *, allow_recovery=False, source_proof=None, short_guard=False):
    """Pair chart heads by lane and choose only complete, observed components.

    All chart objects remain in the judge request, including future objects.
    Only the specified note indices contribute to reported partial accuracy.
    Never manufacture a release for a failed play that ended with keys held.
    """
    if geometry.rolls and not allow_recovery:
        raise ValueError("partial roll semantics not verified")
    timeline,heads,recovery_proof=validate_partial_source(timeline,geometry,heads,
                                                         allow_recovery=allow_recovery)
    diag=inspect_timeline(timeline,4)
    try:
        if diag["backwards_events"]:
            timeline=canonicalize_cross_lane_order(timeline)
            diag=inspect_timeline(timeline,4)
        if any(diag[k] for k in ("duplicate_presses","orphan_releases",
                                 "outside_columns","outside_marker_columns")):
            raise ValueError("partial input state inconsistent")
        down=set()
        neutral=0
        for i,e in enumerate(timeline.events,1):
            if e.is_press:
                down.add(e.column)
            else:
                down.remove(e.column)
            if not down:
                neutral=i
        if not neutral:
            raise ValueError("no recorded neutral input boundary")
        prefix=replace(timeline,events=timeline.events[:neutral])
        observed_song_end=prefix.events[-1].song_seconds
    except ValueError:
        if not allow_recovery:
            raise
        from .replay_edges import recover_failed_preroll
        try:
            kept,edge=recover_failed_preroll(timeline,geometry.notes)
        except ValueError:
            prefix,neutral,observed_song_end,order_proof=safe_neutral_prefix(timeline)
            recovery_proof["input_prefix_recovery"]=order_proof
        else:
            prefix,selected,proof=observed_prefix(kept,geometry,heads,
                allow_recovery=True,source_proof=source_proof,short_guard=short_guard)
            proof.update(recovery_proof,input_edge_recovery=edge)
            return prefix,selected,proof
    h=timeline.header
    observed_end=(observed_song_end+h.global_offset*h.rate)*1000
    # One second in the slower of chart and play time is deliberately
    # conservative. The worker separately verifies its actual judge windows.
    # Pinned judge miss window is at most 188*rate+0.5 ms;
    # 500*max(1,rate,1/rate) also covers twice that window and
    # the worker independently enforces its actual OD-specific bound.
    guard=(500 if short_guard else 1000)*max(1.,h.rate,1./h.rate)
    lanes=defaultdict(list)
    rows=defaultdict(list)
    for i,(c,start,end) in enumerate(geometry.notes):
        lanes[c].append((start,i))
    for (c,row),seconds in geometry.anchors.items():
        rows[c].append((seconds*1000,row))
    indices={}
    for c in set(lanes)|set(rows):
        notes=sorted(lanes[c])
        anchors=sorted(rows[c])
        if len(notes)!=len(anchors):
            raise ValueError("partial lane head counts differ")
        for (start,i),(ms,row) in zip(notes,anchors):
            delta=abs(start-ms)
            if not math.isfinite(delta):
                raise ValueError("partial source head pairing not finite")
            if delta>1.000001:
                # OSU raw endpoints are independently quantized by the
                # full-geometry validator. Check the specific local row.
                quant=geometry.local_row_quantization.get("heads",{})
                valid_local=(allow_recovery and geometry.row_clock is not None
                    and geometry.geometry_policy in ("osu_local_row_quantization","osu_typed_source_v2_v1")
                    and quant.get("count")==len(geometry.notes)
                    and quant.get("over_half_local_row")==0)
                if valid_local:
                    neighbor=row-1 if ms>start and row>0 else row+1
                    bound=abs(geometry.row_clock.seconds(neighbor/48)*1000-ms)/2
                    valid_local=delta<=bound+.001
                if valid_local:
                    recovery_proof["head_pairing_policy"]="verified_osu_half_local_row_v1"
                else:
                    # prepare_cached_geometry independently checks every
                    # endpoint with the native float row mapper and matches
                    # its lane-ordered original and playback object lists.
                    cached=source_proof or {}
                    hd=cached.get("heads",{})
                    valid_cache=(allow_recovery and
                        geometry.geometry_policy=="osu_cached_timing_float32_v1" and
                        cached.get("policy")==geometry.geometry_policy and
                        cached.get("source_heads")==len(geometry.notes) and
                        cached.get("verified_endpoints")==len(geometry.notes)+len(geometry.holds) and
                        hd.get("count")==len(geometry.notes) and
                        isinstance(hd.get("max_abs_ms"),(int,float)) and
                        math.isfinite(hd["max_abs_ms"]) and
                        delta<=hd["max_abs_ms"]+.000001)
                    if not valid_cache:
                        raise ValueError("partial source head pairing exceeds 1ms")
                    recovery_proof["head_pairing_policy"]="verified_cache_endpoint_mapping_v1"
            indices[i]=(c,row)
    # A missing earlier recorded head is not assumed to be a miss. End the
    # selected prefix at the first such head or the observation boundary.
    boundary=observed_end-guard
    unrecorded=[geometry.notes[i][1] for i,k in indices.items() if k not in heads]
    if unrecorded:
        boundary=min(boundary,min(unrecorded))
    # Do not split chords or include an unfinished hold. Repeatedly move the
    # boundary before any hold crossing it until every included note ended.
    while True:
        crossing=[start for _,start,end in geometry.notes
                  if start<boundary and end is not None and end>=boundary]
        if not crossing:
            break
        boundary=min(crossing)
    selected=[i for i,(_,start,end) in enumerate(geometry.notes)
              if start<boundary and indices[i] in heads
              and (end is None or end<boundary)]
    if not selected:
        if allow_recovery and not short_guard and "input_prefix_recovery" not in recovery_proof:
            return observed_prefix(timeline,geometry,heads,allow_recovery=True,
                source_proof=source_proof,short_guard=True)
        raise ValueError("no fully observed failed-play prefix; "
                         f"first_head_ms={min(n[1] for n in geometry.notes):.6f}, "
                         f"observed_end_ms={observed_end:.6f}, guard_ms={guard:.6f}, "
                         f"boundary_ms={boundary:.6f}, recorded_heads={len(heads)}")
    if len(selected)==len(geometry.notes):
        # A failed play can have all heads recorded, but this path is still
        # diagnostic and must not present a full-attempt Dan.
        complete=True
    else:
        complete=False
    if geometry.rolls:
        if any(geometry.notes[i][2] is not None for i,k in indices.items() if k in geometry.rolls):
            raise ValueError("partial roll not represented as tap head")
        recovery_proof["roll_policy"]="flattened_roll_heads_only_v1"
        recovery_proof["selected_roll_heads"]=sum(indices[i] in geometry.rolls for i in selected)
    return prefix,selected,{"policy":"failed_observed_prefix_v1",**recovery_proof,
                            "observed_end_ms":observed_end,"guard_ms":guard,
                            "prefix_boundary_ms":boundary,
                            "recorded_events_used":neutral,
                            "unreleased_suffix_events":len(timeline.events)-neutral,
                            "selected_heads":len(selected),"source_heads":len(geometry.notes),
                            "all_source_heads_selected":complete}


def simulate_failed(root,play,chart,candidates,engine,judge):
    from .replay_rice_pilot import geometry_modifiers
    if not supported_rate(play["rate"]):
        raise ValueError("failed play rate unsupported")
    path=play["replay_paths"].get("InputDataCompressed")
    compressed=bool(path)
    path=path or play["replay_paths"].get("InputData")
    if not path:
        raise ValueError("InputData unavailable")
    path=Path(path).resolve(strict=True)
    if not path.is_relative_to(Path(root).resolve()/"Save"):
        raise ValueError("input outside Save")
    t=load_input_timeline(path,SimpleNamespace(**play),compressed=compressed)
    if invalid_score_modifiers(play.get("modifiers"),t.header.modifiers) or geometry_modifiers(play.get("modifiers"),t.header.modifiers):
        raise ValueError("failed play geometry modifier unsupported")
    inventory,heads=audit_inventory(t,read_score_v2(root,t))
    resolution={}
    try:
        if not chart or chart.get("source_ambiguous") or chart.get("od_ambiguous"):
            if not candidates or any(c.get("stale_cache_alias_paths") for c in candidates):
                raise ValueError("failed play source unresolved")
            from .replay_recovery import prepare_candidates,resolve_candidates
            source,geometry=resolve_candidates(prepare_candidates(candidates),t,resolution,play=play)
        else:
            source,geometry=chart,full_geometry(chart)
        return judge_partial(play,t,source,geometry,heads,resolution,engine,judge)
    except (ValueError,OSError,TypeError,KeyError,ArithmeticError,IndexError) as prior:
        return recover_failed(root,play,t,chart,candidates,heads,engine,judge,str(prior))


def judge_partial(play,t,chart,geometry,heads,resolution,engine,judge,*,allow_recovery=False,diagnostic_signature=False):
    if chart.get("chart_key")!=t.header.chart_key:
        raise ValueError("failed play source key differs")
    prefix,indices,proof=observed_prefix(t,geometry,heads,allow_recovery=allow_recovery,
                                        source_proof=resolution.get("source_proof"))
    clock=clock_residuals(prefix,geometry.anchors,mine_rows=geometry.mines,lift_rows=geometry.lifts)
    verdict=classify_one(chart,{play["rate"]},engine)
    row=verdict["rate_verdicts"].get(format(play["rate"],".15g"))
    if (verdict["od_source"].startswith("fallback") or not row or
        row.get("category") not in ("rice","ln","hybrid") or
        interpret_vibro(row)["vibro_display_status"]!="clean"):
        raise ValueError("failed play category/OD unresolved")
    request=prepare_request(prefix,geometry.notes,verdict["reference_od"],clock,
                            chart_category=row["category"],profile_modifiers=play.get("modifiers"))
    request["partial_note_indices"]=indices
    if diagnostic_signature:
        request["diagnostic_judgment_signature"]=True
    simulation=judge.judge(request)
    return dict(proof,source_resolution=resolution,file_sha256=chart["file_sha256"],
                chart_category=row["category"],od=verdict["reference_od"],
                simulation=simulation,full_attempt=False,credit_eligible=False,
                player_dan_credit=None,theoretical_dan_credit=None)


def recover_failed(root,play,t,chart,candidates,heads,engine,judge,prior):
    """Retry deterministic source models without changing successful v2 paths."""
    from .replay_msvc_sort import MSVC_POLICY
    from .replay_cached_timing import prepare_cached_geometry,prepare_native_float_geometry
    from .replay_partial_timing import ssc_header_candidates,translate_origin
    def cached_header(source,source_rows=False):
        geo,evidence=prepare_cached_geometry(root,source,source_rows=source_rows)
        shifted,proof=translate_origin(geo,evidence["cache_song_offset"],t.header.song_offset)
        return shifted,dict(evidence,historical_header_origin=proof,
                            cache_song_offset=t.header.song_offset,
                            original_cache_song_offset=evidence["cache_song_offset"])
    sources=[chart] if chart and not chart.get("source_ambiguous") and not chart.get("od_ambiguous") else candidates or []
    failures=[]
    successes=[]
    seen=set()
    for c in sources:
        key=c["file_sha256"],c["chart_index"]
        if key in seen:
            continue
        seen.add(key)
        source=dict(c,variants=[],source_ambiguous=False,od_ambiguous=False)
        methods=[("ordinary_geometry",lambda: (full_geometry(source),{}))]
        if source["format"]=="osu":
            methods.extend([
                ("msvc_geometry",lambda:(full_geometry(source,sort_policy=MSVC_POLICY),{})),
                ("cached_geometry",lambda:prepare_cached_geometry(root,source)),
                ("cached_source_rows",lambda:prepare_cached_geometry(root,source,source_rows=True)),
                ("cached_header_origin",lambda:cached_header(source)),
                ("cached_source_rows_header_origin",lambda:cached_header(source,True)),
                ("native_forward_float",lambda:prepare_native_float_geometry(root,source)),
                ("native_forward_float_source_rows",lambda:prepare_native_float_geometry(root,source,source_rows=True))])
        if source["format"]=="ssc":
            try:
                for geo,evidence in ssc_header_candidates(source,t):
                    label="ssc_header_"+evidence.get("timing_object","unknown")
                    if geo is None:
                        failures.append({"file_sha256":key[0],"method":label,"reason":evidence["failure"]})
                    else:
                        methods.append((label,lambda g=geo,e=evidence:(g,e)))
            except (ValueError,OSError,TypeError,KeyError,ArithmeticError,IndexError) as exc:
                failures.append({"file_sha256":key[0],"method":"ssc_header_candidates","reason":str(exc)})
        source_successes=[]
        for method,run in methods:
            try:
                geo,evidence=run()
                if "cache_song_offset" in evidence and abs(t.header.song_offset-evidence["cache_song_offset"])>.00000051:
                    raise ValueError("partial cache header offset differs")
                # Only cache-proven endpoint mappings can exceed the
                # ordinary source head-pairing threshold.
                if source.get("key_source")=="osu_native_key_stable_v1":
                    from .replay_discovery import osu_key_candidates
                    import hashlib
                    raw=Path(source["path"]).read_bytes()
                    if hashlib.sha256(raw).hexdigest()!=source["file_sha256"]:
                        raise ValueError("discovered source changed")
                    modes=osu_key_candidates(raw.decode("utf-8-sig")).get(t.header.chart_key)
                    if not modes or modes!=source.get("discovery_lift_modes"):
                        raise ValueError("discovered source key not reproduced")
                    # This is a diagnostic candidate, not historical identity.
                    # Every recorded reference and marker must still pass the
                    # partial-source validator, including the all-event clock.
                    evidence=dict(evidence,discovered_partial_key_verified=True)
                out=judge_partial(play,t,source,geo,heads,
                      {"policy":"failed_recovery_candidate_v1","method":method,"source_proof":evidence},
                      engine,judge,allow_recovery=True)
            except (ValueError,OSError,TypeError,KeyError,ArithmeticError,IndexError) as exc:
                failures.append({"file_sha256":key[0],"method":method,"reason":str(exc)})
                continue
            source_successes.append((key,geo,out))
            if not method.startswith("ssc_header_"):
                break
        successes.extend(source_successes)
    if not successes:
        spread=reference_clock_spread(t)
        detail=("")
        if spread["inconsistent_rows"]:
            detail=("; nonstationary_reference_clock: "
                    f"{spread['inconsistent_rows']} rows exceed 2.002 ms; "
                    f"max_spread_ms={spread['max_spread_ms']:.6f}; "
                    f"example_rows={spread['example_rows']}; "
                    "synchronization history unavailable")
        raise ValueError(prior+"; recovery: "+("; ".join(
            f["method"]+": "+f["reason"] for f in failures) or "no known source")+detail)
    first=successes[0]
    if any(g!=first[1] or out["od"]!=first[2]["od"] or
           out["chart_category"]!=first[2]["chart_category"] or
           out["simulation"]!=first[2]["simulation"] for _,g,out in successes[1:]):
        raise ValueError(prior+"; distinct validated failed-play source candidates")
    chosen=min(successes,key=lambda x:(x[0][0],str(x[0][1])))[2]
    chosen["recovery_audit"]={"prior_failure":prior,"failed_trials":failures,
                             "successful_source_count":len(successes),
                             "historical_identity_confirmed":False}
    return chosen
