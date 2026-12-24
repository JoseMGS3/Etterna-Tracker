"""Phase 3: deterministic chart verdicts and reference OD, not player credit."""
import argparse
from collections import Counter, defaultdict
from contextlib import nullcontext
import hashlib
import json
import math
from pathlib import Path
import sys
import time

from .__main__ import import_profile
from .profile import discover_profiles
from .ssr import Engine, UPSTREAM_REV
from .state import StateCache, digest, file_digest
from .vibro import annotate_report, PRESENTATION_VERSION
from .vendor import chart_loader as loader
from .vendor.stepmania_timing import SSCWarpTiming, convert_sm_timing, sm_requires_warp_timing

VERSION = "dan-chart-v1"
OD_POLICY = "etterna-reference-od-v2-negative-raw-floor-dan1"
RICE_LABELS = tuple(map(str, range(1, 11))) + (
    "alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta", "iota", "kappa")
LN_LABELS = tuple(map(str, range(1, 18)))
FALLBACK_OD = 9.0


def supported_rate(rate):
    """Same open interval as upstream rate_or_one; never substitute 1x."""
    return math.isfinite(rate) and 0.4 < rate < 2.5


def default_dan_engine():
    import os
    exe = "etterna-dan-engine" + (".exe" if os.name == "nt" else "")
    from .bundled_runtime import engine_binary
    return engine_binary("etterna-dan-engine",Path(__file__).resolve().parent.parent / "dan-engine" / "target" / "release" / exe)


def negative_raw_dan_floor(half):
    """A negative Raw Dan is below the ladder; floor its assigned tier to Dan 1."""
    raw = half.get("raw_dan") if isinstance(half, dict) else None
    return isinstance(raw, (int, float)) and math.isfinite(raw) and raw < 0


def assigned_dan_label(half):
    """Preserve raw evidence while assigning any negative Raw Dan to tier 1."""
    if negative_raw_dan_floor(half):
        return "1"
    return half.get("label")


def supported_half(half):
    if not half:
        return False
    family = half.get("family")
    labels = RICE_LABELS if family == "rice" else LN_LABELS if family == "ln" else ()
    raw = half.get("raw_dan")
    if not isinstance(raw, (int, float)) or not math.isfinite(raw):
        return False
    label = assigned_dan_label(half)
    if label not in labels:
        return False
    if negative_raw_dan_floor(half):
        return True
    return half.get("boundary") is None and 0.5 <= raw < len(labels) + 0.5


def od_for_half(half):
    """The user's chart-level OD schedule, with negative Raw Dan floored to Dan 1."""
    if not supported_half(half):
        return None
    label = assigned_dan_label(half)
    if half["family"] == "ln":
        return 8.0 if LN_LABELS.index(label) < 13 else 8.5
    level = RICE_LABELS.index(label) + 1
    if level <= 3:
        return 7.5
    if level <= 6:
        return 8.0
    if level <= 10:
        return 8.5
    if level <= 16:
        return 9.0
    if level <= 19:
        return 9.2
    return 9.4


def relevant_halves(verdict):
    if verdict.get("category") == "hybrid":
        return [h for h in (verdict.get("rice"), verdict.get("ln")) if h]
    return [verdict["primary"]] if verdict.get("primary") else []


def choose_reference_od(verdict):
    if not verdict.get("supported") or verdict.get("companella_pending"):
        return FALLBACK_OD, "fallback_unresolved_dan"
    halves = relevant_halves(verdict)
    if not halves:
        return FALLBACK_OD, "fallback_no_dan"
    # Hybrid: highest raw Dan wins (strictest OD breaks exact ties).
    # Negative Raw Dan is explicitly floored to Dan 1; other out-of-range
    # highest halves remain unresolved rather than being silently clamped.
    half = max(halves, key=lambda h: (h["raw_dan"], od_for_half(h) or FALLBACK_OD))
    od = od_for_half(half)
    if od is None:
        return FALLBACK_OD, "fallback_outside_dan_range"
    if negative_raw_dan_floor(half):
        return od, "floored_to_dan1_at_1x"
    return od, "estimated_at_1x"


def chart_dan_candidates(verdict):
    """Chart readings only; no player credit before replay reconstruction."""
    if (not verdict.get("supported") or verdict.get("companella_pending")
            or not verdict.get("structurally_eligible") or verdict.get("vibro")
            or verdict.get("ln_vibro") or verdict.get("vibro_status") == "excluded"):
        return []
    return [h["family"] for h in relevant_halves(verdict) if supported_half(h)]


def chart_source(chart):
    if chart.get("od_ambiguous"):
        raise ValueError("original OD is ambiguous")
    variants = chart.get("variants", [])
    sources = {(v.get("file_sha256"), v.get("chart_index")) for v in variants}
    if len(sources) > 1:
        raise ValueError("equivalent geometry but source timing metadata is ambiguous")
    path = Path(chart["path"])
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != chart["file_sha256"]:
        raise ValueError("chart file changed since import")
    if chart["format"] == "osu":
        if chart["original_od"] is None:
            raise ValueError("original osu OD unavailable")
        return ("original_osu", raw.decode("utf-8-sig"), None, chart["notes"])
    data = loader.load_chart_file(path)
    if path.read_bytes() != raw:
        raise ValueError("chart changed while reading timing data")
    matches = [c for c in data["charts"] if c["index"] == chart["chart_index"]]
    if len(matches) != 1:
        raise ValueError("selected SM/SSC difficulty disappeared")
    points = timing_points(data, matches[0])
    notes = [tuple(n) for n in chart["notes"]]
    shift = max(0, -min(n[1] for n in notes))
    shifted = [(c, h + shift, None if t is None else t + shift) for c, h, t in notes]
    return ("normalized_simfile", None, [(t + shift, bpm) for t, bpm in points], shifted)


def timing_points(data, chart):
    """Use the same effective beat clock as the phase 1 parser.

    Preserve positive BPM changes in absolute milliseconds. Stops/warps are
    already reflected in note timestamps. Do not fabricate a 120 BPM clock.
    """
    timing = data if data["format"] == "sm" else chart
    native = None
    if data["format"] == "sm":
        native = data.get("xdc1_sm_timing")
        if native is None and sm_requires_warp_timing(timing["bpms"], timing["stops"]):
            native = {k: timing[k] for k in ("bpms", "stops", "delays", "offset")}
        if native is not None:
            native = convert_sm_timing(**native)
    else:
        native = chart.get("xdc1_warp_timing")
        if native is None and timing.get("warps"):
            native = {k: timing[k] for k in ("bpms", "stops", "delays", "warps", "offset")}
    if native is not None:
        if "error" in native:
            raise ValueError(native["error"])
        if not native["bpms"]:
            raise ValueError("no known positive BPM")
        clock = SSCWarpTiming(**native)
        # After each native event, positive slope determines the effective BPM.
        # A zero slope is a warp, not a playable tempo.
        points = [(math.floor(t * 1000 + 1e-7), 60 / (48 * slope))
                  for t, slope in zip(clock.after, clock.slopes) if slope > 0]
    else:
        if not timing["bpms"]:
            raise ValueError("no known positive BPM")
        points = [(math.floor(1000 * loader._beat_to_seconds(
            beat, timing["bpms"], timing["stops"], timing["delays"], timing["offset"]) + 1e-7), bpm)
                  for beat, bpm in timing["bpms"]]
    by_time = {}
    for t, bpm in points:
        if not math.isfinite(bpm) or bpm <= 0:
            raise ValueError("invalid effective BPM")
        by_time[t] = bpm
    if not by_time:
        raise ValueError("no playable timing points")
    return sorted(by_time.items())


def synthetic_osu(notes, points, od):
    """Temporary representation only; do not modify the installation."""
    lines = ["osu file format v14", "", "[General]", "Mode:3",
             "", "[Metadata]", "Title:Tracker", "Artist:Tracker", "Version:4K",
             "", "[Difficulty]", "CircleSize:4", f"OverallDifficulty:{od}",
             "", "[TimingPoints]"]
    lines.extend(f"{t},{60000/bpm:.12g},4,2,0,100,1,0" for t, bpm in points)
    lines.extend(("", "[HitObjects]"))
    for c, h, t in sorted(notes, key=lambda n: (n[1], n[0], n[2] or 0)):
        x = 64 + 128 * c
        if t is not None and t > h:
            lines.append(f"{x},192,{h},128,0,{t}:0:0:0:0:")
        else:
            lines.append(f"{x},192,{h},1,0,0:0:0:0:")
    return "\n".join(lines) + "\n"


class DanEngine(Engine):
    def estimate(self, source, od, rate, *, theoretical_rate=False):
        kind, original, points, notes = source
        text = original if kind == "original_osu" else synthetic_osu(notes, points, od)
        self.process.stdin.write(json.dumps({"osu_text": text, "expected_notes": notes,
            "od": od, "rate": rate, "adjust_vibro": True,
            **({"theoretical_rate":True} if theoretical_rate else {})}, allow_nan=False) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise ValueError(f"Dan worker terminated (exit={self.process.poll()})")
        result = json.loads(line)
        if "error" in result:
            raise ValueError(result["error"])
        if (result.get("version") != VERSION or result.get("upstream_revision") != UPSTREAM_REV
                or result.get("rate") != rate or result.get("od") != od):
            raise ValueError("unexpected Dan worker response")
        if theoretical_rate and (result.get("theoretical_rate") is not True or
                                 result.get("classifier_rate")!=rate):
            raise ValueError("exact theoretical rate not corroborated")
        return result

    def estimate_theoretical(self, source, od, rate):
        import os
        value=os.environ.get("MANIAHUB_THEORETICAL_RATE_ENGINE")
        if not value:
            raise ValueError("exact theoretical rate engine not configured")
        path=Path(value).resolve(strict=True)
        if path==self.path:
            raise ValueError("theoretical engine must be separate from ordinary engine")
        meta=json.loads(path.with_suffix(path.suffix+".json").read_text(encoding="utf-8"))
        if (meta.get("policy")!="isolated_exact_theoretical_rate_v1" or
                meta.get("upstream_revision")!=UPSTREAM_REV or
                meta.get("binary_sha256")!=file_digest(path)):
            raise ValueError("theoretical engine binary manifest differs")
        with DanEngine(path) as worker:
            return worker.estimate(source,od,rate,theoretical_rate=True)


class DanStateCache(StateCache):
    """Reuse the phase 2 cache schema without changing SSR counters."""
    def __init__(self, path):
        super().__init__(path)
        self.hits["dan"] = 0
        self.misses["dan"] = 0
        self.hits["replay"] = 0
        self.misses["replay"] = 0


def cacheable_verdict(result, od, rate):
    if not isinstance(result, dict):
        return False
    if (result.get("version") != VERSION or result.get("upstream_revision") != UPSTREAM_REV
            or result.get("od") != od or result.get("rate") != rate
            or result.get("supported") is not True or result.get("companella_pending") is not False
            or result.get("category") not in ("rice", "ln", "hybrid", "unrated")
            or not isinstance(result.get("structurally_eligible"), bool)
            or "primary" not in result or "rice" not in result or "ln" not in result):
        return False
    for side in ("primary", "rice", "ln"):
        half = result[side]
        if half is not None and (not isinstance(half, dict)
                or not isinstance(half.get("raw_dan"), (int, float))
                or not math.isfinite(half["raw_dan"])
                or half.get("family") not in ("rice", "ln")):
            return False
    msd = result.get("msd")
    if not isinstance(msd, dict) or msd.get("etternaVersion") != "0.72.3":
        return False
    values = msd.get("values")
    if not isinstance(values, dict) or not set(("Overall", "Stream", "Jumpstream",
            "Handstream", "Stamina", "JackSpeed", "Chordjack", "Technical", "LN")) <= values.keys():
        return False
    return all(isinstance(v, (int, float)) and math.isfinite(v) and v >= 0
               for v in values.values())


class CachedDanEngine:
    """Cache raw chart verdicts, not OD selection or player eligibility."""
    def __init__(self, engine, state):
        self.engine = engine
        self.state = state
        self.namespace = digest([file_digest(engine.path), VERSION, UPSTREAM_REV,
                                 OD_POLICY, file_digest(__file__)])
        self.engine_runs = 0

    def estimate(self, source, od, rate):
        # Source includes original text or exact normalized timing and notes.
        key = digest([self.namespace, source, od, rate, True])
        hit = self.state.get("dan", key)
        if cacheable_verdict(hit, od, rate):
            return hit
        if hit is not None:
            self.state.hits["dan"] -= 1
            self.state.misses["dan"] += 1
        self.engine_runs += 1
        result = self.engine.estimate(source, od, rate)
        if cacheable_verdict(result, od, rate):
            self.state.put("dan", key, result)
        return result


    def estimate_theoretical(self, source, od, rate):
        # Separate engine and provenance; do not share ordinary Dan cache.
        return self.engine.estimate_theoretical(source,od,rate)


def classify_one(chart, rates, engine, *, theoretical_rates=False):
    source = chart_source(chart)
    initial = None
    if source[0] == "original_osu":
        od = chart["original_od"]
        reason = "original_osu"
        base = engine.estimate(source, od, 1.0)
    else:
        # Exactly one OD assignment from a 1.0x, OD9 bootstrap. Then freeze
        # the reference OD, even if the final Dan crosses a tier boundary.
        initial = engine.estimate(source, FALLBACK_OD, 1.0)
        od, reason = choose_reference_od(initial)
        base = initial if od == FALLBACK_OD else engine.estimate(source, od, 1.0)
    reference_dan_assignment = None
    if initial is not None:
        halves = relevant_halves(initial)
        if halves:
            selected_half = max(
                halves, key=lambda h: (h["raw_dan"], od_for_half(h) or FALLBACK_OD))
            if negative_raw_dan_floor(selected_half):
                reference_dan_assignment = {
                    "policy": "negative_raw_dan_floor_v1",
                    "family": selected_half["family"],
                    "raw_dan_original": selected_half["raw_dan"],
                    "assigned_label": "1",
                }
    verdicts = {"1": base}
    errors = {}
    for rate in sorted(set(rates) - {1.0}):
        label = format(rate, ".15g")
        if not supported_rate(rate):
            if not theoretical_rates or not math.isfinite(rate) or rate<=0:
                errors[label] = "outside supported interval: 0.4 < rate < 2.5"
                continue
            try:
                verdicts[label]=engine.estimate_theoretical(source,od,rate)
            except (OSError,ValueError,TypeError,KeyError,ArithmeticError) as exc:
                errors[label]=str(exc)
            continue
        try:
            verdicts[label] = engine.estimate(source, od, rate)
        except ValueError as exc:
            errors[label] = str(exc)
    for result in verdicts.values():
        result["chart_dan_candidate_sides"] = chart_dan_candidates(result)
    section_audit=None
    if base.get("hybrid") is True:
        from .hybrid_credit import ln_window_audit
        section_audit=ln_window_audit(source[3])
    return {"status": "calculated", "transport": source[0],
            **({"ln_window_audit":section_audit} if section_audit else {}),
            "original_od": chart["original_od"], "reference_od": od, "od_policy": OD_POLICY,
            "od_source": reason, "bootstrap_at_od9": initial,
            "bootstrap_final_category_changed": initial is not None and initial["category"] != base["category"],
            "reference_dan_assignment": reference_dan_assignment,
            "rate_verdicts": verdicts, "rate_errors": errors,
            "player_dan_credit": None}


def sample_keys(charts, limit):
    if not limit or limit >= len(charts):
        return sorted(charts)
    bins = defaultdict(list)
    for key, chart in sorted(charts.items()):
        notes = chart["notes"]
        share = sum(t is not None and t > h for _, h, t in notes) / len(notes)
        bins[(chart["format"], "rice" if share < .1 else "mixed" if share < .6 else "hold")].append(key)
    chosen = []
    while len(chosen) < limit:
        for bucket in bins.values():
            if bucket and len(chosen) < limit:
                chosen.append(bucket.pop(0))
    return chosen


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--etterna", required=True, type=Path)
    p.add_argument("--profile", type=Path)
    p.add_argument("--cache", type=Path, help="read-only Etterna cache.db")
    p.add_argument("--state-cache", type=Path, help="Separate persistent Tracker SQLite cache")
    p.add_argument("--engine", type=Path, default=default_dan_engine())
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--limit-charts", type=int, default=0, help="0 = all resolved charts")
    p.add_argument("--played-rates", action="store_true", help="also evaluate each chart's played rates")
    args = p.parse_args()
    if args.limit_charts < 0:
        p.error("limit must be nonnegative")
    root = args.etterna.resolve()
    output = args.output.resolve()
    profile = args.profile
    if profile is None:
        candidates = discover_profiles(root)
        if len(candidates) != 1:
            p.error("Specify --profile")
        profile = candidates[0]
    profile = profile.resolve()
    engine_path = args.engine.resolve()
    source_cache = (args.cache or root / "Cache" / "cache.db").resolve()
    protected = (profile, source_cache, engine_path)
    if output.is_relative_to(root) or output.exists() or output in protected:
        p.error("use a new output file outside Etterna and separate from input files")
    state_path = args.state_cache.resolve() if args.state_cache else None
    if state_path and (state_path.is_relative_to(root) or state_path in (*protected, output)):
        p.error("state cache must be outside Etterna and separate from inputs, engine and report")
    if not args.engine.is_file():
        p.error("build with cargo build --release --manifest-path dan-engine/Cargo.toml")
    start = time.perf_counter()
    with DanStateCache(state_path) if state_path else nullcontext() as state:
        report = import_profile(root, profile, args.cache, state=state)
        charts = report["charts"]
        rates = defaultdict(set)
        if args.played_rates:
            for play in report["scores"]:
                rates[play["chart_key"]].add(play["rate"])
        selected = sample_keys(charts, args.limit_charts)
        results = {}
        engine_runs = 0
        with DanEngine(args.engine) as engine:
            worker = CachedDanEngine(engine, state) if state else engine
            for i, key in enumerate(selected, 1):
                chart = charts[key]
                try:
                    results[key] = classify_one(chart, rates[key], worker)
                except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as exc:
                    results[key] = {"status": "unresolved", "error": str(exc),
                                    "reference_od": None, "player_dan_credit": None}
                if i % 20 == 0 or i == len(selected):
                    print(f"Dan: {i}/{len(selected)}", file=sys.stderr)
            engine_runs = worker.engine_runs if state else None
        state_summary = state.summary() if state else None
    calculated = [r for r in results.values() if r["status"] == "calculated"]
    summary = {"resolved_input_charts": len(charts), "evaluated_charts": len(selected),
               "statuses": dict(Counter(r["status"] for r in results.values())),
               "categories_1x": dict(Counter(r["rate_verdicts"]["1"]["category"] for r in calculated)),
               "od_sources": dict(Counter(r["od_source"] for r in calculated)),
               "reference_ods": dict(Counter(str(r["reference_od"]) for r in calculated)),
               "rate_verdicts": sum(len(r["rate_verdicts"]) for r in calculated),
               "rate_errors": sum(len(r["rate_errors"]) for r in calculated),
               "candidate_charts_1x": sum(bool(r["rate_verdicts"]["1"]["chart_dan_candidate_sides"]) for r in calculated),
               "seconds": round(time.perf_counter() - start, 3),
               "player_dan_credit": None, "provisional": True}
    # Enrich only the report after raw calculation/cache access is complete.
    summary["vibro_display_version"] = PRESENTATION_VERSION
    summary["vibro_display_counts"] = annotate_report(results)
    if state_summary is not None:
        summary["state_cache"] = state_summary
        summary["dan_engine_runs"] = engine_runs
    with output.open("x", encoding="utf-8") as f:
        json.dump({"schema": VERSION, "upstream_revision": UPSTREAM_REV,
                   "summary": summary, "charts": results}, f, indent=2, allow_nan=False)
    print(json.dumps(summary, indent=2))
    return 0 if calculated else 1


if __name__ == "__main__":
    raise SystemExit(main())
