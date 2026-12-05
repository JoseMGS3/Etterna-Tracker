"""Compact, publication-time statistics from native and validated replay evidence."""
from collections import Counter
from datetime import datetime, timedelta
import math
import re

# Explicit gameplay allowlist; unknown and cosmetic tokens are never guessed.
GAMEPLAY_MODS = (
    "Mirror", "Left", "Right", "Shuffle", "SoftShuffle", "SuperShuffle",
    "NoMines", "NoHolds", "NoRolls", "NoJumps", "NoHands", "NoQuads",
    "NoStretch", "Little", "Wide", "Big", "Quick", "BMRize", "Skippy",
    "Mines", "AttackMines", "Echo", "Stomp", "Planted", "Floored", "Twister",
    "HoldsToRolls", "NoLifts", "NoFakes", "Autoplay", "FailOff",
    "FailImmediateContinue", "FailAtEnd",
)
MOD_NAMES = {m.casefold(): m for m in GAMEPLAY_MODS}
SKILLS = ("Stream", "Jumpstream", "Handstream", "Stamina", "JackSpeed", "Chordjack", "Technical")
SESSION_GAP_SECONDS = 30 * 60
W1 = (0, 300, 300, 200, 100, 50, 0)
W2 = (0, 305, 300, 200, 100, 50, 0)


def modifier_set(value):
    if not isinstance(value, str):
        return None
    # Native modifier strings are comma-separated; only exact enabled tokens.
    result = set()
    for token in value.split(","):
        token = token.strip().casefold()
        token = re.sub(r"^100%\s+", "", token)
        if token in MOD_NAMES:
            result.add(MOD_NAMES[token])
    return result


def timestamp(value):
    if not isinstance(value, str) or not re.match(r"^\d{4}-\d\d-\d\d[ T]\d\d:\d\d", value):
        return None
    try:
        # Preserve the wall-clock time recorded in the local profile.
        return datetime.fromisoformat(value).replace(tzinfo=None)
    except ValueError:
        return None


def duration(value):
    return float(value) if type(value) in (int, float) and math.isfinite(value) and 0 < value <= 86400 else None


def judgment_counts(sim):
    """Accept counts only after caller validates the primary side with accuracy_for."""
    if not isinstance(sim, dict):
        return None
    c = sim.get("counts")
    if not isinstance(c, list) or len(c) != 7 or any(type(n) is not int or n < 0 for n in c) or c[0] or not sum(c):
        return None
    if sim.get("total_judgments") != sum(c):
        return None
    # Both worker fields are the respective weights on this same judgment vector.
    for weights, field in ((W1, "accuracy_v1_percent"), (W2, "accuracy_v2_percent")):
        expected = 100 * sum(n*w for n,w in zip(c,weights)) / (max(weights)*sum(c))
        actual = sim.get(field)
        if type(actual) not in (int,float) or not math.isfinite(actual) or abs(actual-expected) > 1e-8:
            return None
    return c


def session_summary(dated):
    # Approximate native DateTime as score completion. Where the duration is
    # unavailable use the observed timestamp for grouping, not a fabricated
    # duration. Duration statistics require a duration for the first score.
    groups = []
    for end, seconds in sorted(dated, key=lambda x: x[0]):
        start = end - timedelta(seconds=seconds) if seconds is not None else end
        if not groups or (start-groups[-1]["end"]).total_seconds() > SESSION_GAP_SECONDS:
            groups.append({"start":start,"end":end,"plays":1,"known_start":seconds is not None})
        else:
            g = groups[-1]
            g["plays"] += 1
            if start < g["start"]:
                g["start"] = start
                g["known_start"] = seconds is not None
            g["end"] = max(g["end"],end)
    spans = [(max(0,(g["end"]-g["start"]).total_seconds()),g) for g in groups if g["known_start"]]
    longest = max(spans,key=lambda x:x[0],default=None)
    return {"total":len(groups),"dated_plays":len(dated),"duration_sessions":len(spans),
            "avg_seconds":sum(s for s,_ in spans)/len(spans) if spans else None,
            "avg_plays":len(dated)/len(groups) if groups else None,
            "longest": {"seconds":longest[0],"plays":longest[1]["plays"],
                        "day":longest[1]["start"].date().isoformat()} if longest else None,
            "gap_minutes":SESSION_GAP_SECONDS//60}


def insights(rows):
    skill_counts, mods, weekdays = Counter(), Counter(), Counter()
    hours = [0]*24
    dated = []
    mod_sample = 0
    judged = 0
    counts = [0]*7
    for row in rows:
        skill = row.get("dominant")
        if skill in SKILLS:
            skill_counts[skill] += 1
        ts = timestamp(row.get("date_time"))
        if ts is not None:
            hours[ts.hour] += 1
            weekdays[ts.weekday()] += 1
            dated.append((ts,duration(row.get("played_seconds"))))
        used = modifier_set(row.get("modifiers"))
        if used is not None:
            mod_sample += 1
            mods.update(used)
        c = row.get("insight_judgments")
        if c is not None:
            judged += 1
            counts = [a+b for a,b in zip(counts,c)]
    analyzed = sum(skill_counts.values())
    top = sorted(skill_counts.items(),key=lambda x:(-x[1],SKILLS.index(x[0])))[:5]
    topmods = sorted(mods.items(),key=lambda x:(-x[1],x[0].casefold()))[:4]
    total = sum(counts)
    return {
        "diet":{"analyzed":analyzed,"rows":[{"skill":s,"plays":n,"pct":100*n/analyzed} for s,n in top]},
        "rhythm":{"sample":len(dated),"hours":hours,
                  "peak_hour":max(range(24),key=lambda h:hours[h]) if dated else None,
                  "peak_weekday":min(weekdays,key=lambda d:(-weekdays[d],d)) if weekdays else None},
        "mods":{"sample":mod_sample,"rows":[{"mod":m,"plays":n,"pct":100*n/mod_sample} for m,n in topmods]},
        "sessions":session_summary(dated),
        "judgements":{"plays":judged,"events":total,
                      "max_ratio":counts[1]/counts[2] if counts[2] else None,
                      "miss_per_1k":1000*counts[6]/total if total else None,
                      "accuracy_v1":100*sum(n*w for n,w in zip(counts,W1))/(300*total) if total else None,
                      "accuracy_v2":100*sum(n*w for n,w in zip(counts,W2))/(305*total) if total else None},
    }
