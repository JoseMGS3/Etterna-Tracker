"""Pilot real-profile Rice replay simulations; no player Dan credit.

Only taps and roll heads (mines ignored), one unambiguous source,
clock audit <=1ms, balanced inputs,
native-valid passed scores and clean played-rate Dan verdicts. This is a
diagnostic, not proof of historical chart identity or osu! client parity.
"""
import argparse
from collections import Counter, defaultdict
from contextlib import nullcontext
import hashlib
import json
import math
from pathlib import Path
import sys
import time
from types import SimpleNamespace
import zlib

from .__main__ import import_profile
from .dan import (DanEngine, CachedDanEngine, DanStateCache, classify_one,
                  default_dan_engine, supported_rate, chart_source)
from .profile import discover_profiles
from .replay_clock import (source_anchors, clock_residuals,
                           invalid_score_modifiers, row_offset_clock_decomposition)
from .replay_events import load_input_timeline
from .replay_judge import ReplayJudge, prepare_request, UPSTREAM_REV
from .replay_osu_clock import sections, native_stoi
from .vendor import chart_loader as loader
from .vendor.stepmania_timing import note_row
from .vibro import interpret_vibro

from .replay_transform import BLOCKED_TRANSFORMS, blocked_transforms, mirror_enabled, mirrored_geometry

SCHEMA = "replay-rice-pilot-v3"
REFERENCE_ODS = (8, 8.5, 9)
# Legacy source recovery callers still reject all transformed coordinates;
# only the explicitly verified full simulation/plot paths admit Mirror.
TRANSFORMS = BLOCKED_TRANSFORMS | {"mirror"}

def geometry_modifiers(*strings):
    from .replay_transform import tokens
    return sorted(set().union(*(tokens(v) for v in strings)) & TRANSFORMS)


def compare_heads(notes, anchors):
    """Pair every head in lane order, not just the successful replay hits."""
    if not notes or len(notes) != len(anchors):
        raise ValueError("head count differs from row geometry")
    if any(t is not None for _, _, t in notes):
        raise ValueError("pilot requires pure taps")
    original = sorted((c, h) for c, h, _ in notes)
    row_clock = sorted((c, ms * 1000) for (c, _), ms in anchors.items())
    if any(c != rc for (c, _), (rc, _) in zip(original, row_clock)):
        raise ValueError("lane head counts differ")
    diffs = [abs(h - rh) for (_, h), (_, rh) in zip(original, row_clock)]
    if any(not math.isfinite(d) or d > 1.000001 for d in diffs):
        raise ValueError("chart head geometry differs by over 1ms")
    return max(diffs)


def simfile_roll_rows(rows):
    """Preserve source roll identity; reject normal holds and malformed pairs."""
    active, rolls, mines = {}, {}, set()
    for beat, symbols in rows:
        if len(symbols) != 4 or any(s not in "01M43" for s in symbols.upper()):
            raise ValueError("pilot requires taps/mines/rolls (no lifts or normal holds)")
        row = note_row(beat)
        for col, symbol in enumerate(symbols.upper()):
            key = (col, row)
            if symbol == "M":
                if key in mines:
                    raise ValueError("duplicate source mine row")
                mines.add(key)
            elif symbol == "4":
                if col in active:
                    raise ValueError("overlapping rolls")
                active[col] = row
            elif symbol == "3":
                if col not in active:
                    raise ValueError("orphan roll tail")
                start = active.pop(col)
                if row <= start or (col, start) in rolls:
                    raise ValueError("invalid roll span")
                rolls[col, start] = row
            elif symbol == "1" and col in active:
                raise ValueError("tap overlaps roll")
    if active:
        raise ValueError("unclosed roll")
    return mines, rolls


def flatten_roll_heads(notes, anchors, rolls):
    """Verify head type correspondence in lane order before removing tails."""
    original = sorted(notes, key=lambda n: (n[0], n[1]))
    rows = sorted(anchors, key=lambda k: (k[0], anchors[k]))
    if len(original) != len(rows) or not rolls.keys() <= anchors.keys():
        raise ValueError("roll/head geometry differs from import")
    for (c, _, tail), key in zip(original, rows):
        if c != key[0] or (tail is not None) != (key in rolls):
            raise ValueError("roll head type differs from import")
    flattened = [(c, h, None) for c, h, _ in original]
    return flattened, compare_heads(flattened, anchors)


def pure_tap_geometry(chart):
    if chart.get("source_ambiguous") or chart.get("od_ambiguous"):
        raise ValueError("ambiguous chart source")
    if chart.get("warnings") or chart.get("zero_duration_holds"):
        raise ValueError("chart normalization warnings")
    notes = chart["notes"]
    kind, original, _, _ = chart_source(chart)
    mine_rows, rolls = set(), {}
    if kind == "original_osu":
        if any(t is not None for _, _, t in notes):
            raise ValueError("pilot requires pure osu taps")
        lines = sections(original).get("HitObjects", [])
        if not lines or len(lines) != len(set(lines)):
            raise ValueError("duplicate or missing osu hit objects")
        raw = []
        for line in lines:
            fields = line.split(",")
            if len(fields) < 5 or native_stoi(fields[3]) != 1:
                raise ValueError("pilot requires plain osu taps")
            x, h = native_stoi(fields[0]), native_stoi(fields[2])
            if not 0 <= x < 512:
                raise ValueError("invalid osu lane")
            raw.append((x // 128, h, None))
        if sorted(raw) != sorted(tuple(n) for n in notes):
            raise ValueError("original osu note geometry differs from import")
    else:
        data = loader.load_chart_file(Path(chart["path"]))
        matches = [c for c in data["charts"] if c["index"] == chart["chart_index"]]
        if len(matches) != 1:
            raise ValueError("chart index unresolved")
        mine_rows, rolls = simfile_roll_rows(
            loader._parse_sm_rows(matches[0]["note_data"]))
    anchors = source_anchors(chart)
    if mine_rows.intersection(anchors):
        raise ValueError("source mine overlaps playable head")
    _, maximum = flatten_roll_heads(notes, anchors, rolls)
    # SM/SSC: evaluate the unrounded row clock rather than integer-ms
    # normalization. OSU: retain original hit-object times (no fitted shift).
    if kind == "original_osu":
        judge_notes = notes
    else:
        judge_notes = [(c, t * 1000, None) for (c, _), t in anchors.items()]
    judge_notes = sorted(judge_notes, key=lambda n: (n[1], n[0]))
    if hashlib.sha256(Path(chart["path"]).read_bytes()).hexdigest() != chart["file_sha256"]:
        raise ValueError("chart changed during geometry validation")
    return anchors, judge_notes, maximum, mine_rows, rolls


def validate_markers(timeline, anchors, mine_rows, rolls=None):
    """Ignore verified mine and roll-body markers; never invent input."""
    rolls = rolls or {}
    ignored = 0
    for marker in timeline.markers:
        key = (marker.column, marker.row)
        if marker.kind == "mine":
            if key not in mine_rows:
                raise ValueError("unmatched mine marker")
            ignored += 1
        elif marker.kind == "miss":
            if key not in anchors:
                raise ValueError("unmatched miss marker")
        elif marker.kind == "hold_drop":
            # Native subtype 1 is Roll. Only accept markers inside a
            # verified roll span in the same lane. No tail/body judgment.
            if marker.note_subtype != 1 or not any(
                c == marker.column and start <= marker.row <= end
                for (c, start), end in rolls.items()
            ):
                raise ValueError("unmatched or non-roll hold marker")
        else:
            raise ValueError("unsupported replay marker")
    return ignored


def reject_native(play):
    if play.get("valid") is not True:
        return "native validity not confirmed"
    grade = play.get("grade")
    if not grade or str(grade).casefold().endswith(("failed", "nofd")):
        return "passed grade not confirmed"
    if not supported_rate(play["rate"]):
        return "unsupported rate"
    return None


def excluded_source_evidence(report,play):
    ck=play["chart_key"]
    chart=report["charts"].get(ck)
    candidates=report.get("replay_candidates",{}).get(ck,[])
    def describe(c):
        return {**{k:c.get(k) for k in ("format","file_sha256","chart_index","path",
                   "stepstype","source_ambiguous","od_ambiguous","key_source")},
                "note_count":len(c.get("notes") or []),
                "stale_cache_alias_paths":c.get("stale_cache_alias_paths",[])}
    return {"chart_status":play.get("chart_status"),
            "chart_issues":report.get("chart_issues",{}).get(ck,[]),
            "cache_stepstypes":play.get("non_4k_stepstypes",[]),
            "source":describe(chart) if chart else None,
            "candidates":[describe(c) for c in candidates]}


def pilot(report, root, engine, judge, *, limit=0, reference_only=False,
          selected_keys=None, full=False):
    if full:
        from .replay_geometry import (full_geometry, osu_lifts_disabled,
                                      validate_full_markers, GeometryMismatch)
        lifts_disabled = osu_lifts_disabled(root)
    plays = report["scores"]
    rates = defaultdict(set)
    for p in plays:
        rates[p["chart_key"]].add(p["rate"])
    results, geometries, verdicts, candidate_cache = {}, {}, {}, {}
    alternate_geometries = {}
    cached_geometries = {}
    simulated = 0
    for play in plays:
        sk, ck, rate = play["score_key"], play["chart_key"], play["rate"]
        if selected_keys and sk not in selected_keys:
            continue
        result = {"chart_key": ck, "rate": rate, "song": play.get("song"),
                  "pack": play.get("pack"), "status": "pending",
                  "player_dan_credit": None}
        results[sk] = result
        raw_timeline = None
        try:
            from .replay_inventory import non_4k_scope
            try:
                scope=non_4k_scope(root,play)
            except (OSError,ValueError,TypeError,KeyError,ArithmeticError,EOFError,zlib.error):
                scope=None
            if scope is not None:
                result.update(status="ignored_non_4k",reason="outside 4K scope",
                              credit_eligible=False,scope_evidence=scope)
                continue
            blocked = invalid_score_modifiers(play.get("modifiers"))
            if blocked:
                result.update(status="invalid", invalid_modifiers=blocked, credit_eligible=False)
                if full:
                    from .replay_invalid_theory import evaluate_invalid_sources
                    try:
                        result["theoretical_dan"]=evaluate_invalid_sources(
                            root,play,report["charts"].get(ck),
                            report.get("replay_candidates",{}).get(ck),engine,judge)
                    except (OSError,ValueError,TypeError,KeyError,ArithmeticError,EOFError,zlib.error) as exc:
                        result["theoretical_dan_unavailable"]=str(exc)
                        result["excluded_source_evidence"]=excluded_source_evidence(report,play)
                        if "same-lane input timestamps" in str(exc):
                            from .replay_inventory import attach_inventory
                            try:
                                attach_inventory(root,play,result)
                            except (OSError,ValueError,TypeError,KeyError,ArithmeticError,EOFError,zlib.error) as audit_exc:
                                result["recorded_inventory_failure"]=str(audit_exc)
                continue
            transforms = blocked_transforms(play.get("modifiers"))
            if transforms:
                result.update(status="invalid", invalid_modifiers=transforms, credit_eligible=False,
                              reason="Incompatible chart transformation")
                continue
            if full and str(play.get("grade") or "").strip().casefold() in ("failed","grade_failed"):
                result.update(status="failed", reason="native grade Failed",
                              native_grade=play.get("grade"), credit_eligible=False)
                from .replay_inventory import attach_inventory
                try:
                    attach_inventory(root,play,result)
                except (OSError,ValueError,TypeError,KeyError,ArithmeticError,EOFError,zlib.error) as exc:
                    result["recorded_inventory_failure"]=str(exc)
                    result["excluded_source_evidence"]=excluded_source_evidence(report,play)
                else:
                    if play.get("chart_status")=="non_4k":
                        result["partial_simulation_unavailable"]="non-4K chart outside replay judge scope"
                        continue
                    from .replay_failed_prefix import simulate_failed
                    try:
                        result["partial_simulation"]=simulate_failed(root,play,
                            report["charts"].get(ck),report.get("replay_candidates",{}).get(ck),engine,judge)
                    except (OSError,ValueError,TypeError,KeyError,ArithmeticError,EOFError,zlib.error) as exc:
                        result["partial_simulation_unavailable"]=str(exc)
                        result["excluded_source_evidence"]=excluded_source_evidence(report,play)
                        if "nonstationary_reference_clock" in str(exc):
                            from .replay_clock_segments import audit_failed_clock_segments
                            try:
                                result["reference_clock_segments"]=audit_failed_clock_segments(
                                    root,play,report["charts"].get(ck))
                            except (OSError,ValueError,TypeError,KeyError,ArithmeticError,IndexError,EOFError,zlib.error) as audit_exc:
                                result["reference_clock_segments_unavailable"]=str(audit_exc)
                            else:
                                from .replay_clock_segments import load_failed_clock_source
                                from .replay_piecewise import diagnose_piecewise
                                try:
                                    source=report["charts"].get(ck)
                                    t,g,heads=load_failed_clock_source(root,play,source)
                                    result["piecewise_clock_diagnostic"]=diagnose_piecewise(
                                        play,t,g,source,heads,engine,judge)
                                except (OSError,ValueError,TypeError,KeyError,ArithmeticError,IndexError,EOFError,zlib.error) as audit_exc:
                                    result["piecewise_clock_diagnostic_unavailable"]=str(audit_exc)
                continue
            native = reject_native(play)
            diagnostic_only = False
            if full and native == "native validity not confirmed":
                # HighScore.cpp Init defaults true; only genuinely absent
                # fields inherit that default. Explicit false/malformed values
                # may be simulated for diagnosis, never as eligible scores.
                if play.get("valid") is None and play.get("valid_field_present") is False:
                    result["native_validity_policy"] = "native_default_missing_field"
                else:
                    diagnostic_only = True
                    result["native_validity_policy"] = ("explicit_false" if play.get("valid") is False
                                                        else "missing_or_malformed")
                    result["credit_eligible"] = False
                native = reject_native(dict(play, valid=True))
            if native:
                if native == "unsupported rate":
                    result.update(status="invalid", credit_eligible=False)
                    if full:
                        from .replay_inventory import attach_inventory
                        try:
                            attach_inventory(root,play,result)
                        except (OSError,ValueError,TypeError,KeyError,ArithmeticError,EOFError,zlib.error) as exc:
                            result["recorded_inventory_failure"]=str(exc)
                        from .replay_invalid_theory import evaluate_invalid_sources
                        try:
                            result["theoretical_dan"]=evaluate_invalid_sources(
                                root,play,report["charts"].get(ck),
                                report.get("replay_candidates",{}).get(ck),engine,judge)
                        except (OSError,ValueError,TypeError,KeyError,ArithmeticError,EOFError,zlib.error) as exc:
                            result["theoretical_dan_unavailable"]=str(exc)
                raise ValueError(native)
            if limit and simulated >= limit:
                result["status"] = "not_selected"
                continue
            if reference_only and rate != 1:
                result["status"] = "not_selected"
                continue
            path = play["replay_paths"].get("InputDataCompressed")
            compressed = bool(path)
            if not path and full:
                path = play["replay_paths"].get("InputData")
                if path:
                    result["input_source"] = "uncompressed"
            if not path:
                raise ValueError("compressed InputData unavailable")
            path = Path(path).resolve()
            if not path.is_relative_to(root / "Save"):
                raise ValueError("input path outside Save")
            timeline = load_input_timeline(path, SimpleNamespace(**play), compressed=compressed)
            raw_timeline = timeline
            if full:
                from .replay_events import inspect_timeline, canonicalize_cross_lane_order
                diag = inspect_timeline(timeline, 4)
                if any(diag[k] for k in diag if k != "event_count"):
                    result["input_diagnostic"] = diag
                if diag["backwards_events"]:
                    try:
                        timeline = canonicalize_cross_lane_order(timeline)
                        result["input_order_policy"] = "stable_cross_lane_timestamp_merge"
                    except ValueError as exc:
                        # Keep the existing validation gate; expose the reason.
                        result["input_order_recovery_failure"] = str(exc)
            mods = (play.get("modifiers"), timeline.header.modifiers)
            blocked = invalid_score_modifiers(*mods)
            if blocked:
                result.update(status="invalid", invalid_modifiers=blocked, credit_eligible=False)
                continue
            transforms = blocked_transforms(*mods)
            if transforms:
                result.update(status="invalid", invalid_modifiers=transforms, credit_eligible=False,
                              reason="Incompatible chart transformation")
                continue
            mirror = mirror_enabled(*mods)
            if mirror and not full:
                raise ValueError("Mirror requires full geometry validation")
            chart = report["charts"].get(ck)
            chosen_geometry = None
            geometry_key = ck
            candidates = report.get("replay_candidates", {}).get(ck)
            # Stale cache paths may be omitted only for an explicitly
            # non-creditable diagnostic trial; never establish eligibility.
            if candidates and any(c.get("stale_cache_alias_paths") for c in candidates):
                if diagnostic_only and play.get("valid") is False:
                    result["stale_cache_alias_diagnostic"]=sorted({
                        p for c in candidates for p in c.get("stale_cache_alias_paths",[])})
                else:
                    candidates=None
            if mirror and (not chart or chart.get("source_ambiguous") or chart.get("od_ambiguous")):
                raise ValueError("Mirror requires an unambiguous current chart source")
            if full and candidates and (not chart or chart.get("source_ambiguous") or chart.get("od_ambiguous")):
                from .replay_recovery import prepare_candidates, resolve_candidates
                if ck not in candidate_cache:
                    try:
                        candidate_cache[ck] = prepare_candidates(candidates)
                    except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
                        candidate_cache[ck] = str(exc)
                prepared = candidate_cache[ck]
                if isinstance(prepared, str):
                    result["source_candidate_failure"] = prepared
                    raise ValueError("ambiguous chart source")
                try:
                    chart, chosen_geometry = resolve_candidates(prepared, timeline, result, play=play)
                except ValueError as exc:
                    if str(exc) == "ambiguous chart source: no candidate passes clock":
                        from .replay_quick_recovery import resolve_diagnostic_sources
                        try:
                            chart,chosen_geometry,_ = resolve_diagnostic_sources(
                                root,timeline,candidates,play,result)
                        except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as failure:
                            result["diagnostic_source_failure"] = str(failure)
                            raise exc from failure
                        diagnostic_only = True
                        result["credit_eligible"] = False
                    else:
                        if (str(exc) != "ambiguous chart source: multiple distinct candidates pass clock"
                                or diagnostic_only or reference_only or limit):
                            raise
                        # Each isolated trial traverses the ordinary pilot again,
                        # including source, clock, marker, input, OD and judge gates.
                        # Single-candidate trials cannot recurse into this branch.
                        from .replay_variant_trials import collect_variant_trials, select_best_accuracy
                        trials = []
                        for candidate, _, _ in prepared:
                            isolated = {"scores":[p for p in plays if p["chart_key"]==ck],
                                        "charts":{},
                                        "replay_candidates":{ck:[candidate]},
                                        "chart_issues":report.get("chart_issues",{})}
                            outcome = pilot(isolated,root,engine,judge,
                                            full=True,selected_keys={sk})
                            trials.append((candidate,outcome["scores"][sk]))
                        try:
                            ranges = collect_variant_trials(trials)
                        except ValueError as failure:
                            result["variant_trial_failure"] = str(failure)
                            raise exc from failure
                        selection=select_best_accuracy(ranges)
                        selected=selection["selected_trial"]
                        # This is the chosen displayed performance, not a
                        # verified historical identity or issued player credit.
                        result.update(status="simulated_ambiguous_variant",
                                      variant_evidence=ranges,
                                      variant_selection={k:v for k,v in selection.items()
                                                         if k!="selected_trial"},
                                      selected_simulation=selected["simulation"],
                                      selected_raw_dan=selected["raw_dan"],
                                      selected_variant_key=selected["variant_key"],
                                      selected_chart_category=selected["chart_category"],
                                      selected_od=selected["od"],
                                      policy_selected_for_future_credit=True,
                                      credit_eligible=False)
                        continue
                if (chart.get("key_source") == "osu_native_key_stable_v1"
                        and "diagnostic_source_recovery" not in result):
                    from .replay_discovery import verify_discovered_replay
                    _, evidence = verify_discovered_replay(chart, chosen_geometry, timeline)
                    result["discovered_chart"] = evidence
                geometry_key = (ck, chart["file_sha256"], chart["chart_index"])
                if "diagnostic_source_recovery" in result:
                    # Historical geometry is score-specific, never cache
                    # it under the ordinary chart/variant key.
                    geometry_key = ("diagnostic_source",sk,geometry_key)
            if not chart:
                if full:
                    result["chart_status"] = play.get("chart_status")
                    result["chart_issues"] = report.get("chart_issues", {}).get(ck, [])
                    # Missing sources are not actionable replay defects.
                    # Unresolved native candidates remain technical failures,
                    # except diagnostic-only scores without an eligible source.
                    if diagnostic_only:
                        result.update(status="diagnostic_pending", credit_eligible=False)
                    elif play.get("chart_status") == "missing_chart" and not candidates:
                        result.update(status="unavailable_chart", credit_eligible=False)
                if result["status"]=="unavailable_chart":
                    from .replay_inventory import attach_inventory
                    try:
                        attach_inventory(root,play,result)
                    except (OSError,ValueError,TypeError,KeyError,ArithmeticError,EOFError,zlib.error) as exc:
                        result["recorded_inventory_failure"]=str(exc)
                raise ValueError("chart unavailable")
            if full:
                result.update(format=chart["format"], file_sha256=chart["file_sha256"],
                              chart_name=chart.get("chart_name"), description=chart.get("description"),
                              difficulty=chart.get("difficulty"), date_time=play.get("date_time"),
                              wife_score=play.get("wife_score"))
            if chosen_geometry is not None:
                geometries[geometry_key] = chosen_geometry
            if geometry_key not in geometries:
                try:
                    geometries[geometry_key] = (full_geometry(chart)
                                      if full else pure_tap_geometry(chart))
                except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as exc:
                    # Keep measured geometry failures, not traceback frames.
                    geometries[geometry_key] = (exc.with_traceback(None) if full and
                                     isinstance(exc, GeometryMismatch) else str(exc))
            geometry = geometries[geometry_key]
            if mirror:
                if isinstance(geometry, (str, GeometryMismatch)):
                    raise ValueError(str(geometry))
                geometry = mirrored_geometry(geometry)
                # Never recover ambiguous historical geometry or alter physical
                # events in order to make a Mirror score eligible.
                from .replay_origin import clock_passes
                from .replay_events import inspect_timeline
                mirror_clock = clock_residuals(timeline, geometry.anchors,
                                               mine_rows=geometry.mines, lift_rows=geometry.lifts)
                result["clock"] = mirror_clock
                diagnostics = {}
                try:
                    validate_full_markers(timeline, geometry, diagnostics=diagnostics)
                finally:
                    result.update(diagnostics)
                if not clock_passes(mirror_clock):
                    raise ValueError("Mirror clock diagnostic not passed")
                if any(v for k,v in inspect_timeline(timeline,4).items() if k!="event_count"):
                    raise ValueError("unsupported input sequence")
                chosen_geometry = geometry
                result["geometry_transform"] = "mirror_4k_v1"
            # Preserve all v7 successes (including historical diagnostic-only
            # recovery). Attempt a deterministic alternate only on failure.
            historical_clock = None
            if full and chart["format"] == "osu" and chosen_geometry is None:
                from .replay_origin import clock_passes, recover_historical_osu_origin
                from .replay_msvc_sort import MSVC_POLICY
                from .replay_osu_alternate import verify_alternate_osu
                base_clock = None
                base_ok = False
                if not isinstance(geometry, (str, GeometryMismatch)):
                    base_clock = clock_residuals(timeline, geometry.anchors,
                                                 mine_rows=geometry.mines, lift_rows=geometry.lifts)
                    historical_clock = base_clock
                    if not clock_passes(base_clock):
                        try:
                            recovered, audit, evidence = recover_historical_osu_origin(timeline, geometry)
                        except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
                            result["historical_origin_failure"] = str(exc)
                        else:
                            geometry, historical_clock = recovered, audit
                            result["historical_origin"] = evidence
                            result["historical_origin_base_clock"] = base_clock
                            result["credit_eligible"] = False
                            diagnostic_only = True
                            base_ok = True
                    else:
                        try:
                            validate_full_markers(timeline, geometry)
                        except ValueError:
                            pass
                        else:
                            base_ok = True
                if not base_ok:
                    if geometry_key not in alternate_geometries:
                        try:
                            alternate_geometries[geometry_key] = full_geometry(
                                chart, sort_policy=MSVC_POLICY)
                        except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as exc:
                            alternate_geometries[geometry_key] = str(exc)
                    alternate = alternate_geometries[geometry_key]
                    try:
                        if isinstance(alternate, str):
                            raise ValueError(alternate)
                        if not isinstance(geometry, (str, GeometryMismatch)) and alternate == geometry:
                            raise ValueError("alternate osu geometry unchanged")
                        audit, evidence = verify_alternate_osu(timeline, alternate)
                    except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
                        result["alternate_osu_failure"] = str(exc)
                    else:
                        geometry, historical_clock = alternate, audit
                        result["alternate_osu_timing"] = evidence
                        if base_clock is not None:
                            result["alternate_osu_base_clock"] = base_clock
                    if "alternate_osu_timing" not in result:
                        from .replay_cached_timing import prepare_cached_geometry, verify_cached_replay
                        if geometry_key not in cached_geometries:
                            try:
                                cached_geometries[geometry_key] = prepare_cached_geometry(root,chart)
                            except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as exc:
                                cached_geometries[geometry_key] = str(exc)
                        try:
                            cached = cached_geometries[geometry_key]
                            if isinstance(cached,str):
                                raise ValueError(cached)
                            candidate,proof = cached
                            try:
                                audit,evidence = verify_cached_replay(timeline,candidate,proof)
                            except ValueError as prior:
                                if (str(prior) not in ("alternate osu press reference differs",
                                                       "alternate osu miss reference differs")
                                        or proof.get("precision_recovery")
                                        or not proof.get("source_playback_head_row_difference")):
                                    raise
                                # Generate the alternate from source and cache only.
                                # Keep the existing model first for historical replays.
                                alt_key = ("source_rows", geometry_key)
                                if alt_key not in cached_geometries:
                                    try:
                                        cached_geometries[alt_key] = prepare_cached_geometry(
                                            root,chart,source_rows=True)
                                    except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as exc:
                                        cached_geometries[alt_key] = str(exc)
                                alternate = cached_geometries[alt_key]
                                try:
                                    if isinstance(alternate,str):
                                        raise ValueError(alternate)
                                    other,other_proof = alternate
                                    audit,evidence = verify_cached_replay(timeline,other,other_proof)
                                except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
                                    result["cached_source_rows_failure"] = str(exc)
                                    raise prior from None
                                candidate = other
                        except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
                            result["cached_osu_failure"] = str(exc)
                        else:
                            geometry,historical_clock = candidate,audit
                            result["cached_osu_timing"] = evidence
            # Last-resort corroborated MSVC candidate: never displace an
            # existing successful path or grant credit from V2.
            if (full and chart["format"] == "osu" and chosen_geometry is None
                    and not base_ok and "alternate_osu_timing" not in result
                    and "cached_osu_timing" not in result):
                candidate = alternate_geometries.get(geometry_key)
                if candidate is not None and not isinstance(candidate, (str, GeometryMismatch)):
                    from .replay_historical_timing import read_score_v2, verify_msvc_v2
                    try:
                        audit, evidence = verify_msvc_v2(
                            timeline, candidate, chart, read_score_v2(root,timeline))
                    except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
                        result["native_v2_miss_failure"] = str(exc)
                    else:
                        geometry,historical_clock = candidate,audit
                        result["native_v2_miss_corroboration"] = evidence
                        result["credit_eligible"] = False
                        diagnostic_only = True
            if (full and chart["format"] == "osu" and isinstance(geometry,str)
                    and geometry == "osu native row overlap or collision"):
                from .replay_historical_timing import read_score_v2, recover_osu_exact_tap_hold_collision
                try:
                    recovered,audit,evidence = recover_osu_exact_tap_hold_collision(
                        timeline,chart,read_score_v2(root,timeline))
                except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
                    result["osu_exact_collision_failure"] = str(exc)
                else:
                    geometry,historical_clock = recovered,audit
                    result["osu_exact_collision_recovery"] = evidence
                    result["credit_eligible"] = False
                    diagnostic_only = True
            if (full and chart["format"] == "osu" and chosen_geometry is None
                    and not base_ok and "alternate_osu_timing" not in result
                    and "cached_osu_timing" not in result
                    and "native_v2_miss_corroboration" not in result
                    and "osu_exact_collision_recovery" not in result):
                from .replay_quick_recovery import recover_constant_osu
                from .replay_historical_timing import read_score_v2
                try:
                    recovered,audit,evidence = recover_constant_osu(
                        root,timeline,chart,read_score_v2(root,timeline))
                except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
                    result["constant_osu_recovery_failure"] = str(exc)
                else:
                    geometry,historical_clock = recovered,audit
                    result["constant_osu_recovery"] = evidence
                    diagnostic_only = True
                    result["credit_eligible"] = False
            if (full and chart["format"] == "osu" and isinstance(geometry,str)
                    and geometry == "chart normalization warnings"):
                from .replay_quick_recovery import recover_zero_duration_osu
                from .replay_historical_timing import read_score_v2
                try:
                    recovered,audit,evidence = recover_zero_duration_osu(
                        root,timeline,chart,read_score_v2(root,timeline))
                except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
                    result["zero_duration_osu_failure"] = str(exc)
                else:
                    geometry,historical_clock = recovered,audit
                    result["zero_duration_osu_recovery"] = evidence
                    diagnostic_only = True
                    result["credit_eligible"] = False
            if (full and chart["format"] == "sm" and isinstance(geometry,str)
                    and geometry == "chart normalization warnings"):
                from .replay_quick_recovery import recover_orphan_sm_tails
                from .replay_historical_timing import read_score_v2
                try:
                    recovered,audit,evidence = recover_orphan_sm_tails(
                        timeline,chart,read_score_v2(root,timeline))
                except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
                    result["orphan_sm_tail_failure"] = str(exc)
                else:
                    geometry,historical_clock = recovered,audit
                    result["orphan_sm_tail_recovery"] = evidence
                    diagnostic_only = True
                    result["credit_eligible"] = False
            if (full and chart["format"] == "osu" and chosen_geometry is None
                    and not base_ok and not any(k in result for k in (
                        "alternate_osu_timing","cached_osu_timing",
                        "native_v2_miss_corroboration","osu_exact_collision_recovery",
                        "constant_osu_recovery","zero_duration_osu_recovery"))):
                from .replay_cache_inventory import recover_cache_inventory
                from .replay_historical_timing import read_score_v2
                try:
                    recovered,audit,evidence = recover_cache_inventory(
                        root,timeline,chart,read_score_v2(root,timeline))
                except (OSError, ValueError, TypeError, KeyError, ArithmeticError, IndexError) as exc:
                    result["cache_inventory_recovery_failure"] = str(exc)
                else:
                    geometry,historical_clock = recovered,audit
                    result["cache_inventory_recovery"] = evidence
                    result["credit_eligible"] = False
                    diagnostic_only = True
            if full and isinstance(geometry, GeometryMismatch):
                result["geometry_diagnostic"] = geometry.diagnostics
                if geometry.anchors is not None:
                    result["rejected_geometry_clock"] = clock_residuals(
                        timeline, geometry.anchors, mine_rows=geometry.mines,
                        lift_rows=geometry.lifts)
                raise ValueError(str(geometry))
            if isinstance(geometry, str):
                raise ValueError(geometry)
            if full and chart["format"] == "osu" and chosen_geometry is not None:
                from .replay_origin import clock_passes, recover_historical_osu_origin
                base_clock = clock_residuals(timeline, geometry.anchors,
                                             mine_rows=geometry.mines, lift_rows=geometry.lifts)
                historical_clock = base_clock
                if not clock_passes(base_clock):
                    try:
                        recovered, audit, evidence = recover_historical_osu_origin(timeline, geometry)
                    except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
                        result["historical_origin_failure"] = str(exc)
                    else:
                        geometry, historical_clock = recovered, audit
                        result["historical_origin"] = evidence
                        result["historical_origin_base_clock"] = base_clock
                        result["credit_eligible"] = False
                        diagnostic_only = True
            if (full and chart["format"] == "sm" and chosen_geometry is None
                    and "orphan_sm_tail_recovery" not in result):
                from .replay_origin import clock_passes
                current_clock = clock_residuals(
                    timeline,geometry.anchors,mine_rows=geometry.mines,lift_rows=geometry.lifts)
                current_ok = clock_passes(current_clock)
                if current_ok:
                    try:
                        validate_full_markers(timeline,geometry)
                    except ValueError:
                        current_ok = False
                if not current_ok:
                    from .replay_historical_timing import read_score_v2, recover_historical_sm
                    try:
                        recovered,audit,evidence = recover_historical_sm(
                            timeline,geometry,chart,read_score_v2(root,timeline))
                    except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
                        result["historical_sm_failure"] = str(exc)
                    else:
                        geometry,historical_clock = recovered,audit
                        result["historical_sm_timing"] = evidence
                        result["historical_sm_base_clock"] = current_clock
                        result["credit_eligible"] = False
                        diagnostic_only = True
                if not current_ok and "historical_sm_timing" not in result:
                    from .replay_cache_inventory import recover_cache_inventory
                    try:
                        recovered,audit,evidence = recover_cache_inventory(
                            root,timeline,chart,read_score_v2(root,timeline))
                    except (OSError, ValueError, TypeError, KeyError, ArithmeticError, IndexError) as exc:
                        result["cache_inventory_recovery_failure"] = str(exc)
                    else:
                        geometry,historical_clock = recovered,audit
                        result["cache_inventory_recovery"] = evidence
                        result["credit_eligible"] = False
                        diagnostic_only = True
            if full:
                anchors, notes = geometry.anchors, geometry.notes
                maximum, mine_rows, rolls = geometry.head_delta_ms, geometry.mines, geometry.rolls
                result["geometry_tail_max_delta_ms"] = geometry.tail_delta_ms
                result["geometry_policy"] = geometry.geometry_policy
                result["geometry_max_delta_ms"] = maximum
                if geometry.local_row_quantization:
                    field = ("decimal_truncation" if geometry.geometry_policy == "simfile_decimal_truncation_v1"
                             else "local_row_quantization")
                    result[field] = geometry.local_row_quantization
                # A failed marker remains pending; expose its row distances.
                marker_diagnostics = {}
                try:
                    marker_counts = validate_full_markers(
                        timeline, geometry, diagnostics=marker_diagnostics)
                except ValueError as marker_error:
                    # Try full V2 corroboration only for an H ownership failure.
                    # Ordinary successes, timestamps and the normal gate are unchanged.
                    hold_proof = False
                    if (str(marker_error) == "hold drop marker ownership unresolved"
                            and "historical_sm_timing" not in result
                            and "historical_origin" not in result
                            and "native_v2_miss_corroboration" not in result):
                        from .replay_historical_timing import read_score_v2, verify_early_hold_misses
                        try:
                            marker_counts, retry_diagnostics, evidence = verify_early_hold_misses(
                                timeline, geometry, chart, read_score_v2(root,timeline))
                        except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
                            result["early_hold_miss_failure"] = str(exc)
                        else:
                            marker_diagnostics = retry_diagnostics
                            result["early_hold_miss_corroboration"] = evidence
                            result["credit_eligible"] = False
                            diagnostic_only = True
                            hold_proof = True
                    if not hold_proof:
                        from .replay_native_row_offset import recover_native_row_offset
                        try:
                            recovery = recover_native_row_offset(timeline, geometry)
                        except ValueError as recovery_error:
                            result["native_row_offset_failure"] = str(recovery_error)
                            result.update(marker_diagnostics)
                            raise marker_error
                        if recovery is None:
                            result.update(marker_diagnostics)
                            raise
                        timeline = recovery.timeline
                        result["native_row_offset_recovery"] = recovery.evidence
                        # A previously computed clock belongs to the old row map.
                        historical_clock = None
                        retry_diagnostics = {}
                        try:
                            marker_counts = validate_full_markers(
                                timeline, geometry, diagnostics=retry_diagnostics)
                        except ValueError:
                            result.update(retry_diagnostics)
                            raise
                        marker_diagnostics = retry_diagnostics
                result.update(marker_diagnostics)
                result.update(marker_counts)
                result["source_lift_rows"] = len(geometry.lifts)
                if timeline.header.rate != rate:
                    raise ValueError("profile and replay rate differ")
            else:
                anchors, notes, maximum, mine_rows, rolls = geometry
                result["ignored_mine_markers"] = validate_markers(timeline, anchors, mine_rows, rolls)
                result["ignored_roll_drop_markers"] = sum(m.kind == "hold_drop" for m in timeline.markers)
            result.update(format=chart["format"], geometry_max_delta_ms=maximum,
                          note_count=len(notes), file_sha256=chart["file_sha256"],
                          source_mines=len(mine_rows), source_rolls=len(rolls),
                          source_holds=sum(t is not None for _, _, t in notes),
                          chart_name=chart.get("chart_name"), description=chart.get("description"),
                          difficulty=chart.get("difficulty"), date_time=play.get("date_time"),
                          wife_score=play.get("wife_score"))
            clock = historical_clock if historical_clock is not None else clock_residuals(
                timeline, anchors, mine_rows=mine_rows,
                lift_rows=geometry.lifts if full else None)
            result["clock"] = clock
            if "native_row_offset_recovery" in result and result.get("format") == "sm":
                decomposition = row_offset_clock_decomposition(
                    timeline, geometry.row_clock,
                    result["native_row_offset_recovery"]["offset_rows"])
                if decomposition is not None:
                    observed = clock.get("raw_median_ms")
                    decomposition["observed_post_offset_raw_median_ms"] = observed
                    if observed is not None:
                        error = observed - decomposition["predicted_post_offset_residual_ms"]
                        decomposition["prediction_error_ms"] = error
                        decomposition["prediction_within_1ms"] = abs(error) <= 1.0
                    result["native_row_offset_clock_decomposition"] = decomposition
            if full and "input_diagnostic" in result and "input_order_policy" not in result:
                from .replay_edges import recover_isolated_edges, input_anomaly_details
                from .replay_origin import clock_passes
                if clock_passes(clock):
                    try:
                        projected, evidence = recover_isolated_edges(timeline, notes)
                        # All references/markers remain exactly as before.
                        projected_clock = clock_residuals(projected, anchors, mine_rows=mine_rows,
                                                          lift_rows=geometry.lifts)
                        # A cross-lane merge can change floating summation order;
                        # clock_residuals uses sorted median/min/max and counts.
                        if projected_clock != clock:
                            raise ValueError("edge projection changed clock evidence")
                        validate_full_markers(projected, geometry)
                    except ValueError as exc:
                        result["input_edge_recovery_failure"] = str(exc)
                        result["input_anomaly_details"] = input_anomaly_details(timeline, notes)
                    else:
                        timeline = projected
                        result["input_edge_recovery"] = evidence
            # Check the clock/timeline before invoking the Dan engine.
            try:
                prepare_request(timeline, notes, 8, clock, chart_category="rice",
                                profile_modifiers=play.get("modifiers"))
            except ValueError as input_error:
                if full and str(input_error)=="unsupported input sequence":
                    # Separate recorded-judgment audit: do not turn a V2
                    # inventory into a physical-input simulation or credit.
                    from .replay_recorded_v2 import audit_recorded_v2, fixed_tap_estimate
                    from .replay_historical_timing import read_score_v2
                    try:
                        v2_text=read_score_v2(root,timeline)
                        proof,offsets,misses=audit_recorded_v2(
                            timeline,geometry,chart,v2_text)
                    except (OSError,ValueError,TypeError,KeyError,ArithmeticError,IndexError) as exc:
                        result["recorded_v2_failure"]=str(exc)
                    else:
                        result["recorded_v2_evidence"]=proof
                        try:
                            if geometry_key not in verdicts:
                                verdicts[geometry_key]=classify_one(chart,rates[ck],engine)
                            vd=verdicts[geometry_key]
                            if isinstance(vd,str):
                                raise ValueError(vd)
                            vr=vd["rate_verdicts"].get(format(rate,".15g"))
                            if (vd["od_source"].startswith("fallback") or not vr or
                                    vr["category"]!="rice" or
                                    interpret_vibro(vr)["vibro_display_status"]!="clean"):
                                raise ValueError("fixed tap estimate requires resolved clean rice classification")
                            result["recorded_v2_tap_estimate"]=fixed_tap_estimate(
                                offsets,misses,vd["reference_od"],rate)
                        except (OSError,ValueError,TypeError,KeyError,ArithmeticError,IndexError) as exc:
                            result["recorded_v2_tap_estimate_unavailable"]=str(exc)
                        else:
                            result["credit_eligible"]=False
                            from .replay_input_diagnostics import diagnose_incompatible
                            try:
                                result["input_sequence_diagnostic"]=diagnose_incompatible(
                                    play,timeline,geometry,chart,v2_text,proof,vd,vr,engine,judge)
                            except (OSError,ValueError,TypeError,KeyError,ArithmeticError,IndexError) as exc:
                                result["input_sequence_diagnostic_unavailable"]=str(exc)
                raise
            if geometry_key not in verdicts:
                try:
                    verdicts[geometry_key] = classify_one(chart, rates[ck], engine)
                except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as exc:
                    verdicts[geometry_key] = str(exc)
            verdict = verdicts[geometry_key]
            if isinstance(verdict, str):
                raise ValueError(verdict)
            od = verdict["reference_od"]
            if verdict["od_source"].startswith("fallback"):
                if full:
                    bootstrap = verdict.get("bootstrap_at_od9") or {}
                    played = verdict["rate_verdicts"].get(format(rate, ".15g")) or {}
                    result["reference_od_evidence"] = {
                        "od_policy": verdict.get("od_policy"),
                        "od_source": verdict["od_source"],
                        "bootstrap_od": 9.0,
                        "bootstrap_category": bootstrap.get("category"),
                        "bootstrap_primary": bootstrap.get("primary"),
                        "bootstrap_rice": bootstrap.get("rice"),
                        "bootstrap_ln": bootstrap.get("ln"),
                        "played_rate_primary_at_fallback_od": played.get("primary"),
                        "played_rate_candidate_sides_at_fallback_od":
                            played.get("chart_dan_candidate_sides", []),
                        "fallback_is_not_assigned_od": True}
                    if (diagnostic_only and play.get("valid") is False
                            and verdict["od_source"] == "fallback_outside_dan_range"):
                        result.update(status="diagnostic_pending", credit_eligible=False)
                        # Explicit low-end Dan-1 diagnostic extension, not a
                        # change to the ordinary reference OD eligibility policy.
                        half=bootstrap.get("primary") or {}
                        raw=half.get("raw_dan")
                        family=half.get("family")
                        if (bootstrap.get("category")==family and family in ("rice","ln")
                                and half.get("label")=="1" and half.get("boundary") is None
                                and isinstance(raw,(int,float)) and math.isfinite(raw)
                                and 0<=raw<.5 and bootstrap.get("supported")
                                and not bootstrap.get("companella_pending")):
                            try:
                                floor_od=7.5 if family=="rice" else 8.0
                                source=chart_source(chart)
                                floor_row=engine.estimate(source,floor_od,rate)
                                if (floor_row.get("category")!=family or not floor_row.get("supported")
                                        or floor_row.get("companella_pending")
                                        or interpret_vibro(floor_row)["vibro_display_status"]!="clean"):
                                    raise ValueError("diagnostic Dan-1 floor classification unresolved")
                                floor_request=prepare_request(timeline,notes,floor_od,clock,
                                    chart_category=family,profile_modifiers=play.get("modifiers"))
                                floor_simulation=judge.judge(floor_request)
                            except (OSError,ValueError,TypeError,KeyError,ArithmeticError) as exc:
                                result["diagnostic_dan1_floor_failure"]=str(exc)
                            else:
                                result.update(status="diagnostic_simulated",credit_eligible=False,
                                    od=floor_od,od_source="diagnostic_positive_subdan1_floor_v1",
                                    chart_category=family,raw_dan=floor_row["primary"]["raw_dan"],
                                    simulation=floor_simulation,
                                    diagnostic_dan1_floor={"bootstrap_raw_dan":raw,
                                        "assigned_label":"1","reference_od":floor_od,
                                        "ordinary_reference_od_assigned":False,
                                        "credit_eligible":False})
                                continue
                        # A bootstrap OD is not an assigned reference OD.
                        # Keep the actual score invalid for accreditation;
                        # rejudge only as an explicit what-if at OD9.
                        if (played.get("category") in ("rice","ln","hybrid")
                                and interpret_vibro(played)["vibro_display_status"]=="clean"
                                and verdict["reference_od"]==9.0):
                            try:
                                request=prepare_request(timeline,notes,9.0,clock,
                                    chart_category=played["category"],
                                    profile_modifiers=play.get("modifiers"))
                                estimate=judge.judge(request)
                            except (OSError,ValueError,TypeError,KeyError,ArithmeticError) as exc:
                                result["diagnostic_od9_failure"]=str(exc)
                            else:
                                result["diagnostic_od9"]={
                                    "policy":"unassigned_reference_od9_what_if_v1",
                                    "od_is_assigned":False,"credit_eligible":False,
                                    "player_dan_credit":None,
                                    "simulation":estimate,
                                    "chart_category":played["category"],
                                    "raw_chart_dan":played["primary"]["raw_dan"]}
                raise ValueError("reference OD unresolved")
            row = verdict["rate_verdicts"].get(format(rate, ".15g"))
            categories = ("rice", "ln", "hybrid") if full else ("rice",)
            if (not row or row["category"] not in categories
                    or not row["chart_dan_candidate_sides"]):
                raise ValueError("not an eligible verdict at played rate")
            vibro = interpret_vibro(row)["vibro_display_status"]
            if vibro != "clean":
                raise ValueError("pilot requires clean vibro verdict")
            result.update(od=od, od_source=verdict["od_source"],
                          reference_dan_assignment=verdict.get("reference_dan_assignment"),
                          chart_category=row["category"], raw_dan=row["primary"]["raw_dan"],
                          reference_comparison=(rate == 1 and od in REFERENCE_ODS and not rolls
                                                and not result["source_holds"] and not result.get("source_lift_rows", 0)
                                                and row["category"] == "rice"))
            if reference_only and not result["reference_comparison"]:
                result["status"] = "not_selected"
                continue
            request = prepare_request(timeline, notes, od, clock, chart_category=row["category"],
                                      profile_modifiers=play.get("modifiers"))
            response = judge.judge(request)
            from .chart_variant import variant_key
            result.update(status="diagnostic_simulated" if diagnostic_only else "simulated",
                          simulation=response,
                          variant_key=variant_key(chart["file_sha256"], chart["chart_index"]),
                          variant_identity_scope="simulation_source")
            from .replay_judge import attach_rice_tiles
            attach_rice_tiles(result,verdict,row,judge)
            if full and row["category"]=="hybrid" and not diagnostic_only:
                from .hybrid_credit import evaluate_hybrid_sides
                try:
                    result["hybrid_side_evidence"]=evaluate_hybrid_sides(verdict,row,request,response,judge)
                except (OSError,ValueError,TypeError,KeyError,AttributeError,ArithmeticError) as exc:
                    result["hybrid_side_unavailable"]=str(exc)
            if diagnostic_only:
                continue
            simulated += 1
            if simulated % 20 == 0:
                print(f"Replay pilot: {simulated} simulated", file=sys.stderr)
        except (OSError, ValueError, KeyError, TypeError, ArithmeticError, EOFError, zlib.error) as exc:
            result["reason"] = str(exc)
            if (full and not reference_only and raw_timeline is not None
                    and result["status"] == "pending" and play.get("valid") is True
                    and str(exc) in ("unsupported input sequence","hold drop marker ownership unresolved")
                    and report["charts"].get(ck)):
                from .replay_r41 import simulate, recorded_diagnostic
                try:
                    recovered = simulate(root,play,raw_timeline,report["charts"][ck],engine,judge)
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,EOFError,zlib.error) as failure:
                    result["r41_failure"] = str(failure)
                    try:
                        result["recorded_diagnostic"] = recorded_diagnostic(
                            root,play,raw_timeline,report["charts"][ck],engine)
                    except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,EOFError,zlib.error) as error:
                        result["recorded_diagnostic_unavailable"] = str(error)
                else:
                    result["r41_original_reason"] = result.pop("reason")
                    result.update(recovered)
    if full:
        # Resolve ties in a second pass so processing order cannot determine
        # whether independent source evidence is available.
        from .replay_variant_trials import select_best_accuracy
        independent=tuple((k,r) for k,r in results.items() if r["status"]=="simulated")
        for r in results.values():
            if r["status"]!="simulated_ambiguous_variant":
                continue
            selection=select_best_accuracy(r["variant_evidence"],independent)
            selected=selection["selected_trial"]
            r.update(variant_selection={k:v for k,v in selection.items() if k!="selected_trial"},
                     selected_simulation=selected["simulation"],selected_raw_dan=selected["raw_dan"],
                     selected_variant_key=selected["variant_key"],
                     selected_chart_category=selected["chart_category"],selected_od=selected["od"])
            if "rice_tile_evidence" in selected:
                r["selected_rice_tile_evidence"]=selected["rice_tile_evidence"]
            if "hybrid_side_evidence" in selected:
                r["selected_hybrid_side_evidence"]=selected["hybrid_side_evidence"]
    return summarize_results(results, full=full,
                             lifts_disabled=lifts_disabled if full else False)


def summarize_results(results, *, full, lifts_disabled=False):
    summary = {"considered": len(results), "statuses": dict(Counter(r["status"] for r in results.values())),
               "reasons": dict(Counter(r["reason"] for r in results.values() if "reason" in r)),
               "reference_comparisons": dict(Counter(str(r["od"]) for r in results.values()
                   if r["status"] == "simulated" and r["reference_comparison"])),
               "simulated_scores_with_mines": sum(r["status"] == "simulated" and r["source_mines"] > 0 for r in results.values()),
               "simulated_scores_with_rolls": sum(r["status"] == "simulated" and r["source_rolls"] > 0 for r in results.values()),
               "player_dan_credit": None}
    summary["ignored_non_4k_scores"]=sum(r["status"]=="ignored_non_4k" for r in results.values())
    summary["considered_4k_or_unknown"]=len(results)-summary["ignored_non_4k_scores"]
    if full:
        ambiguous = [r for r in results.values() if r["status"] == "simulated_ambiguous_variant"]
        summary["ambiguous_variant_scores"] = len(ambiguous)
        summary["policy_selected_variant_scores"] = sum(
            "variant_selection" in r for r in ambiguous)
        summary["ambiguous_variant_trials"] = sum(
            len(r["variant_evidence"]["variant_simulations"]) for r in ambiguous)
        good = [r for r in results.values() if r["status"] == "simulated"]
        theory=[r["theoretical_dan"] for r in results.values() if "theoretical_dan" in r]
        tile_records=[r.get("rice_tile_evidence") or r.get("selected_rice_tile_evidence")
                      for r in results.values()]
        tile_records.extend(t.get("rice_tile_evidence") for t in theory)
        hybrid_records=[r.get("hybrid_side_evidence") or r.get("selected_hybrid_side_evidence")
                        for r in results.values()]
        hybrid_records.extend(t.get("hybrid_side_evidence") for t in theory)
        hybrid_records=[h for h in hybrid_records if h]
        summary["input_sequence_diagnostics"]=dict(Counter(
            r["input_sequence_diagnostic"]["policy"] for r in results.values()
            if "input_sequence_diagnostic" in r))
        summary["piecewise_clock_diagnostic_scores"]=sum("reference_clock_segments" in r for r in results.values())
        summary["post_conflict_suffix_scores"]=sum(
            "post_conflict_suffix" in r.get("input_sequence_diagnostic",{}) for r in results.values())
        summary["piecewise_conditional_partial_scores"]=sum(
            "conditional_partial" in r.get("piecewise_clock_diagnostic",{}) for r in results.values())
        summary["rice_primary_tiles"]=dict(Counter(t["primary_tile"] for t in tile_records if t))
        summary["hybrid_side_evidence_scores"]=len(hybrid_records)
        summary["hybrid_secondary_simulations"]=sum(
            item.get("role")=="secondary" and "simulation" in item
            for h in hybrid_records for item in h["sides"].values())
        summary.update(ordinary_simulations=len(good),
                       diagnostic_simulations=sum(r["status"]=="diagnostic_simulated" for r in results.values()),
                       counterfactual_simulations=sum(t.get("simulation",{}).get("status")=="simulated" for t in theory),
                       failed_partial_simulations=sum("partial_simulation" in r for r in results.values()),
                       failed_partial_unavailable=sum("partial_simulation_unavailable" in r for r in results.values()),
                       theoretical_numeric_scores=sum(t.get("theoretical_dan_credit") is not None for t in theory),
                       theoretical_range_scores=sum(t.get("theoretical_dan_credit_range") is not None for t in theory),
                       recorded_inventory_scores=sum("recorded_inventory" in r for r in results.values()),
                       ambiguous_tie_breakers=dict(Counter(r.get("variant_selection",{}).get("tie_breaker","unknown") for r in ambiguous)))
        summary.update(simulated_categories=dict(Counter(r["chart_category"] for r in good)),
                       simulated_formats=dict(Counter(r["format"] for r in good)),
                       simulated_scores_with_holds=sum(r["source_holds"] > 0 for r in good),
                       simulated_hold_objects=sum(r["source_holds"] for r in good),
                       total_judgments=sum(r["simulation"]["total_judgments"] for r in good),
                       simulated_scores_with_lift_references=sum(
                           r["lift_input_references"] > 0 or r["ignored_lift_markers"] > 0
                           for r in good),
                       native_hold_drop_markers=sum(r["native_hold_drop_markers"] for r in good),
                       simulated_scores_with_native_hold_drops=sum(
                           r["native_hold_drop_markers"] > 0 for r in good),
                       geometry_rejections_by_format=dict(Counter(
                           r["format"] for r in results.values() if "geometry_diagnostic" in r)),
                       simulated_geometry_policies=dict(Counter(
                           r["geometry_policy"] for r in good)),
                       simulated_scores_with_missed_head_expiry=sum(
                           r.get("missed_head_expiry_markers", 0) > 0 for r in good),
                       missed_head_expiry_markers=sum(
                           r.get("missed_head_expiry_markers", 0) for r in good),
                       hold_markers_outside_associated_span=sum(
                           r.get("hold_markers_outside_associated_span", 0) for r in good),
                       hold_markers_overriding_other_span=sum(
                           r.get("hold_markers_overriding_other_span", 0) for r in good),
                       recorded_v2_evidence_counts=dict(Counter(
                           r["recorded_v2_evidence"]["policy"] for r in results.values()
                           if "recorded_v2_evidence" in r)),
                       recorded_v2_fixed_tap_estimates=sum(
                           "recorded_v2_tap_estimate" in r for r in results.values()),
                       cache_inventory_diagnostic_simulations=sum(
                           r["status"] == "diagnostic_simulated" and
                           ("cache_inventory_recovery" in r or
                            r.get("diagnostic_source_recovery",{}).get("policy") ==
                            "osu_cache_v2_local_rows_v1")
                           for r in results.values()),
                       quick_recovery_diagnostic_simulations=dict(Counter(
                           r[k]["policy"] for r in results.values()
                           for k in ("diagnostic_source_recovery","constant_osu_recovery",
                                     "orphan_sm_tail_recovery","zero_duration_osu_recovery")
                           if r["status"] == "diagnostic_simulated" and k in r)),
                       osu_exact_collision_diagnostic_simulations=sum(
                           r["status"] == "diagnostic_simulated" and "osu_exact_collision_recovery" in r
                           for r in results.values()),
                       early_hold_miss_diagnostic_simulations=sum(
                           r["status"] == "diagnostic_simulated" and "early_hold_miss_corroboration" in r
                           for r in results.values()),
                       historical_sm_candidates=dict(Counter(
                           r["historical_sm_timing"]["policy"] for r in results.values()
                           if "historical_sm_timing" in r)),
                       historical_sm_diagnostic_simulations=sum(
                           r["status"] == "diagnostic_simulated" and "historical_sm_timing" in r
                           for r in results.values()),
                       v2_miss_diagnostic_simulations=sum(
                           r["status"] == "diagnostic_simulated" and "native_v2_miss_corroboration" in r
                           for r in results.values()),
                       scores_with_native_row_offset_recovery=sum(
                           "native_row_offset_recovery" in r for r in results.values()),
                       simulated_scores_with_native_row_offset_recovery=sum(
                           "native_row_offset_recovery" in r for r in good),
                       scores_with_native_row_offset_clock_decomposition=sum(
                           "native_row_offset_clock_decomposition" in r for r in results.values()),
                       scores_with_offset_clock_decomposition_within_1ms=sum(
                           bool(r.get("native_row_offset_clock_decomposition", {}).get(
                               "prediction_within_1ms")) for r in results.values()),
                       native_row_offset_recovery_failures=dict(Counter(
                           r["native_row_offset_failure"] for r in results.values()
                           if "native_row_offset_failure" in r)),
                       cached_osu_simulated_scores=sum("cached_osu_timing" in r for r in good),
                       cached_osu_diagnostic_scores=sum(
                           r["status"]=="diagnostic_simulated" and "cached_osu_timing" in r
                           for r in results.values()),
                       cached_osu_failures=dict(Counter(
                           r["cached_osu_failure"] for r in results.values()
                           if "cached_osu_failure" in r)),
                       alternate_osu_simulated_scores=sum(
                           "alternate_osu_timing" in r for r in good),
                       alternate_osu_diagnostic_scores=sum(
                           r["status"] == "diagnostic_simulated" and "alternate_osu_timing" in r
                           for r in results.values()),
                       alternate_osu_failures=dict(Counter(
                           r["alternate_osu_failure"] for r in results.values()
                           if "alternate_osu_failure" in r)),
                       historical_origin_diagnostic_scores=sum(
                           r["status"] == "diagnostic_simulated" and "historical_origin" in r
                           for r in results.values()),
                       historical_origin_failures=dict(Counter(
                           r["historical_origin_failure"] for r in results.values()
                           if "historical_origin_failure" in r)),
                       discovered_chart_simulations=sum(
                           "discovered_chart" in r for r in good),
                       native_failed_scores=sum(r["status"]=="failed" for r in results.values()),
                       simulated_scores_with_resolved_source=sum(
                           "source_resolution" in r for r in good),
                       simulated_scores_with_edge_recovery=sum(
                           "input_edge_recovery" in r for r in good),
                       simulated_scores_with_unknown_initial_state=sum(
                           r.get("input_edge_recovery", {}).get("policy") ==
                           "isolated_unknown_initial_state_v2" for r in good),
                       unknown_initial_state_release_events=sum(
                           r.get("input_edge_recovery", {}).get("initial_release_count", 0)
                           for r in good),
                       input_edge_recovery_diagnostic_scores=sum(
                           r["status"] == "diagnostic_simulated" and "input_edge_recovery" in r
                           for r in results.values()),
                       excluded_preroll_events=sum(
                           r.get("input_edge_recovery", {}).get("prefix_events", 0) for r in good),
                       excluded_postroll_events=sum(
                           r.get("input_edge_recovery", {}).get("suffix_events", 0) for r in good),
                       input_edge_recovery_failures=dict(Counter(
                           r["input_edge_recovery_failure"] for r in results.values()
                           if "input_edge_recovery_failure" in r)),
                       simulated_scores_with_reordered_inputs=sum(
                           "input_order_policy" in r for r in good),
                       native_validity_policies=dict(Counter(
                           r["native_validity_policy"] for r in results.values()
                           if "native_validity_policy" in r)),
                       osu_lifts_disabled_current=lifts_disabled)
    return {"schema": "replay-profile-pilot-v12" if full else SCHEMA,
            "upstream_revision": UPSTREAM_REV, "provisional": True,
            "summary": summary, "scores": results}


def main(*, full=False):
    p = argparse.ArgumentParser(description="Full profile replay pilot" if full else __doc__)
    p.add_argument("--etterna", type=Path, required=True)
    p.add_argument("--profile", type=Path)
    p.add_argument("--cache", type=Path)
    p.add_argument("--state-cache", type=Path)
    p.add_argument("--engine", type=Path, default=default_dan_engine())
    p.add_argument("--upstream", type=Path, required=True)
    p.add_argument("--node", default="node")
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--limit", type=int, default=0, help="0 = all eligible scores")
    p.add_argument("--reference-only", action="store_true", help="only 1x OD8/8.5/9 without rolls")
    p.add_argument("--score-key", action="append", help="restrict to specific score keys")
    p.add_argument("--workers", default="1", help="1..32 or auto (half logical CPUs, up to 4)")
    p.add_argument("--no-replay-cache", action="store_true",
                   help="bypass the simulation cache; retain chart/Dan cache")
    if full:
        p.add_argument("--external-osu-manifest", type=Path,
                       help="Read-only hash-pinned OSU sources for missing native keys")
    args = p.parse_args()
    manifest = getattr(args,"external_osu_manifest",None)
    manifest = manifest.resolve() if manifest else None
    from .replay_parallel import worker_count, execute_profile
    try:
        workers = worker_count(args.workers)
    except ValueError as exc:
        p.error(str(exc))
    if args.limit and workers != 1:
        print("--limit uses one worker to preserve exact selection order", file=sys.stderr)
        workers = 1
    started = time.perf_counter()
    root, output, upstream = args.etterna.resolve(), args.output.resolve(), args.upstream.resolve()
    profile = args.profile
    if profile is None:
        candidates = discover_profiles(root)
        if len(candidates) != 1:
            p.error("Specify --profile")
        profile = candidates[0]
    profile = profile.resolve()
    protected = (profile, (args.cache or root / "Cache/cache.db").resolve(),
                 args.engine.resolve(), manifest)
    state_path = args.state_cache.resolve() if args.state_cache else None
    if (args.limit < 0 or output.exists() or output in protected
            or output.is_relative_to(root) or output.is_relative_to(upstream)):
        p.error("use a new output outside installations and input files; nonnegative limit")
    if state_path and (state_path.is_relative_to(root) or state_path.is_relative_to(upstream)
                       or state_path in (*protected, output)):
        p.error("state cache must be separate from input files and installations")
    with DanStateCache(state_path) if state_path else nullcontext() as state:
        report = import_profile(root, profile, args.cache, state=state, replay_candidates=full)
        if manifest:
            from .replay_external_sources import add_external_osu_candidates
            report["external_source_audit"] = add_external_osu_candidates(report,manifest)
        if args.score_key and not set(args.score_key) <= {p["score_key"] for p in report["scores"]}:
            p.error("unknown score key")
        if state and workers > 1:
            # Enable WAL once, before independent processes open connections.
            mode = state.db.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            if mode.lower() != "wal":
                p.error("parallel state cache requires SQLite WAL support")
    # Never inherit/share a SQLite connection or subprocess pipe.
    imported = time.perf_counter()
    result = execute_profile(
        report, root, args.engine.resolve(), upstream, args.node, state_path,
        workers=workers, limit=args.limit, reference_only=args.reference_only,
        selected_keys=set(args.score_key or ()), full=full,
        replay_cache=not args.no_replay_cache)
    if full:
        result["discovery_audit"] = report.get("discovery_audit")
        if manifest:
            result["external_source_audit"] = report["external_source_audit"]
    result["performance"]["import_seconds"] = round(imported - started, 3)
    result["performance"]["elapsed_seconds_before_write"] = round(time.perf_counter() - started, 3)
    with output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, ensure_ascii=True, allow_nan=False)
    print(json.dumps({"summary": result["summary"], "performance": result["performance"]},
                     indent=2))
    summary=result["summary"]
    successful=summary["statuses"].get("simulated",0)
    if full:
        successful+=sum(summary.get(k,0) for k in ("policy_selected_variant_scores",
            "diagnostic_simulations","counterfactual_simulations","failed_partial_simulations"))
    return 0 if successful else 1


if __name__ == "__main__":
    raise SystemExit(main())
