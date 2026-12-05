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
    # Etterna's osu loader treats zero-length holds as taps. Integer-ms
    # normalization can also collapse a short SM/SSC hold to zero duration.
    # Preserve its head; do not invent a release time or delete the note.
    zero_holds = sum(tail is not None and tail == head for _, head, tail in notes)
    if zero_holds:
        notes = [(col, head, None if tail == head else tail)
                 for col, head, tail in notes]
    if raw != path.read_bytes():
        raise ValueError("Chart changed while reading")
    return {**entry.to_dict(), "format": fmt,
            "chart_index": None if selected is None else selected["index"],
            "original_od": od, "reference_od": od,
            "file_sha256": hashlib.sha256(raw).hexdigest(),
            "notes": notes, "zero_duration_holds": zero_holds,
            "warnings": [str(w.message) for w in captured] + (
                [f"Normalized {zero_holds} zero-duration hold(s) as taps"] if zero_holds else []),
            "key_source": "etterna_cache", "key_independently_verified": False}


# Integer-ms conversion can round an otherwise constant shift differently.
# Require every head and tail to fit one shift. OD can be checked separately
# when matching geometry for the native MinaCalc SSR.
MAX_OFFSET_SPREAD_MS = 2


def offset_equivalence(a, b, *, compare_od=True):
    """Return (min_shift, max_shift) for equivalent geometry, else None."""
    if compare_od and a["original_od"] != b["original_od"]:
        return None
    if len(a["notes"]) != len(b["notes"]) or not a["notes"]:
        return None
    # Per-lane order avoids mismatching chord heads after integer rounding.
    def order(notes):
        return sorted(notes, key=lambda n: (n[0], n[1], n[2] is not None,
                                            n[2] if n[2] is not None else 0))
    lo, hi = None, None
    for (ca, ha, ta), (cb, hb, tb) in zip(order(a["notes"]), order(b["notes"])):
        if ca != cb or (ta is None) != (tb is None):
            return None
        shifts = (hb - ha,) if ta is None else (hb - ha, tb - ta)
        for shift in shifts:
            lo = shift if lo is None else min(lo, shift)
            hi = shift if hi is None else max(hi, shift)
        if hi - lo > MAX_OFFSET_SPREAD_MS:
            return None
    return lo, hi


def variant_metadata(chart):
    return {k: chart[k] for k in ("path", "chart_index", "format",
                                  "original_od", "file_sha256")}


def resolve_chart(index, key, *, normalizer=normalize, candidate_sink=None):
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
    checked, missing = [], []
    for entry in four:
        try:
            item=normalizer(entry)
            successes.append(item)
            checked.append(entry)
        except (OSError, ValueError, KeyError, TypeError, IndexError, NotImplementedError) as exc:
            errors.append(f"{entry.path}: {exc}")
            if isinstance(exc,FileNotFoundError) and not Path(entry.path).exists():
                missing.append(entry)
    # Do not turn incomplete normal resolution into an exhaustive source
    # set. Permit a separate non-accrediting replay trial only if every
    # missing path has an exact metadata twin with the same song-directory
    # and filename at another cached location. No disk walk or title search.
    if candidate_sink is not None and successes and errors and len(missing)==len(errors):
        def alias_of(a,b):
            return (Path(a.path).parts[-2:]==Path(b.path).parts[-2:]
                    and all(getattr(a,f)==getattr(b,f) for f in (
                        "chart_key","chart_name","description","difficulty","meter",
                        "title","artist","stepstype","index_error")))
        if all(any(alias_of(a,b) for b in checked) for a in missing):
            candidate_sink[key]=[dict(c,stale_cache_alias_paths=sorted(a.path for a in missing))
                                 for c in successes]
    if not successes:
        return "unresolved", None, errors
    # Preserve all independently normalized candidates for replay-only
    # selection. Never expose a partial candidate set as exhaustive.
    if candidate_sink is not None and len(successes) > 1 and not errors:
        candidate_sink[key] = successes
    # Require pairwise agreement; a chain of near-matches is not enough.
    same_geometry = all(offset_equivalence(a, b, compare_od=False) is not None
                        for i, a in enumerate(successes) for b in successes[i + 1:])
    od_ambiguous = len({c["original_od"] for c in successes}) > 1
    if not same_geometry:
        details = [f"{c['path']} (index={c['chart_index']}, OD={c['original_od']}, "
                   f"notes={len(c['notes'])}, first={c['notes'][0]}, last={c['notes'][-1]})"
                   for c in successes]
        reasons = ["relative note timing or hold structure differs"]
        if od_ambiguous:
            reasons.append("different OD policies or original OD values")
        return "ambiguous", None, errors + [
            "Same ChartKey resolves to differing charts", *reasons] + details
    if errors:
        return "unresolved", None, errors + ["Not all 4K candidates could be checked"]
    # Retain all source paths and timing shifts; canonical geometry is not
    # proof of the original played copy and must not be used blindly for replays.
    ordered = sorted(successes, key=lambda c: (c["path"], c["chart_index"] or 0))
    chosen = dict(ordered[0])
    chosen["variants"] = [
        {**variant_metadata(c), "offset_range_ms": list(
            offset_equivalence(chosen, c, compare_od=False))}
        for c in ordered
    ]
    chosen["source_ambiguous"] = len(ordered) > 1
    chosen["od_ambiguous"] = od_ambiguous
    if od_ambiguous:
        # Canonical notes can feed native SSR, not establish the played OD.
        # Keep the original OD of each source in its variant metadata.
        chosen["reference_od"] = None
        chosen["original_od"] = None
        return "matched_geometry", chosen, [
            "Equivalent geometry; played OD unresolved (native SSR only)",
            *[f"{v['path']} (OD={v['original_od']}, shift={v['offset_range_ms']})"
              for v in chosen["variants"]]
        ]
    if len(ordered) > 1 and any(c["notes"] != chosen["notes"] for c in ordered[1:]):
        return "matched_offset", chosen, []
    return "matched_cache", chosen, errors
