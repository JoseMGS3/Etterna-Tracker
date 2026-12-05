"""Audit Etterna replay clocks against SM/SSC timing and an OSU row-clock candidate.

No scores are rejudged. Compare independent chart timestamps with the
recorded offset identity from Player::Step:
    note_song_seconds = event_song_seconds - recorded_offset * rate
TimingData::GetTimeFromRowFast subtracts global_offset * rate.
The written header is a snapshot, not proof that offsets stayed fixed.
"""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
from statistics import median

from .__main__ import import_profile
from .profile import discover_profiles
from .replay_events import load_input_timeline, inspect_timeline
from .replay_osu_clock import osu_row_anchors
from .dan import chart_source
from .state import StateCache
from .vendor import chart_loader as loader
from .vendor.stepmania_timing import (
    SSCWarpTiming, convert_sm_timing, sm_requires_warp_timing, note_row,
)


# User-approved policy: these scores are invalid for personal Dan credit.
# This is independent of the clock diagnostic and native Etterna validity.
DAN_INVALID_MODIFIERS = ("Left", "Right", "NoHolds", "FailImmediateContinue")


def invalid_score_modifiers(*modifier_strings):
    """Return exact blocked tokens from either profile or replay header.

    >>> invalid_score_modifiers("C1025, Hidden, Left", "right, Left")
    ['Left', 'Right']
    >>> invalid_score_modifiers("NoHolds, NoMines, FailImmediateContinue")
    ['NoHolds', 'FailImmediateContinue']
    >>> invalid_score_modifiers("NoMines", "nomines")
    []
    >>> invalid_score_modifiers(None, "Hidden, Dark, 50%Mini, C1025, 1.2xMusic")
    []
    >>> invalid_score_modifiers("SomeLeftSkin, RightSkin, NotNoHolds")
    []
    """
    tokens = {token.strip().casefold() for value in modifier_strings
              if isinstance(value, str) for token in value.split(",")}
    return [mod for mod in DAN_INVALID_MODIFIERS if mod.casefold() in tokens]


def mark_modifier_policy(result, *modifier_strings):
    blocked = invalid_score_modifiers(*modifier_strings)
    result["invalid_modifiers"] = blocked
    result["player_dan_status"] = "invalid" if blocked else "pending"
    result["player_dan_credit"] = None


def sm_timing_clock(data, chart):
    timing = data if data["format"] == "sm" else chart
    if data["format"] == "sm":
        native = data.get("xdc1_sm_timing")
        if native is None and sm_requires_warp_timing(timing["bpms"], timing["stops"]):
            native = {k: timing[k] for k in ("bpms", "stops", "delays", "offset")}
        if native is not None:
            native = convert_sm_timing(**native)
    else:
        native = chart.get("xdc1_warp_timing")
    if native is None:
        native = {k: timing[k] for k in ("bpms", "stops", "delays", "offset")}
        native["warps"] = timing.get("warps", [])
        native["fakes"] = timing.get("fakes", [])
    if "error" in native:
        raise ValueError(native["error"])
    if not native["bpms"]:
        raise ValueError("missing chart BPM")
    return SSCWarpTiming(**native)


def sm_row_clock(data, chart):
    clock = sm_timing_clock(data, chart)
    # Only anchor recorded events to actual source note heads. Exclude
    # lifts, mines, tails and unjudgeable rows from this initial check.
    anchors = {}
    for beat, symbols in loader._parse_sm_rows(chart["note_data"]):
        if len(symbols) != 4:
            raise ValueError("not a 4K source")
        if not clock.is_judgable(beat):
            continue
        row = note_row(beat)
        for column, symbol in enumerate(symbols):
            if symbol in ("1", "2", "4"):
                key = (column, row)
                if key in anchors:
                    raise ValueError("duplicate source note row")
                anchors[key] = clock.seconds(beat)
    if not anchors:
        raise ValueError("no playable source anchors")
    return anchors


def source_anchors(chart, *, sort_policy="stable"):
    # Same strict source and file identity checks as the Dan estimator.
    source = chart_source(chart)
    if chart["format"] == "osu":
        return osu_row_anchors(source[1], sort_policy=sort_policy)
    data = loader.load_chart_file(Path(chart["path"]))
    matches = [c for c in data["charts"] if c["index"] == chart["chart_index"]]
    if len(matches) != 1:
        raise ValueError("chart index unresolved")
    import hashlib
    if hashlib.sha256(Path(chart["path"]).read_bytes()).hexdigest() != chart["file_sha256"]:
        raise ValueError("chart changed during clock import")
    return sm_row_clock(data, matches[0])


def clock_residuals(timeline, anchors, *, mine_rows=None, lift_rows=None):
    """Report differences without fitting; optionally omit verified mine refs.

    Etterna NoteTypes.h: TapNoteType_Mine = 4. Only omit a reference if
    its recorded type AND source row identify a mine, not an unmatched tap.
    This affects the clock diagnostic only, never the original input events.
    """
    raw = []
    rows = set()
    h = timeline.header
    unmatched = 0
    ignored_mine_refs = ignored_lift_refs = 0
    for e in timeline.events:
        if not e.is_press or e.nearest_row < 0:
            continue
        key = (e.column, e.nearest_row)
        if mine_rows is not None and e.note_type == 4 and key in mine_rows and key not in anchors:
            ignored_mine_refs += 1
            continue
        if lift_rows is not None and e.note_type == 5 and key in lift_rows and key not in anchors:
            ignored_lift_refs += 1
            continue
        expected = anchors.get(key)
        if expected is None:
            unmatched += 1
            continue
        observed = e.song_seconds - e.nearest_offset_seconds * h.rate
        raw.append((observed - expected) * 1000)
        rows.add(key)
    out = {"anchors": len(raw), "unique_anchors": len(rows),
           "unmatched_press_references": unmatched,
           "header_global_offset_ms_at_rate": h.global_offset * h.rate * 1000,
           "header_song_offset_seconds": h.song_offset}
    if mine_rows is not None:
        out["ignored_mine_press_references"] = ignored_mine_refs
    if lift_rows is not None:
        out["ignored_lift_press_references"] = ignored_lift_refs
    if not raw:
        return out
    corrected = [r + out["header_global_offset_ms_at_rate"] for r in raw]
    out.update(raw_median_ms=median(raw), raw_min_ms=min(raw), raw_max_ms=max(raw),
               global_corrected_median_ms=median(corrected),
               global_corrected_max_abs_ms=max(map(abs, corrected)),
               global_corrected_within_1ms=sum(abs(r) <= 1 for r in corrected),
               global_corrected_within_3ms=sum(abs(r) <= 3 for r in corrected))
    return out


def row_offset_clock_decomposition(timeline, row_clock, offset_rows):
    """Explain, but never correct, a post-row-offset SM clock residual.

    The replay header preserves the song-time origin used when the score was
    recorded. The current SM row clock has its own time at beat zero. A row
    translation also changes the expected time by the elapsed time between
    each event's old and translated rows. This reports the decomposition so
    historical timing changes can be distinguished from parser drift.

    No event time, chart offset, or clock anchor is modified.
    """
    if row_clock is None or not hasattr(row_clock, "seconds"):
        return None
    if not isinstance(offset_rows, int):
        return None
    header_offset = timeline.header.song_offset
    if not math.isfinite(header_offset):
        return None
    try:
        source_zero = row_clock.seconds(0.0)
    except (ValueError, OverflowError):
        return None
    if not math.isfinite(source_zero):
        return None

    origin_delta_ms = (-header_offset - source_zero) * 1000.0
    elapsed = []
    for event in timeline.events:
        if not event.is_press or event.nearest_row < 0:
            continue
        old_row = event.nearest_row - offset_rows
        if old_row < 0:
            continue
        try:
            before = row_clock.seconds(old_row / 48.0)
            after = row_clock.seconds(event.nearest_row / 48.0)
        except (ValueError, OverflowError):
            continue
        delta = (after - before) * 1000.0
        if math.isfinite(delta):
            elapsed.append(delta)
    if not elapsed:
        return None

    predicted = [origin_delta_ms - delta for delta in elapsed]
    return {
        "policy": "sm_header_offset_vs_row_shift_v1",
        "offset_rows": offset_rows,
        "header_song_offset_seconds": header_offset,
        "source_clock_zero_seconds": source_zero,
        "header_to_source_origin_delta_ms": origin_delta_ms,
        "row_offset_elapsed_ms": {
            "count": len(elapsed),
            "median": median(elapsed),
            "min": min(elapsed),
            "max": max(elapsed),
        },
        "predicted_post_offset_residual_ms": median(predicted),
        "predicted_post_offset_min_ms": min(predicted),
        "predicted_post_offset_max_ms": max(predicted),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--etterna", type=Path, required=True)
    p.add_argument("--profile", type=Path)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--state-cache", type=Path)
    args = p.parse_args()
    root, output = args.etterna.resolve(), args.output.resolve()
    profile = args.profile
    if profile is None:
        profiles = discover_profiles(root)
        if len(profiles) != 1:
            p.error("Specify --profile")
        profile = profiles[0]
    profile = profile.resolve()
    if output.exists() or output.is_relative_to(root) or output == profile:
        p.error("use a new output outside Etterna and the profile")
    cache = args.state_cache.resolve() if args.state_cache else None
    if cache and (cache.is_relative_to(root) or cache in (profile, output)):
        p.error("state cache must be separate from Etterna, profile and output")
    from contextlib import nullcontext
    from types import SimpleNamespace
    import zlib
    with StateCache(cache) if cache else nullcontext() as state:
        report = import_profile(root, profile, state=state)
    clocks = {}
    results = {}
    for play in report["scores"]:
        key = play["chart_key"]
        result = {"chart_key": key, "rate": play["rate"], "player_dan_credit": None}
        results[play["score_key"]] = result
        mark_modifier_policy(result, play.get("modifiers"))
        try:
            path = play["replay_paths"].get("InputDataCompressed")
            if not path:
                raise ValueError("compressed InputData unavailable")
            path = Path(path).resolve()
            if not path.is_relative_to(root / "Save"):
                raise ValueError("input path outside Save")
            timeline = load_input_timeline(path, SimpleNamespace(**play), compressed=True)
            result["timeline"] = inspect_timeline(timeline, 4)
            result["header_modifiers"] = timeline.header.modifiers
            mark_modifier_policy(result, play.get("modifiers"), timeline.header.modifiers)
            result["header_rng_seed"] = timeline.header.rng_seed
            chart = report["charts"].get(key)
            if chart:
                result["clock_source"] = ("osu_single_file_candidate" if chart["format"] == "osu"
                                          else "simfile_row_clock")
            if key not in clocks:
                try:
                    clocks[key] = source_anchors(chart) if chart else "chart unavailable"
                except (OSError, ValueError, KeyError, TypeError, IndexError, NotImplementedError) as exc:
                    clocks[key] = str(exc)
            anchors = clocks[key]
            if isinstance(anchors, str):
                raise ValueError(anchors)
            result["clock"] = clock_residuals(timeline, anchors)
            result["status"] = "measured" if result["clock"]["anchors"] else "no_anchors"
        except (OSError, ValueError, EOFError, OverflowError, zlib.error) as exc:
            result.update(status="unresolved", error=str(exc))
    summary = {"scores": len(results),
               "statuses": dict(Counter(r["status"] for r in results.values())),
               "unresolved_reasons": dict(Counter(r["error"] for r in results.values() if "error" in r)),
               "player_dan_statuses": dict(Counter(r["player_dan_status"] for r in results.values())),
               "invalid_modifier_counts": dict(Counter(m for r in results.values() for m in r["invalid_modifiers"])),
               "player_dan_credit": None}
    with output.open("x", encoding="utf-8") as f:
        json.dump({"schema": "replay-clock-audit-v2", "summary": summary,
                   "scores": results}, f, indent=2, allow_nan=False)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
