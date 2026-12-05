"""Read native Etterna profiles without modifying or filtering scores."""
from dataclasses import dataclass, asdict
from pathlib import Path
import gzip
import math
import re
import xml.etree.ElementTree as ET


@dataclass
class Score:
    score_key: str
    chart_key: str
    rate: float
    song: str | None
    pack: str | None
    wife_score: float | None
    ssr_norm_percent: float | None
    wife_version: int | None
    calc_version: int | None
    judge_scale: float | None
    valid: bool | None
    no_chord_cohesion: bool | None
    grade: str | None
    date_time: str | None
    modifiers: str | None
    tap_scores: dict
    normalized_tap_scores: dict
    hold_scores: dict
    stored_ssrs: dict
    played_seconds: float | None
    max_combo: int | None
    stage_seed: int | None
    ds_flag: bool | None
    valid_field_present: bool | None = None

    def to_dict(self):
        return asdict(self)


def number(value, cast=float):
    try:
        n = cast(value)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError, OverflowError):
        return None


def flag(value):
    if value is None:
        return None
    value = value.strip().lower()
    return True if value in ("1", "true") else False if value in ("0", "false") else None


def values(node, name, cast):
    child = node.find(name)
    return {} if child is None else {v.tag: number(v.text, cast) for v in child}


# XML 1.0 disallows these control characters and noncharacters.
# Surrogateescape also exposes malformed UTF-8 bytes without losing their count.
_INVALID_XML_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_XML_ENCODING = re.compile(br"""<\?xml\b[^?]*\bencoding\s*=\s*(['"])([^'"]+)\1""", re.I)


def _load_xml(path, issues):
    with path.open("rb") as probe:
        compressed = probe.read(2) == b"\x1f\x8b"
    opener = gzip.open if compressed else open
    with opener(path, "rb") as stream:
        raw = stream.read()
    try:
        return ET.fromstring(raw)
    except ET.ParseError as original:
        # Only retry UTF-8 profiles with illegal literal characters/bytes.
        # Never guess a different encoding or repair XML structure.
        declaration = _XML_ENCODING.search(raw[:512])
        if declaration and declaration.group(2).lower() not in (b"utf-8", b"utf8"):
            raise ValueError(f"Invalid profile XML ({original}); unsupported recovery encoding") from original
        if raw.startswith((b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff")):
            raise ValueError(f"Invalid profile XML ({original}); non-UTF-8 recovery not supported") from original
        decoded = raw.decode("utf-8-sig", errors="surrogateescape")
        invalid_bytes = sum(0xdc80 <= ord(c) <= 0xdcff for c in decoded)
        sanitized, count = _INVALID_XML_CHARS.subn("\ufffd", decoded)
        if not count:
            raise ValueError(f"Invalid profile XML ({original}); no illegal UTF-8/XML characters found; structural recovery not attempted") from original
        try:
            root = ET.fromstring(sanitized.encode("utf-8"))
        except ET.ParseError as remaining:
            raise ValueError(f"Invalid profile XML ({original}); character recovery still failed ({remaining})") from remaining
        issues.append(
            f"XML character recovery: replaced {count} illegal character(s) in memory "
            f"({invalid_bytes} invalid UTF-8 byte(s)); original parse error: {original}. "
            "Original profile unchanged; affected text may contain U+FFFD."
        )
        return root


def read_profile(path):
    """Return (scores, diagnostics). Missing fields stay null, not fabricated."""
    path = Path(path)
    scores, issues, seen = [], [], set()
    root = _load_xml(path, issues)
    if root.tag != "Stats":
        raise ValueError("Expected an Etterna Stats XML document")
    player = root.find("PlayerScores")
    if player is None:
        issues.append("No PlayerScores section")
        return scores, issues
    for chart in player:
        ck = chart.get("Key")
        if chart.tag not in ("Chart", "ChartScores") or not ck or "\ufffd" in ck:
            issues.append("Unrecognized chart record or missing ChartKey")
            continue
        for at in chart.findall("ScoresAt"):
            rate = number(at.get("Rate"))
            if rate is None or rate <= 0:
                issues.append(f"{ck}: invalid rate {at.get('Rate')!r}")
                continue
            for node in at.findall("Score"):
                key = node.get("Key")
                if not key or "\ufffd" in key or key in seen:
                    issues.append(f"{ck}: missing, damaged or duplicate ScoreKey {key!r}")
                    continue
                seen.add(key)
                get = node.findtext
                scores.append(Score(
                    key, ck, rate, chart.get("Song"), chart.get("Pack"),
                    number(get("WifeScore")), number(get("SSRNormPercent")),
                    number(get("wv"), int), number(get("SSRCalcVersion"), int),
                    number(get("JudgeScale")), flag(get("EtternaValid")),
                    flag(get("NoChordCohesion")), get("Grade"), get("DateTime"),
                    get("Modifiers"), values(node, "TapNoteScores", int),
                    values(node, "TNSNormalized", int), values(node, "HoldNoteScores", int),
                    values(node, "SkillsetSSRs", float), number(get("PlayedSeconds")),
                    number(get("MaxCombo"), int), number(get("StageSeed"), int),
                    flag(get("DSFlag")), node.find("EtternaValid") is not None))
    return scores, issues


def discover_profiles(root):
    base = Path(root) / "Save" / "LocalProfiles"
    return sorted(p for p in base.rglob("*") if p.is_file()
                  and p.name in ("Etterna.xml", "Etterna.xml.gz"))
