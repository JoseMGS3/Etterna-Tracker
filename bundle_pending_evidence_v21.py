"""Bundle exact chart sources and replay files for unresolved v21 score keys.

Read-only diagnostic export. Does not edit the profile, charts, replays, cache, or
Etterna installation. The archive intentionally includes only source charts and
replay files referenced by the selected ScoreKeys, not the whole profile.
"""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

from tracker.__main__ import import_profile, replay_paths
from tracker.profile import discover_profiles
from audit_pending_v21 import select_pending


def sha256_file(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_add(archive, manifest, source, archive_name, *, kind, score_keys=(), chart_key=None):
    path = Path(source).resolve()
    if not path.is_file():
        manifest["missing_files"].append({
            "kind": kind, "path": str(path), "score_keys": list(score_keys),
            "chart_key": chart_key})
        return
    archive.write(path, archive_name)
    manifest["files"].append({
        "kind": kind, "archive_path": archive_name, "source_path": str(path),
        "size_bytes": path.stat().st_size, "sha256": sha256_file(path),
        "score_keys": list(score_keys), "chart_key": chart_key})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--etterna", required=True, type=Path)
    p.add_argument("--profile", type=Path)
    p.add_argument("--cache", type=Path)
    p.add_argument("--baseline", required=True, type=Path)
    p.add_argument("--external-osu-manifest", type=Path)
    p.add_argument("--output", required=True, type=Path)
    args = p.parse_args()

    root = args.etterna.resolve()
    profile = args.profile.resolve() if args.profile else None
    baseline_path = args.baseline.resolve()
    output = args.output.resolve()
    cache = args.cache.resolve() if args.cache else None
    external_manifest = args.external_osu_manifest.resolve() if args.external_osu_manifest else None

    if not root.is_dir():
        p.error(f"Etterna installation does not exist: {root}")
    if not baseline_path.is_file():
        p.error(f"Baseline report does not exist: {baseline_path}")
    if output.exists():
        p.error(f"Output already exists; choose a new filename: {output}")
    if output.is_relative_to(root):
        p.error("Write the ZIP outside the Etterna installation")
    if cache and not cache.is_file():
        p.error(f"Etterna cache does not exist: {cache}")
    if external_manifest and not external_manifest.is_file():
        p.error(f"External OSU manifest does not exist: {external_manifest}")
    if profile is None:
        found = discover_profiles(root)
        if len(found) != 1:
            p.error("Specify --profile; discovered profiles: " + ", ".join(map(str, found)))
        profile = found[0].resolve()
    if not profile.is_file():
        p.error(f"Profile file does not exist: {profile}")

    try:
        baseline = json.loads(baseline_path.read_text(encoding="utf-8-sig"))
        selected = select_pending(baseline)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        p.error(f"Cannot read baseline/selection: {exc}")
    if not selected:
        p.error("No targeted pending ScoreKeys found in baseline")

    # replay_candidates=True preserves all successfully normalized candidates
    # for ambiguous ChartKeys; it does not select one as the played source.
    report = import_profile(root, profile, cache, replay_candidates=True)
    selected_keys = set(selected)
    plays = {str(x["score_key"]): x for x in report["scores"]
             if str(x["score_key"]) in selected_keys}
    missing_scores = sorted(selected_keys - set(plays))
    if not plays:
        p.error("None of the selected ScoreKeys exist in the current profile")

    manifest = {
        "schema": "replay-pending-evidence-bundle-v21",
        "diagnostic_only": True,
        "baseline": {"filename": baseline_path.name,
                     "sha256": sha256_file(baseline_path)},
        "profile_path": str(profile),
        "external_osu_manifest": ({
            "filename": external_manifest.name,
            "sha256": sha256_file(external_manifest)
        } if external_manifest else None),
        "selected_score_count": len(selected),
        "scores_found_in_profile": len(plays),
        "scores_missing_from_profile": missing_scores,
        "scores": {}, "files": [], "missing_files": [],
        "chart_issues": {}, "source_candidate_counts": {},
        "privacy_note": "Profile XML is not copied. Only selected replay files and their chart source files are included."
    }

    chart_keys = sorted({plays[k]["chart_key"] for k in plays})
    chart_sources = {}
    for ck in chart_keys:
        candidates = []
        chart = report.get("charts", {}).get(ck)
        if chart is not None:
            candidates.append(chart)
        candidates.extend(report.get("replay_candidates", {}).get(ck, []))
        # Deduplicate by canonical path + SHA, retaining all genuinely distinct sources.
        seen = set()
        unique = []
        for c in candidates:
            ident = (str(c.get("path")), c.get("file_sha256"))
            if ident not in seen:
                seen.add(ident)
                unique.append(c)
        issue_lines = report.get("chart_issues", {}).get(ck, [])
        if issue_lines:
            import re
            # Normalization failures return no chart object. Recover only the
            # literal source paths already recorded in the importer diagnostics.
            for line in issue_lines:
                matches = re.findall(
                    r"([A-Za-z]:\\.*?\.(?:osu|sm|ssc))(?=\s*(?:\(|:|$))",
                    str(line), flags=re.IGNORECASE)
                for match in matches:
                    candidate_path = Path(match)
                    if candidate_path.is_file():
                        resolved_path = candidate_path.resolve()
                        ident = (str(resolved_path), sha256_file(resolved_path))
                        if ident not in seen:
                            seen.add(ident)
                            unique.append({
                                "path": str(resolved_path), "file_sha256": ident[1],
                                "chart_index": None,
                                "format": resolved_path.suffix[1:].lower(),
                                "original_od": None,
                                "warnings": ["normalization failed; see chart_issues"]})
            manifest["chart_issues"][ck] = issue_lines
        chart_sources[ck] = unique
        manifest["source_candidate_counts"][ck] = len(unique)

    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        if external_manifest:
            safe_add(archive, manifest, external_manifest,
                     f"manifests/{external_manifest.name}", kind="external_osu_manifest")
        for sk, play in sorted(plays.items()):
            selection_item = selected[sk]
            manifest["scores"][sk] = {
                "chart_key": play.get("chart_key"), "song": play.get("song"),
                "pack": play.get("pack"), "rate": play.get("rate"),
                "date_time": play.get("date_time"), "wife_score": play.get("wife_score"),
                "grade": play.get("grade"), "valid": play.get("valid"),
                "modifiers": play.get("modifiers"),
                "baseline_problem": selection_item.get("matched_problem"),
                "baseline_reason": selection_item.get("baseline_reason"),
                "chart_status": play.get("chart_status"),
                "chart_source_ambiguous": play.get("chart_source_ambiguous"),
                "chart_od_ambiguous": play.get("chart_od_ambiguous"),
            }
            for label, source in sorted(play.get("replay_paths", {}).items()):
                archive_name = f"replays/{sk}/{label}/{Path(source).name}"
                safe_add(archive, manifest, source, archive_name,
                         kind=f"replay:{label}", score_keys=[sk],
                         chart_key=play.get("chart_key"))

        for ck, candidates in chart_sources.items():
            related = sorted(sk for sk, play in plays.items() if play["chart_key"] == ck)
            for i, chart in enumerate(candidates, 1):
                source = chart.get("path")
                if not source:
                    continue
                basename = Path(source).name
                archive_name = f"charts/{ck}/candidate-{i}/{basename}"
                safe_add(archive, manifest, source, archive_name,
                         kind="chart_source", score_keys=related, chart_key=ck)
                # Preserve exact metadata even when a file cannot be copied.
                manifest.setdefault("chart_candidates", {}).setdefault(ck, []).append({
                    "archive_path": archive_name, "source_path": str(source),
                    "chart_index": chart.get("chart_index"),
                    "format": chart.get("format"),
                    "original_od": chart.get("original_od"),
                    "file_sha256": chart.get("file_sha256"),
                    "warnings": chart.get("warnings"),
                    "zero_duration_holds": chart.get("zero_duration_holds"),
                    "note_count": len(chart.get("notes", [])),
                })

        archive.writestr("manifest.json",
                         json.dumps(manifest, indent=2, ensure_ascii=True, allow_nan=False))
        archive.writestr("README.txt",
            "Read-only Etterna Tracker v21 evidence bundle.\n"
            "Contains only selected ScoreKey replay files and candidate chart sources.\n"
            "The full profile XML is deliberately excluded.\n"
            "Send this ZIP back for exact investigation.\n")

    print(json.dumps({
        "output": str(output), "selected": len(selected),
        "scores_found": len(plays), "missing_scores": len(missing_scores),
        "chart_keys": len(chart_keys),
        "chart_sources": sum(len(v) for v in chart_sources.values()),
        "files_added": len(manifest["files"]),
        "files_missing": len(manifest["missing_files"]),
        "chart_issues": len(manifest["chart_issues"]),
    }, indent=2))


if __name__ == "__main__":
    main()
