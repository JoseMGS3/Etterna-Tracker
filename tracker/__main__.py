"""Phase 1 command line diagnostic, not the final application."""
import argparse
from collections import Counter
import json
import sys
import sqlite3
from pathlib import Path

from .profile import discover_profiles, read_profile
from .charts import build_index, resolve_chart


def replay_paths(root, key):
    # ScoreKey must be a basename; never traverse outside Save.
    if not key or Path(key).name != key or "/" in key or "\\" in key or key in (".", ".."):
        return {}
    result = {}
    for name in ("Replays", "ReplaysV2", "InputData"):
        p = Path(root) / "Save" / name / key
        if p.is_file():
            result[name] = str(p)
    return result


def import_profile(root, profile, cache=None):
    scores, issues = read_profile(profile)
    index = build_index(root, cache, issues=issues)
    resolved = {}
    plays, charts = [], {}
    for score in scores:
        if score.chart_key not in resolved:
            resolved[score.chart_key] = resolve_chart(index, score.chart_key)
        status, chart, errors = resolved[score.chart_key]
        if chart is not None:
            charts[score.chart_key] = chart
        plays.append({**score.to_dict(), "chart_status": status,
                      "chart_source_ambiguous": (chart["source_ambiguous"] if chart is not None else None),
                      "chart_od_ambiguous": (chart["od_ambiguous"] if chart is not None else None),
                      "replay_paths": replay_paths(root, score.score_key)})
    return {"schema_version": 1, "profile": str(profile),
            "summary": {"scores": len(plays), "indexed_keys": len(index),
                        "matched_4k_charts": len(charts),
                        "statuses": dict(Counter(p["chart_status"] for p in plays))},
            "issues": issues, "chart_issues": {k: v[2] for k, v in resolved.items() if v[2]},
            "scores": plays, "charts": charts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--etterna", type=Path, required=True)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--cache", type=Path)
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
        report = import_profile(args.etterna, profile, args.cache)
        output = args.output.resolve()
        protected = args.etterna.resolve()
        if output.is_relative_to(protected) or output == profile.resolve() or (
                args.cache and output == args.cache.resolve()):
            parser.error("Write the report outside the Etterna installation and input files")
        if output.exists():
            parser.error(f"Report already exists: {output}")
        if args.ssr:
            from .ssr import Engine, calculate_profile, default_engine
            with Engine(args.engine or default_engine()) as engine:
                calculate_profile(report, engine, progress=lambda n, total: print(
                    f"SSR: {n}/{total} chart/rate groups", file=sys.stderr))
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
