"""Read-only replay inventory; no converted accuracy or Dan credit yet.

Format reference: etternagame/etterna Replay.cpp, revision
2d706147cc4bcf95a8ceb24dc4f4129be207f803 (InputData version 3).
"""
import argparse
from collections import Counter
import gzip
import json
import math
import zlib
from pathlib import Path

from .__main__ import replay_paths
from .profile import discover_profiles, read_profile

MAX_REPLAY_BYTES = 64 * 1024 * 1024
FORMAT_REV = "2d706147cc4bcf95a8ceb24dc4f4129be207f803"


def finite(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("nonfinite replay value")
    return value


def read_text(path, compressed=False):
    opener = gzip.open if compressed else open
    with opener(path, "rb") as f:
        data = f.read(MAX_REPLAY_BYTES + 1)
    if len(data) > MAX_REPLAY_BYTES:
        raise ValueError("replay exceeds audit size limit")
    return data.decode("utf-8-sig")


def parse_input(text, score):
    lines = text.splitlines()
    if not lines:
        raise ValueError("empty InputData")
    header = lines[0].split()
    if len(header) != 8:
        raise ValueError("InputData header must contain eight tokens")
    chart, key, rate, song_offset, global_offset, mods, seed, version = header
    if int(version) != 3:
        raise ValueError("unsupported InputData version")
    if chart != score.chart_key or key != score.score_key:
        raise ValueError("InputData identity mismatch")
    rate = finite(rate)
    if rate <= 0 or abs(rate - score.rate) > 0.001:
        raise ValueError("InputData rate mismatch")
    finite(song_offset)
    finite(global_offset)
    int(seed)
    counts = Counter()
    columns = set()
    for line in lines[1:]:
        t = line.split()
        if not t:
            raise ValueError("empty InputData record")
        if t[0] in ("H", "M", "X"):
            expected = {"H": (3, 4), "M": (3,), "X": (5,)}[t[0]]
            if len(t) not in expected:
                raise ValueError("malformed InputData marker")
            tuple(map(int, t[1:]))
            counts[{"H": "hold_drops", "M": "mines", "X": "misses"}[t[0]]] += 1
        else:
            if len(t) != 7 or t[1] not in ("0", "1"):
                raise ValueError("malformed InputData event")
            col = int(t[0])
            finite(t[2])
            int(t[3])
            finite(t[4])
            int(t[5])
            int(t[6])
            columns.add(col)
            counts["presses" if t[1] == "1" else "releases"] += 1
    if not counts["presses"] and not counts["releases"]:
        raise ValueError("InputData has no keyboard events")
    return {"format": "input_v3", "header_verified": True,
            "counts": dict(counts), "columns": sorted(columns),
            "rate": rate, "version": 3}


def parse_replay(text, full):
    counts = Counter()
    widths = set()
    columns = set()
    for line in text.splitlines():
        t = line.split()
        if not t:
            raise ValueError("empty replay record")
        if t[0] == "H":
            if not full or len(t) not in (3, 4):
                raise ValueError("invalid hold marker")
            row, col = map(int, t[1:3])
            if len(t) == 4:
                int(t[3])
            columns.add(col)
            counts["hold_drops"] += 1
        else:
            if len(t) not in ((2, 3, 4) if full else (2,)):
                raise ValueError("invalid replay record width")
            int(t[0])
            finite(t[1])
            widths.add(2 if len(t) == 2 else 3)
            if len(t) >= 3:
                columns.add(int(t[2]))
            if len(t) == 4:
                int(t[3])
            counts["judged_events"] += 1
    if not counts["judged_events"] or len(widths) != 1:
        raise ValueError("empty or mixed replay formats")
    basic = widths == {2}
    if basic and counts["hold_drops"]:
        raise ValueError("basic replay contains hold markers")
    return {"format": "replay_v1" if basic else "replay_v2",
            "header_verified": False, "counts": dict(counts),
            "columns": sorted(columns)}


def audit_score(root, score):
    paths = replay_paths(root, score.score_key)
    evidence = {}
    for name, path in paths.items():
        try:
            p = Path(path).resolve()
            if not p.is_relative_to(Path(root).resolve() / "Save"):
                raise ValueError("replay path outside Save")
            is_input = name in ("InputData", "InputDataCompressed")
            text = read_text(p, compressed=name == "InputDataCompressed")
            row = parse_input(text, score) if is_input else parse_replay(text, name == "ReplaysV2")
            evidence[name] = {"status": "parsed", **row}
        except (OSError, EOFError, ValueError, OverflowError, zlib.error) as exc:
            evidence[name] = {"status": "unresolved", "error": str(exc)}
    # Prefer the full input data, but do not claim exact reconstruction.
    usable = [k for k in ("InputDataCompressed", "InputData", "ReplaysV2", "Replays")
              if evidence.get(k, {}).get("status") == "parsed"]
    preferred = usable[0] if usable else None
    return {"available_formats": sorted(paths), "evidence": evidence,
            "preferred_source": preferred,
            "status": "parsed" if preferred else "unresolved" if paths else "missing",
            "player_dan_credit": None}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--etterna", type=Path, required=True)
    p.add_argument("--profile", type=Path)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    root, output = args.etterna.resolve(), args.output.resolve()
    profile = args.profile
    if profile is None:
        profiles = discover_profiles(root)
        if len(profiles) != 1:
            p.error("Specify --profile")
        profile = profiles[0]
    if output.is_relative_to(root) or output == profile.resolve() or output.exists():
        p.error("use a new report outside Etterna and the profile")
    scores, issues = read_profile(profile)
    rows = {s.score_key: audit_score(root, s) for s in scores}
    summary = {"scores": len(scores),
               "statuses": dict(Counter(r["status"] for r in rows.values())),
               "available_formats": dict(Counter(k for r in rows.values() for k in r["available_formats"])),
               "preferred_formats": dict(Counter(r["evidence"][r["preferred_source"]]["format"]
                    for r in rows.values() if r["preferred_source"])),
               "input_v3_verified_headers": sum(any(e.get("header_verified") is True
                    for e in r["evidence"].values()) for r in rows.values()),
               "player_dan_credit": None}
    with output.open("x", encoding="utf-8") as f:
        json.dump({"schema": "replay-audit-v1", "etterna_format_revision": FORMAT_REV,
                   "summary": summary, "issues": issues, "scores": rows},
                  f, indent=2, ensure_ascii=False, allow_nan=False)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
