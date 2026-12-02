"""Cache-backed local ChartKey index and Ethan normalization adapter."""
from collections import Counter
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
    index_error: str | None = None

    def to_dict(self):
        return asdict(self)


def norm(value):
    return str(value or "").strip().casefold()


def resolve_path(root, filename):
    if not filename:
        raise ValueError("Cache row has no step filename")
    raw = str(filename).replace("\\", "/")
    p = Path(raw)
    # Etterna's virtual paths start at the installation root, not the drive.
    # Strip the virtual root before constructing a platform-specific Path.
    if raw.startswith("/") and not raw.startswith("//"):
        if p.is_absolute() and p.is_relative_to(Path(root)):
            return p
        return Path(root) / raw.lstrip("/")
    if p.is_absolute():
        return p
    if p.drive:
        raise ValueError("Drive-relative step filename is ambiguous")
    return Path(root) / p


def damaged_text(value):
    return isinstance(value, str) and any(0xdc80 <= ord(c) <= 0xdcff for c in value)


def display_text(value):
    if not damaged_text(value):
        return value
    return value.encode("utf-8", errors="surrogateescape").decode("utf-8", errors="replace")


def build_index(root, cache=None, *, issues=None):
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
    damaged = Counter()
    # Read non-UTF-8 TEXT without aborting the entire cache scan.
    with closing(sqlite3.connect(cache.as_uri() + "?mode=ro", uri=True)) as db:
        db.text_factory = lambda raw: raw.decode("utf-8", errors="surrogateescape")
        for key, path, name, desc, diff, meter, title, artist, mode in db.execute(sql):
            fields = dict(CHARTKEY=key, STEPFILENAME=path, CHARTNAME=name,
                          DESCRIPTION=desc, DIFFICULTY=diff, METER=meter,
                          TITLE=title, ARTIST=artist, STEPSTYPE=mode)
            bad = {column for column, value in fields.items()
                   if damaged_text(value)}
            damaged.update(bad)
            if "CHARTKEY" in bad or not isinstance(key, str) or not key:
                continue
            critical = bad - {"TITLE", "ARTIST", "CHARTKEY"}
            problem = None
            if critical:
                problem = "Invalid UTF-8 in chart identification fields: " + ", ".join(sorted(critical))
                filename = display_text(path) or ""
            else:
                try:
                    filename = str(resolve_path(root, path))
                except (OSError, ValueError) as exc:
                    filename = display_text(path) or ""
                    problem = f"Invalid cached step filename: {exc}"
            try:
                difficulty = DIFFICULTIES[int(diff)]
            except (TypeError, ValueError, IndexError):
                difficulty = norm(display_text(diff))
            entry = Chart(key, filename, display_text(name) or "", display_text(desc) or "",
                          difficulty, display_text(meter), display_text(title) or "",
                          display_text(artist) or "", display_text(mode) or "", problem)
            index.setdefault(key, []).append(entry)
    if issues is not None and damaged:
        details = ", ".join(f"{column}={count}" for column, count in sorted(damaged.items()))
        issues.append(f"Cache UTF-8 recovery: {details} affected row(s) per column. "
                      "Invalid title/artist bytes replaced for display; damaged identification fields "
                      "remain unresolved and damaged ChartKeys are skipped. Original cache unchanged.")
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


# Native Etterna SMLoader::LoadFromTokens and Steps::TidyUpData.
_SM_DIFFICULTY_ALIASES = {
    "basic": "easy", "light": "easy",
    "another": "medium", "trick": "medium", "standard": "medium",
    "difficult": "medium", "ssr": "hard", "maniac": "hard", "heavy": "hard",
    "smaniac": "challenge", "expert": "challenge", "oni": "challenge",
}


def sm_metadata(chart):
    description = norm(chart.get("description"))
    difficulty = norm(chart.get("difficulty"))
    difficulty = _SM_DIFFICULTY_ALIASES.get(difficulty, difficulty)
    if difficulty == "hard" and description in ("smaniac", "challenge"):
        difficulty = "challenge"
    # Etterna's StringToInt reads an integer prefix (0 when absent).
    raw_meter = str(chart.get("meter") or "").strip()
    match = re.match(r"^[+-]?[0-9]+", raw_meter)
    meter = int(match.group()) if match else (0 if raw_meter else 1)
    if difficulty not in DIFFICULTIES:
        difficulty = description if description in DIFFICULTIES else (
            "beginner" if meter == 1 else "easy" if meter <= 3 else
            "medium" if meter <= 6 else "hard")
    return difficulty, max(1, meter), description, description


def chart_metadata(data, chart):
    if data["format"] == "sm":
        return sm_metadata(chart)
    return (norm(chart.get("difficulty")), int(chart.get("meter")),
            norm(chart.get("chartname")), norm(chart.get("description")))


def select_chart(data, entry):
    candidates = [c for c in data["charts"] if norm(c.get("stepstype")) == "dance-single"]
    matching, observed = [], []
    for c in candidates:
        try:
            difficulty, meter, name, desc = chart_metadata(data, c)
        except (ValueError, TypeError):
            observed.append((c.get("index"), "invalid metadata"))
            continue
        observed.append((c.get("index"), difficulty, meter, name, desc))
        if (difficulty == norm(entry.difficulty) and meter == entry.meter
                and (not entry.chart_name or name == norm(entry.chart_name))
                and (not entry.description or desc == norm(entry.description))):
            matching.append(c)
    if len(matching) != 1:
        expected = (entry.difficulty, entry.meter, entry.chart_name, entry.description)
        raise ValueError(f"Expected one matching 4K difficulty; got {len(matching)}; "
                         f"cache={expected!r}; file candidates={observed!r}")
    return matching[0]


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
    damaged_entries = [c for c in entries if c.index_error]
    if damaged_entries:
        return "unresolved", None, [f"{c.path}: {c.index_error}" for c in damaged_entries]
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
        details = [f"{c['path']} (index={c['chart_index']}, OD={c['original_od']}, "
                   f"notes={len(c['notes'])}, first={c['notes'][0]}, last={c['notes'][-1]})"
                   for c in successes]
        return "ambiguous", None, errors + ["Same ChartKey resolves to differing charts"] + details
    if errors:
        return "unresolved", None, errors + ["Not all 4K candidates could be checked"]
    chosen = sorted(successes, key=lambda c: (c["path"], c["chart_index"] or 0))[0]
    return "matched_cache", chosen, errors
