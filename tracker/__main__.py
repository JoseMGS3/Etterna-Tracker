"""Phase 1 command line diagnostic, not the final application."""
import argparse
from collections import Counter
from contextlib import nullcontext
import json
import sys
import sqlite3
from pathlib import Path

from .profile import discover_profiles, read_profile
from .charts import build_index, resolve_chart, normalize
from .state import StateCache, CachedEngine, cached_normalizer


def replay_paths(root, key):
    # ScoreKey must be a basename; never traverse outside Save.
    if not key or Path(key).name != key or "/" in key or "\\" in key or key in (".", ".."):
        return {}
    result = {}
    for name in ("Replays", "ReplaysV2", "InputData"):
        p = Path(root) / "Save" / name / key
        if p.is_file():
            result[name] = str(p)
    compressed = Path(root) / "Save" / "InputData" / (key + "z")
    if compressed.is_file():
        result["InputDataCompressed"] = str(compressed)
    return result


def import_profile(root, profile, cache=None, *, state=None, replay_candidates=False, discovery_provider=None):
    scores, issues = read_profile(profile)
    index = build_index(root, cache, issues=issues)
    normalizer = cached_normalizer(state) if state is not None else normalize
    resolved = {}
    candidates = {} if replay_candidates else None
    discovery, discovery_audit = {}, None
    if replay_candidates:
        from .replay_discovery import discover_missing_osu
        discovery, discovery_audit = (discovery_provider or discover_missing_osu)(
            root, scores, index, normalizer=normalizer)
    plays, charts = [], {}
    for score in scores:
        if score.chart_key not in resolved:
            resolved[score.chart_key] = resolve_chart(index, score.chart_key, normalizer=normalizer,
                                                     candidate_sink=candidates)
        status, chart, errors = resolved[score.chart_key]
        if status == "missing_chart" and score.chart_key in discovery:
            candidates[score.chart_key] = discovery[score.chart_key]
            status = "discovered_key_candidate"
        if chart is not None:
            charts[score.chart_key] = chart
        plays.append({**score.to_dict(), "chart_status": status,
                      "chart_source_ambiguous": (chart["source_ambiguous"] if chart is not None else None),
                      "chart_od_ambiguous": (chart["od_ambiguous"] if chart is not None else None),
                      "replay_paths": replay_paths(root, score.score_key),
                      **({"non_4k_stepstypes":sorted({str(c.stepstype).strip().casefold()
                            for c in index.get(score.chart_key,[])})} if status=="non_4k" else {})})
    return {"schema_version": 1, "profile": str(profile),
            "summary": {"scores": len(plays), "indexed_keys": len(index),
                        "matched_4k_charts": len(charts),
                        "statuses": dict(Counter(p["chart_status"] for p in plays))},
            "issues": issues, "chart_issues": {k: v[2] for k, v in resolved.items() if v[2]},
            "scores": plays, "charts": charts,
            **({"replay_candidates": candidates, "discovery_audit": discovery_audit}
               if replay_candidates else {})}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--etterna", type=Path, required=True)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--cache", type=Path, help="Etterna source cache.db (read only)")
    parser.add_argument("--state-cache", type=Path, help="Separate persistent Tracker SQLite cache")
    parser.add_argument("--output", type=Path, default=Path("import-report.json"))
    parser.add_argument("--diagnostics-only", action="store_true",
                        help="Write summary and errors without scores or note arrays")
    parser.add_argument("--ssr", action="store_true", help="Calculate provisional native SSRs")
    parser.add_argument("--engine", type=Path, help="Path to the local SSR worker")
    args = parser.parse_args()
    if args.ssr and args.diagnostics_only:
        parser.error("--ssr and --diagnostics-only cannot be combined")
    profile = args.profile
    if profile is None:
        candidates = discover_profiles(args.etterna)
        if len(candidates) != 1:
            parser.error("Specify --profile; found: " + ", ".join(map(str, candidates)))
        profile = candidates[0]
    try:
        output = args.output.resolve()
        protected = args.etterna.resolve()
        if output.is_relative_to(protected) or output == profile.resolve() or (
                args.cache and output == args.cache.resolve()):
            parser.error("Write the report outside the Etterna installation and input files")
        if output.exists():
            parser.error(f"Report already exists: {output}")
        state_path = args.state_cache.resolve() if args.state_cache else None
        if state_path is not None and (state_path.is_relative_to(protected)
                or state_path == output or state_path == profile.resolve()
                or (args.cache and state_path == args.cache.resolve())
                or (args.engine and state_path == args.engine.resolve())):
            parser.error("State cache must be separate from Etterna, input files, engine and report")
        with StateCache(state_path) if state_path else nullcontext() as state:
            report = import_profile(args.etterna, profile, args.cache, state=state)
            if args.ssr:
                from .ssr import Engine, calculate_profile, default_engine
                with Engine(args.engine or default_engine()) as engine:
                    worker = CachedEngine(engine, state) if state else engine
                    calculate_profile(report, worker, progress=lambda n, total: print(
                        f"SSR: {n}/{total} chart/rate groups", file=sys.stderr))
            if state:
                report["summary"]["state_cache"] = state.summary()
        if args.ssr:
            # SSR output does not need the large note arrays.
            report["charts"] = {key: {k: v for k, v in chart.items() if k != "notes"}
                                for key, chart in report["charts"].items()}
        with output.open("x", encoding="utf-8") as stream:
            payload = ({k: report[k] for k in ("summary", "issues", "chart_issues")}
                       if args.diagnostics_only else report)
            json.dump(payload, stream, ensure_ascii=False, indent=2, allow_nan=False)
        for issue in report["issues"]:
            print(f"Warning: {issue}", file=sys.stderr)
        print(json.dumps(report["summary"], indent=2))
        if args.ssr:
            print(json.dumps({k: v for k, v in report["ssr_summary"].items()
                              if k != "rating_score_keys"}, indent=2))
        print(f"Report: {output}")
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Import failed: {exc}\n")


if __name__ == "__main__":
    main()
