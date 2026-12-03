"""Audit only the unresolved replay scores selected from a v20 baseline.

This is a diagnostic runner. It does not edit Etterna files, replay data, or scores,
and the generated report never grants player Dan credit.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import zipfile

from tracker.__main__ import import_profile
from tracker.dan import DanStateCache, default_dan_engine
from tracker.profile import discover_profiles
from tracker.replay_external_sources import add_external_osu_candidates
from tracker.replay_parallel import execute_profile, worker_count


TARGETS = (
    ("unmatched replay marker", "unmatched replay marker"),
    ("ambiguous chart source", "ambiguous chart source"),
    ("unsupported input sequence", "unsupported input sequence"),
    ("chart normalization warnings", "chart normalization warnings"),
    ("reference od unresolved", "reference OD unresolved"),
    ("not an eligible verdict at played rate", "not an eligible verdict at played rate"),
    ("unsupported osu object type", "unsupported osu object type"),
    ("osu native row overlap or collision", "osu native row overlap or collision"),
)
NON_PENDING = {"simulated", "diagnostic_simulated", "simulated_ambiguous_variant"}


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _strings(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from _strings(child)


def _baseline_score_records(data):
    scores = data.get("scores")
    if isinstance(scores, dict):
        for key, record in scores.items():
            if isinstance(record, dict):
                yield str(record.get("score_key") or key), record
    elif isinstance(scores, list):
        for record in scores:
            if isinstance(record, dict) and record.get("score_key"):
                yield str(record["score_key"]), record
    else:
        raise ValueError("The baseline JSON must contain a scores object or array")


def select_pending(data):
    """Return targeted unresolved score keys and their matching diagnostic."""
    selected = {}
    for score_key, record in _baseline_score_records(data):
        if str(record.get("status", "")).casefold() in NON_PENDING:
            continue
        diagnostic = " | ".join(_strings(record)).casefold()
        for phrase, label in TARGETS:
            if phrase in diagnostic:
                selected[score_key] = {
                    "score_key": score_key,
                    "baseline_status": record.get("status"),
                    "matched_problem": label,
                    "baseline_reason": record.get("reason") or record.get("error"),
                }
                break
    return selected


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--etterna", required=True, type=Path)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--upstream", required=True, type=Path)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--external-osu-manifest", type=Path)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--state-cache", type=Path)
    parser.add_argument("--engine", type=Path, default=default_dan_engine())
    parser.add_argument("--node", default="node")
    parser.add_argument("--workers", default="1")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    root = args.etterna.resolve()
    upstream = args.upstream.resolve()
    baseline_path = args.baseline.resolve()
    output = args.output.resolve()
    profile = args.profile.resolve() if args.profile else None
    engine = args.engine.resolve()
    cache = args.cache.resolve() if args.cache else None
    manifest = args.external_osu_manifest.resolve() if args.external_osu_manifest else None
    state_path = args.state_cache.resolve() if args.state_cache else None

    for label, path in (("Etterna installation", root), ("upstream project", upstream),
                        ("baseline report", baseline_path), ("Dan engine", engine)):
        if not path.exists():
            parser.error(f"{label} does not exist: {path}")
    if manifest and not manifest.is_file():
        parser.error(f"external OSU manifest does not exist: {manifest}")
    if cache and not cache.is_file():
        parser.error(f"Etterna cache does not exist: {cache}")
    if output.exists():
        parser.error(f"Output already exists; choose a new filename: {output}")
    if output.is_relative_to(root) or output.is_relative_to(upstream):
        parser.error("Write the ZIP outside Etterna and the upstream project")
    if output == baseline_path or (manifest and output == manifest):
        parser.error("Output must be separate from input files")
    if state_path and (state_path.is_relative_to(root) or state_path.is_relative_to(upstream)
                       or state_path in (output, baseline_path, profile, cache, engine, manifest)):
        parser.error("State cache must be separate from all input files and installations")

    try:
        workers = worker_count(args.workers)
    except ValueError as exc:
        parser.error(str(exc))

    if profile is None:
        candidates = discover_profiles(root)
        if len(candidates) != 1:
            parser.error("Specify --profile; discovered profiles: " +
                         ", ".join(map(str, candidates)))
        profile = candidates[0].resolve()
    if not profile.is_file():
        parser.error(f"Profile file does not exist: {profile}")

    try:
        baseline = json.loads(baseline_path.read_text(encoding="utf-8-sig"))
        selection = select_pending(baseline)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        parser.error(f"Could not read/select the baseline report: {exc}")
    if not selection:
        parser.error("No pending score matched the eight v21 target diagnostics in the baseline")

    selected_keys = set(selection)
    print(f"Baseline target scores selected: {len(selected_keys)}", file=sys.stderr)

    with DanStateCache(state_path) if state_path else _NullContext() as state:
        report = import_profile(root, profile, cache, state=state, replay_candidates=True)
    current_keys = {str(play["score_key"]) for play in report["scores"]}
    missing_keys = sorted(selected_keys - current_keys)
    selected_now = selected_keys & current_keys
    if not selected_now:
        parser.error("None of the baseline score keys exist in the current Etterna profile")
    if missing_keys:
        print(f"Warning: {len(missing_keys)} baseline score keys are absent from the current profile",
              file=sys.stderr)

    if manifest:
        report["external_source_audit"] = add_external_osu_candidates(report, manifest)

    result = execute_profile(
        report, root, engine, upstream, args.node, state_path,
        workers=workers, selected_keys=selected_now, full=True, replay_cache=False)

    selected_baseline = {key: selection[key] for key in sorted(selection)}
    payload = {
        "schema": "replay-pending-audit-v21",
        "diagnostic_only": True,
        "player_dan_credit": None,
        "baseline": {
            "filename": baseline_path.name,
            "sha256": sha256_file(baseline_path),
            "schema": baseline.get("schema"),
        },
        "source_manifest": ({
            "filename": manifest.name,
            "sha256": sha256_file(manifest),
            "audit": report.get("external_source_audit"),
        } if manifest else None),
        "selection": {
            "target_count": len(selection),
            "present_in_current_profile": len(selected_now),
            "missing_from_current_profile": missing_keys,
            "by_problem": {
                label: sum(item["matched_problem"] == label for item in selection.values())
                for _, label in TARGETS
            },
            "scores": selected_baseline,
        },
        "import": {
            "summary": report.get("summary"),
            "discovery_audit": report.get("discovery_audit"),
            "chart_issues": report.get("chart_issues"),
        },
        "result": result,
    }

    output.parent.mkdir(parents=True, exist_ok=True)
    readme = (
        "Etterna Tracker v21 pending-score audit\n"
        "Diagnostic only: this report does not grant player Dan credit.\n"
        "It contains the selected baseline diagnostics and the fresh full-pilot results.\n"
        "Send audit-v21.json back for review.\n"
    )
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("README.txt", readme)
        archive.writestr("audit-v21.json",
                         json.dumps(payload, indent=2, ensure_ascii=True, allow_nan=False))
        archive.writestr("selection.json",
                         json.dumps(payload["selection"], indent=2, ensure_ascii=True,
                                    allow_nan=False))

    print(json.dumps({
        "output": str(output),
        "selected": len(selected_keys),
        "processed": len(selected_now),
        "missing_from_profile": len(missing_keys),
        "summary": result.get("summary"),
    }, indent=2))
    return 0


class _NullContext:
    def __enter__(self):
        return None

    def __exit__(self, exc_type, exc_value, traceback):
        return False


if __name__ == "__main__":
    raise SystemExit(main())
