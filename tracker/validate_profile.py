"""Read-only real-profile acceptance; all reports and temporary data stay local."""
import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import tempfile
import time

from .__main__ import import_profile
from .families import equivalent, geometry
from .profile import discover_profiles
from .ssr import Engine, calculate_profile, default_engine, select_rating_plays
from .state import StateCache, CachedEngine, file_digest


def stable_report(report):
    """Exclude only instrumentation; compare all scores, charts and ratings."""
    result = deepcopy(report)
    result["summary"].pop("state_cache", None)
    result["ssr_summary"].pop("calc_runs", None)
    return result


def family_review(report):
    groups = defaultdict(list)
    for key, chart in report["charts"].items():
        groups[chart["chart_family"]].append((key, chart))
    rows = []
    bad_pairs = 0
    for family, members in sorted(groups.items()):
        if len(members) < 2:
            continue
        geometries = [geometry(chart["notes"]) for _, chart in members]
        for i, a in enumerate(geometries):
            for b in geometries[i + 1:]:
                if not equivalent(a, b):
                    bad_pairs += 1
        rows.append({"family": family, "members": [
            {"chart_key": key, "title": c.get("title"), "path": c.get("path"),
             "format": c.get("format"), "note_count": len(c["notes"]),
             "span_ms": g[2],
             "relative_rate_to_first": geometries[0][2] / g[2] if g[2] else None}
            for (key, c), g in zip(members, geometries)]})
    chosen = select_rating_plays(report["scores"])
    counts = Counter(p["chart_family"] for p in chosen)
    # Isolate the family cap effect with the same updated Overall-first selection.
    no_family = select_rating_plays([dict(p, chart_family=None) for p in report["scores"]])
    return rows, {"families": len(groups), "multi_chart_families": len(rows),
                  "charts_in_multi_chart_families": sum(len(r["members"]) for r in rows),
                  "non_equivalent_pairs": bad_pairs,
                  "families_over_two_selected_plays": sum(v > 2 for v in counts.values()),
                  "selected_with_family_cap": len(chosen),
                  "selected_with_chartkey_cap_only": len(no_family)}


def run_import(root, profile, source_cache, engine_path, state_path):
    start = time.perf_counter()
    with StateCache(state_path) as state:
        report = import_profile(root, profile, source_cache, state=state)
        imported = time.perf_counter()
        with Engine(engine_path) as engine:
            calculate_profile(report, CachedEngine(engine, state))
        report["summary"]["state_cache"] = state.summary()
    end = time.perf_counter()
    return report, {"total_seconds": round(end - start, 3),
                    "import_seconds": round(imported - start, 3),
                    "ssr_seconds": round(end - imported, 3),
                    "calc_runs": report["ssr_summary"]["calc_runs"],
                    "cache": report["summary"]["state_cache"]}


def write_json(path, value):
    with path.open("x", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--etterna", type=Path, required=True)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--cache", type=Path, help="Etterna source cache.db")
    parser.add_argument("--engine", type=Path, default=default_engine())
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    root = args.etterna.resolve()
    profile = args.profile
    if profile is None:
        candidates = discover_profiles(root)
        if len(candidates) != 1:
            parser.error("Specify --profile")
        profile = candidates[0]
    profile = profile.resolve()
    out = args.output_dir.resolve()
    if out.is_relative_to(root):
        parser.error("Output must be outside Etterna")
    out.mkdir(parents=True, exist_ok=False)
    fingerprint = file_digest(profile)
    with tempfile.TemporaryDirectory(prefix="etterna-acceptance-", dir=out) as work:
        work = Path(work)
        print("Cold import (fresh isolated SQLite)...", flush=True)
        cold, cold_metrics = run_import(root, profile, args.cache, args.engine, work / "state.db")
        print("Warm import (same SQLite, reopened)...", flush=True)
        warm, warm_metrics = run_import(root, profile, args.cache, args.engine, work / "state.db")
        unchanged_profile = file_digest(profile) == fingerprint
        equal = stable_report(cold) == stable_report(warm)
        rows, families = family_review(warm)
        write_json(out / "family-review.local.json", rows)
        # Supply only chart data to the reference harness, not scores or profile history.
        chart_report = work / "chart-input.json"
        write_json(chart_report, {"charts": warm["charts"]})
        validator = Path(__file__).resolve().parent.parent / "scripts" / "validate-ssr.mjs"
        print("Independent reference SSR comparison...", flush=True)
        completed = subprocess.run(["node", str(validator), str(args.reference.resolve()),
                                    str(args.engine.resolve()), str(chart_report)],
                                   capture_output=True, text=True, encoding="utf-8")
        try:
            parity = json.loads(completed.stdout)
        except ValueError:
            parity = {"failures": [{"kind": "reference did not return JSON"}]}
        write_json(out / "parity.local.json", {"exit_code": completed.returncode,
                   "result": parity, "stderr": completed.stderr, "stdout": completed.stdout})
        statuses = warm["ssr_summary"]["statuses"]
        fallback_count = sum(bool((p.get("ssr") or {}).get("extrapolation_fallback"))
                             for p in warm["scores"])
        checks = {"profile_unchanged": unchanged_profile,
                  "all_results_equal": equal,
                  "warm_zero_engine_runs": warm_metrics["calc_runs"] == 0,
                  "nonempty_profile_and_ssrs": bool(warm["scores"] and statuses.get("calculated", 0)),
                  "no_engine_errors": not (statuses.get("engine_error", 0) or
                                           statuses.get("invalid_engine_output", 0) or fallback_count),
                  "family_invariants": not (families["non_equivalent_pairs"] or
                                            families["families_over_two_selected_plays"]),
                  "real_chart_parity": completed.returncode == 0 and parity.get("realCharts", 0) > 0}
        summary = {"checks": checks, "automatic_pass": all(checks.values()),
                   "manual_family_review_required": bool(rows),
                   "scores": warm["summary"]["scores"],
                   "matched_charts": warm["summary"]["matched_4k_charts"],
                   "ssr_statuses": statuses,
                   "ratings": warm["ssr_summary"]["ratings"],
                   "families": families, "cold": cold_metrics, "warm": warm_metrics,
                   "speedup": round(cold_metrics["total_seconds"] / warm_metrics["total_seconds"], 3)
                              if warm_metrics["total_seconds"] else None,
                   "parity": {k: parity.get(k) for k in ("revision", "syntheticCharts", "realCharts",
                               "expectedValues", "compared", "maxError", "statuses", "syntheticStatuses")},
                   "parity_failure_count": len(parity.get("failures", []))}
        write_json(out / "summary.json", summary)
        print(json.dumps(summary, indent=2, allow_nan=False))
        print("Review local family groups before merging.", flush=True)
        return 0 if summary["automatic_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
