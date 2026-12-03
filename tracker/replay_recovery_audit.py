"""Read-only diagnostic for unresolved native OSU replay recovery."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

from .charts import resolve_path
from .replay_cached_timing import cache_bpms, coalesce
from .replay_osu_clock import f32, native_stoi, osu_bpms, sections
from .replay_msvc_sort import MSVC_POLICY

TARGETS = {
    "cached BPM timing not uniquely corroborated by source",
    "unsupported osu object type",
}


def timing_audit(lines, cached):
    results = {}
    for policy in ("stable", MSVC_POLICY):
        try:
            raw = osu_bpms(lines, sort_policy=policy)
            original = coalesce(raw)
            common = original.keys() & cached.keys()
            results[policy] = {
                "raw_segments": sorted(raw.items()),
                "coalesced_segments": sorted(original.items()),
                "source_only_rows": sorted(original.keys() - cached.keys()),
                "cache_only_rows": sorted(cached.keys() - original.keys()),
                "different_bpms": [
                    [r, original[r], cached[r],
                     f32(f32(original[r] / 60) * 60) - cached[r]]
                    for r in sorted(common)
                    if abs(f32(f32(original[r] / 60) * 60) - cached[r]) > .000500001
                ],
            }
        except (ValueError, OverflowError) as exc:
            results[policy] = {"error": str(exc)}
    return results


def inspect_source(path, expected, cached):
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest not in expected:
        return {"sha256": digest, "matches_report": False}
    data = sections(raw.decode("utf-8-sig"))
    types = Counter()
    unsupported = Counter()
    examples = defaultdict(list)
    for line in data.get("HitObjects", []):
        fields = line.split(",")
        if len(fields) < 5:
            unsupported["malformed"] += 1
            continue
        try:
            kind = native_stoi(fields[3])
        except ValueError:
            unsupported["invalid_type"] += 1
            continue
        types[str(kind)] += 1
        if kind != 128 and not (kind & 1 and not kind & 128):
            k = str(kind)
            unsupported[k] += 1
            if len(examples[k]) < 12:
                examples[k].append(line)
    points = data.get("TimingPoints", [])
    return {
        "sha256": digest, "matches_report": True,
        "timing_points": points,
        "timing_comparison": timing_audit(points, cached),
        "object_types": dict(types),
        "unsupported_types": dict(unsupported),
        "unsupported_examples": dict(examples),
    }


def audit(root, report):
    root = Path(root).resolve()
    grouped = defaultdict(list)
    for key, score in report["scores"].items():
        if score.get("status") != "pending":
            continue
        failures = [name for name in TARGETS if
                    name in (score.get("reason"), score.get("cached_osu_failure"),
                             score.get("alternate_osu_failure"))]
        if failures:
            grouped[score["chart_key"]].append({
                "score_key": key, "song": score["song"],
                "file_sha256": score.get("file_sha256"),
                "failures": sorted(failures),
            })
    output = {}
    path = root / "Cache" / "cache.db"
    with closing(sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.row_factory = sqlite3.Row
        versions = [r[0] for r in db.execute("SELECT VERSION FROM dbinfo")]
        for key, scores in sorted(grouped.items()):
            entry = {"scores": scores, "cache_rows": []}
            output[key] = entry
            rows = db.execute("""SELECT st.ID AS step_id, st.STEPFILENAME AS filename,
                st.TIMINGDATAID AS timingdataid, s.OFFSET AS song_offset,
                s.BPMS AS bpms, s.STOPS AS stops, s.DELAYS AS delays,
                s.WARPS AS warps, s.FAKES AS fakes
                FROM steps st JOIN songs s ON st.SONGID=s.ID
                WHERE st.CHARTKEY=?""", (key,)).fetchall()
            expected = {s["file_sha256"] for s in scores}
            for row in rows:
                item = dict(row)
                entry["cache_rows"].append(item)
                try:
                    source = resolve_path(root, row["filename"]).resolve(strict=True)
                    if not source.is_relative_to(root / "Songs"):
                        raise ValueError("source outside Songs")
                    item["filename"] = str(source.relative_to(root))
                    cached = cache_bpms(row["bpms"])
                    item["source"] = inspect_source(source, expected, cached)
                    if item["source"]["matches_report"]:
                        # Folder sharing is a hypothesis, never proof of source identity.
                        item["sibling_timings"] = []
                        for sibling in sorted(source.parent.glob("*.osu")):
                            if sibling.resolve() == source or not sibling.resolve().is_relative_to(root / "Songs"):
                                continue
                            try:
                                points = sections(sibling.read_text(encoding="utf-8-sig")).get("TimingPoints", [])
                                item["sibling_timings"].append({
                                    "filename": sibling.name, "timing_points": points,
                                    "comparison": timing_audit(points, cached)})
                            except (OSError, UnicodeError, ValueError) as exc:
                                item["sibling_timings"].append({"filename": sibling.name, "error": str(exc)})
                except (OSError, UnicodeError, ValueError, OverflowError) as exc:
                    item["error"] = str(exc)
    return {"schema": "replay-recovery-audit-v1", "cache_versions": versions,
            "profile_schema": report.get("schema"),
            "chart_count": len(grouped), "score_count": sum(map(len, grouped.values())),
            "charts": output}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--etterna", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.resolve() == args.report.resolve() or args.output.resolve().is_relative_to(args.etterna.resolve()):
        parser.error("output must be a new file outside the Etterna installation and not the input report")
    report = json.loads(args.report.read_text(encoding="utf-8-sig"))
    result = audit(args.etterna, report)
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=True, allow_nan=False)
    print(f"Audited {result['score_count']} scores / {result['chart_count']} charts")


if __name__ == "__main__":
    main()
