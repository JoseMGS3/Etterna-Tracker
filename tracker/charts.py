"""Cache-backed local ChartKey index and Ethan normalization adapter."""
from contextlib import closing
from dataclasses import dataclass, asdict
from pathlib import Path
import hashlib
import math
import re
import sqlite3
import warnings

from .vendor import chart_loader

DIFFICULTIES = ("beginner", "easy", "medium", "hard", "challenge", "edit")


@dataclass(frozen=True)
class Chart:
    chart_key: str
    path: str
    chart_name: str
    description: str
    difficulty: str
    meter: int
    title: str
    artist: str
    stepstype: str

    def to_dict(self):
        return asdict(self)


def norm(value):
    return str(value or "").strip().casefold()


def resolve_path(root, filename):
    p = Path(str(filename or "").replace("\\", "/"))
    if not filename:
        raise ValueError("Cache row has no step filename")
    if p.is_absolute() and p.is_file():
        return p
    return Path(root) / str(p).lstrip("/")


def build_index(root, cache=None):
    """Read Etterna's real chart keys; keep collisions, never guess by title."""
    root = Path(root).resolve()
    cache = Path(cache or root / "Cache" / "cache.db").resolve()
    if not cache.is_file():
        raise FileNotFoundError(f"{cache}: open Etterna and let it build its song cache")
    sql = """SELECT st.CHARTKEY, st.STEPFILENAME, st.CHARTNAME,
                    st.DESCRIPTION, st.DIFFICULTY, st.METER,
                    s.TITLE, s.ARTIST, st.STEPSTYPE
             FROM steps st JOIN songs s ON s.ID=st.SONGID
             WHERE st.CHARTKEY IS NOT NULL AND st.CHARTKEY != ''"""
    index = {}
    # mode=ro; never write to the game's cache.
    with closing(sqlite3.connect(cache.as_uri() + "?mode=ro", uri=True)) as db:
        for key, path, name, desc, diff, meter, title, artist, mode in db.execute(sql):
            try:
                difficulty = DIFFICULTIES[int(diff)]
            except (TypeError, ValueError, IndexError):
                difficulty = norm(diff)
            entry = Chart(key, str(resolve_path(root, path)), name or "", desc or "",
                          difficulty, meter, title or "", artist or "", mode or "")
            index.setdefault(key, []).append(entry)
    return index


def original_osu_od(path):
    section = None
    fields = {}
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].casefold()
        elif ":" in line and section in ("general", "difficulty"):
            k, v = line.split(":", 1)
            fields[(section, k.strip().casefold())] = v.split("//", 1)[0].strip()
    if fields.get(("general", "mode")) != "3":
        raise ValueError("Not native osu!mania (Mode:3)")
    od = float(fields[("difficulty", "overalldifficulty")])
    if not math.isfinite(od) or not 0 <= od <= 10:
        raise ValueError("Invalid original OD")
    return od


def select_chart(data, entry):
    candidates = [c for c in data["charts"] if norm(c.get("stepstype")) == "dance-single"]
    def matches(c):
        if norm(c.get("difficulty")) != norm(entry.difficulty):
            return False
        try:
            if int(c.get("meter")) != entry.meter:
                return False
        except (ValueError, TypeError):
            return False
        if entry.chart_name and norm(c.get("chartname")) != norm(entry.chart_name):
            return False
        if entry.description and norm(c.get("description")) != norm(entry.description):
            return False
        return True
    candidates = [c for c in candidates if matches(c)]
    if len(candidates) != 1:
        raise ValueError(f"Expected one matching 4K difficulty; got {len(candidates)}")
    return candidates[0]


def normalize(entry):
    """Use Ethan 2.0; timestamps at 1x; null tails denote taps."""
    if norm(entry.stepstype) != "dance-single":
        raise ValueError("Not a 4K cache entry")
    path = Path(entry.path)
    raw = path.read_bytes()
    data = chart_loader.load_chart_file(path)
    fmt = data["format"]
    if fmt == "osu":
        od = original_osu_od(path)
        if data["keycount"] != 4:
            raise ValueError("Not 4K")
        selected = None
    else:
        od = None  # assigned by phase 3, not inferred here
        selected = select_chart(data, entry)
    with warnings.catch_warnings(record=True) as captured:
        warnings.simplefilter("always")
        notes = chart_loader.normalize_chart_notes(data, selected, tap_marker=None)
    if not notes:
        raise ValueError("Empty chart")
    if raw != path.read_bytes():
        raise ValueError("Chart changed while reading")
    return {**entry.to_dict(), "format": fmt,
            "chart_index": None if selected is None else selected["index"],
            "original_od": od, "reference_od": od,
            "file_sha256": hashlib.sha256(raw).hexdigest(),
            "notes": notes, "warnings": [str(w.message) for w in captured],
            "key_source": "etterna_cache", "key_independently_verified": False}


def resolve_chart(index, key):
    entries = index.get(key, [])
    if not entries:
        return "missing_chart", None, []
    four = [c for c in entries if norm(c.stepstype) == "dance-single"]
    if not four:
        return "non_4k", None, []
    successes, errors = [], []
    for entry in four:
        try:
            successes.append(normalize(entry))
        except (OSError, ValueError, KeyError, TypeError, IndexError, NotImplementedError) as exc:
            errors.append(f"{entry.path}: {exc}")
    if not successes:
        return "unresolved", None, errors
    # ChartKey does not fully encode hold duration or timing; keep ambiguity.
    identities = {(tuple(tuple(n) for n in c["notes"]), c["original_od"]) for c in successes}
    if len(identities) > 1:
        return "ambiguous", None, errors + ["Same ChartKey resolves to differing charts"]
    if errors:
        return "unresolved", None, errors + ["Not all 4K candidates could be checked"]
    chosen = sorted(successes, key=lambda c: (c["path"], c["chart_index"] or 0))[0]
    return "matched_cache", chosen, errors
