"""Read native Etterna profiles without modifying or filtering scores."""
from dataclasses import dataclass, asdict
from pathlib import Path
import gzip
import math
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


def read_profile(path):
    """Return (scores, diagnostics). Missing fields stay null, not fabricated."""
    path = Path(path)
    with path.open("rb") as probe:
        compressed = probe.read(2) == b"\x1f\x8b"
    opener = gzip.open if compressed else open
    scores, issues, seen = [], [], set()
    with opener(path, "rb") as stream:
        root = ET.parse(stream).getroot()
    if root.tag != "Stats":
        raise ValueError("Expected an Etterna Stats XML document")
    player = root.find("PlayerScores")
    if player is None:
        issues.append("No PlayerScores section")
        return scores, issues
    for chart in player:
        ck = chart.get("Key")
        if chart.tag not in ("Chart", "ChartScores") or not ck:
            issues.append("Unrecognized chart record or missing ChartKey")
            continue
        for at in chart.findall("ScoresAt"):
            rate = number(at.get("Rate"))
            if rate is None or rate <= 0:
                issues.append(f"{ck}: invalid rate {at.get('Rate')!r}")
                continue
            for node in at.findall("Score"):
                key = node.get("Key")
                if not key or key in seen:
                    issues.append(f"{ck}: missing or duplicate ScoreKey {key!r}")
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
                    flag(get("DSFlag"))))
    return scores, issues


def discover_profiles(root):
    base = Path(root) / "Save" / "LocalProfiles"
    return sorted(p for p in base.rglob("*") if p.is_file()
                  and p.name in ("Etterna.xml", "Etterna.xml.gz"))
