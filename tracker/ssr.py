"""Local native-skillset SSR and provisional Mania Hub-style aggregation."""
import math
import json
import os
from collections import defaultdict
from pathlib import Path
import subprocess
from .bundled_runtime import child_flags

SKILLSETS = ("Overall", "Stream", "Jumpstream", "Handstream",
             "Stamina", "JackSpeed", "Chordjack", "Technical")
VERSION = "0.72.3"
UPSTREAM_REV = "ed96e5341fa5d73d13dbccbb2556c1aedee14a68"
MATCHED = {"matched_cache", "matched_offset", "matched_geometry"}


def default_engine():
    name = "etterna-ssr-engine" + (".exe" if os.name == "nt" else "")
    from .bundled_runtime import engine_binary
    return engine_binary("etterna-ssr-engine",Path(__file__).resolve().parent.parent / "engine" / "target" / "release" / name)


class Engine:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.process = None

    def __enter__(self):
        if not self.path.is_file():
            raise FileNotFoundError(f"{self.path}: build the SSR engine with "
                                    "cargo build --release --manifest-path engine/Cargo.toml "
                                    "or specify --engine")
        self.process = subprocess.Popen([str(self.path)], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, encoding="utf-8",
                                        errors="strict", bufsize=1, **child_flags())
        return self

    def __exit__(self, *exc):
        if self.process is not None:
            self.process.stdin.close()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.process.stdout.close()

    def compute(self, notes, rate, goals):
        self.process.stdin.write(json.dumps({"notes": notes, "rate": rate, "goals": goals},
                                            separators=(",", ":"), allow_nan=False) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise ValueError(f"SSR engine terminated (exit={self.process.poll()})")
        response = json.loads(line)
        if "error" in response:
            return response
        if response.get("version") != VERSION or len(response.get("rows", [])) != len(goals):
            raise ValueError("Unexpected engine response/version")
        return response


def erf(x):
    # Same approximation used in Mania Hub's tap-wife-accuracy.ts (MIT).
    ax = abs(x)
    t = 1 / (1 + 0.3275911 * ax)
    poly = ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t
             - 0.284496736) * t + 0.254829592) * t
    return (-1 if x < 0 else 1) * (1 - poly * math.exp(-ax * ax))


def aggregate_ssrs(values):
    ssrs = [v for v in values if math.isfinite(v) and v > 0]
    if not ssrs:
        return 0.0
    rating, resolution = 0.0, 10.24
    for iteration in range(11):
        while True:
            rating += resolution
            total = 0.0
            for value in ssrs:
                denominator = 1 - erf(0.1 * (value - rating))
                total += math.inf if denominator <= 0 else max(0, 2 / denominator - 2)
            if 2 ** (rating * 0.1) >= total:
                break
        if iteration < 10:
            rating -= resolution
            resolution /= 2
    return math.floor(rating * 1.04 * 100 + 0.5) / 100


def select_rating_plays(plays):
    # Upstream ranks Overall first, then goal; cap two plays per family.
    slots = {}
    for play in plays:
        ssr = play.get("ssr")
        if not ssr or ssr.get("rating_excluded") or ssr["values"]["Overall"] <= 0:
            continue
        key = (play["chart_key"], play["rate"])
        quality = (ssr["values"]["Overall"], ssr["goal"])
        old = slots.get(key)
        if old is None or quality > (old["ssr"]["values"]["Overall"], old["ssr"]["goal"]) or (
                quality == (old["ssr"]["values"]["Overall"], old["ssr"]["goal"])
                and play["score_key"] < old["score_key"]):
            slots[key] = play
    ranked = sorted(slots.values(), key=lambda p: (-p["ssr"]["values"]["Overall"],
                    -p["ssr"]["goal"], p["chart_key"], p["rate"], p["score_key"]))
    selected, counts = [], defaultdict(int)
    for play in ranked:
        key = play.get("chart_family") or play["chart_key"]
        if counts[key] < 2:
            selected.append(play)
            counts[key] += 1
    return selected


def exclusion_reasons(play, row):
    reasons = []
    if play.get("valid") is False:
        reasons.append("etterna_invalid")
    if play.get("valid") is None:
        reasons.append("validity_unknown")
    if play.get("wife_version") != 3:
        reasons.append("wife3_unverified")
    if str(play.get("grade") or "").casefold().endswith("failed"):
        reasons.append("failed")
    if row["goal"] <= 0.8:
        reasons.append("goal_at_or_below_0.80")
    if row.get("vibro_status") == "excluded":
        reasons.append("vibro_excluded")
    if row.get("vibro_status") == "adjusted" and not row.get("vibro_adjusted"):
        reasons.append("vibro_goal_unavailable")
    if row.get("extrapolation_fallback"):
        reasons.append("extrapolation_base_failed")
    return reasons


def calculate_profile(report, engine, *, progress=None):
    from .families import assign_families
    families = assign_families(report["charts"])
    for key, chart in report["charts"].items():
        chart["chart_family"] = families[key]
    plays = report["scores"]
    for play in plays:
        play["chart_family"] = families.get(play["chart_key"])
    groups = defaultdict(list)
    for play in plays:
        play["ssr"] = None
        if play["chart_status"] not in MATCHED or play["chart_key"] not in report["charts"]:
            play["ssr_status"] = "chart_unavailable"
            continue
        goal = play.get("ssr_norm_percent")
        if goal is None or not math.isfinite(goal) or not 0 < goal <= 1:
            play["ssr_status"] = "normalized_accuracy_unavailable"
            continue
        groups[(play["chart_key"], play["rate"])].append(play)
    calc_runs = 0
    for i, ((key, rate), group) in enumerate(groups.items(), 1):
        notes = report["charts"][key]["notes"]
        result = engine.compute(notes, rate, [p["ssr_norm_percent"] for p in group])
        calc_runs += result.get("calc_runs", 0)
        rows = result.get("rows", [{"error": result.get("error", "engine error")}] * len(group))
        for play, row in zip(group, rows):
            if "error" in row:
                play["ssr_status"] = "engine_error"
                play["ssr_error"] = row["error"]
                continue
            values = row.get("values", {})
            if set(values) != set(SKILLSETS) or any(not isinstance(v, (int, float))
                    or not math.isfinite(v) or v < 0 for v in values.values()):
                play["ssr_status"] = "invalid_engine_output"
                continue
            reasons = exclusion_reasons(play, row)
            play["ssr"] = {**row, "goal_source": "SSRNormPercent", "version": VERSION,
                           "rating_excluded": bool(reasons), "exclusion_reasons": reasons}
            play["ssr_status"] = "calculated"
        if progress and (i % 50 == 0 or i == len(groups)):
            progress(i, len(groups))
    selected = select_rating_plays(plays)
    ratings = {s: aggregate_ssrs([p["ssr"]["values"][s] for p in selected]) for s in SKILLSETS}
    from collections import Counter
    report["ssr_summary"] = {
        "version": VERSION, "upstream_revision": UPSTREAM_REV,
        "provisional": True, "goal_source": "SSRNormPercent",
        "family_policy": "geometry-v1; maximum two plays per verified family",
        "chart_families": len(set(families.values())),
        "statuses": dict(Counter(p["ssr_status"] for p in plays)),
        "chart_rate_groups": len(groups), "calc_runs": calc_runs,
        "rating_plays": len(selected), "ratings": ratings,
        "rating_score_keys": [p["score_key"] for p in selected],
    }
    return report
