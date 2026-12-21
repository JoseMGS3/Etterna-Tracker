"""Explicit, read-only diagnostics for the public desktop snapshot."""
import json
import math
import platform
import sqlite3
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from .ssr import SKILLSETS
from .profile_view import CATEGORIES
from .player_dan import label


def rating_values(value):
    return isinstance(value, dict) and all(x is None or
        type(x) in (float, int) and math.isfinite(x) for x in value.values())


def check(path):
    from .desktop_api import readonly
    began = time.monotonic()
    result = {"schema": "tracker-health-v1", "checks": [], "counts": {},
              "platform": platform.system(), "python": ".".join(map(str, sys.version_info[:3]))}
    def record(code, ok, warning=False):
        result["checks"].append({"code": code, "status": "ok" if ok else "warning" if warning else "error"})
    try:
        with readonly(path, check=True) as db:
            db.execute("BEGIN")
            record("sqlite_integrity", all(row[0] == "ok" for row in db.execute("PRAGMA quick_check")))
            record("foreign_keys", db.execute("PRAGMA foreign_key_check").fetchone() is None)
            rows = dict(db.execute("SELECT key,value FROM meta WHERE key IN ('profile','progression','clears','contribution_inputs')"))
            record("required_metadata", len(rows) == 4)
            p = json.loads(rows["profile"])
            history = json.loads(rows["progression"])
            for key in ("clears", "contribution_inputs"):
                record(key+"_shape", isinstance(json.loads(rows[key]), dict))
            plays, coverage = db.execute("SELECT count(*),count(msd) FROM plays").fetchone()
            charts = db.execute("SELECT count(*) FROM library").fetchone()[0]
            result["counts"].update(plays=plays, charts=charts, msd_coverage=coverage)
            record("play_count", p.get("plays") == plays)
            record("library_count", p.get("library_count") == charts)
            record("msd_coverage", p.get("metadata_coverage") == coverage)
            record("native_rating_shape", rating_values(p.get("ratings")) and set(SKILLSETS) == set(p["ratings"]))
            for key in ("calculated_ratings", "final_ratings"):
                record(key+"_shape", isinstance(p.get(key), dict))
            calc = p["calculated_ratings"]
            rc = calc.get("rc") or {}
            ordinary = {"rice": rc, "ln": calc.get("ln"), **(rc.get("skillsets") or {})}
            final = p["final_ratings"]
            floor_ok = set(final) == set(CATEGORIES)
            for category in CATEGORIES:
                entry = final.get(category) or {}
                raw = (ordinary.get(category) or {}).get("raw_dan")
                verified = entry.get("verified_clear_raw")
                actual = entry.get("final_raw")
                if not rating_values({"raw": raw, "verified": verified, "actual": actual}):
                    floor_ok = False
                    continue
                expected = max((x for x in (raw, verified) if x is not None), default=None)
                floor_ok &= (entry.get("calculated_raw") == raw and actual == expected and
                    entry.get("final_label") == (label(expected, "ln" if category=="ln" else "rc") if expected is not None else None))
            record("dan_floor", floor_ok)
            invalid = db.execute("""SELECT count(*) FROM plays WHERE rate<=0 OR
                typeof(rate) NOT IN ('real','integer') OR length(score_key)=0 OR
                (msd IS NOT NULL AND (typeof(msd) NOT IN ('real','integer') OR abs(msd)>1e100)) OR
                (ssr IS NOT NULL AND (typeof(ssr) NOT IN ('real','integer') OR ssr<=0 OR ssr>1e100)) OR
                dan IS NOT max(coalesce(rc,ln),coalesce(ln,rc))""").fetchone()[0]
            record("score_metric_consistency", invalid == 0)
            record("skill_references", db.execute("SELECT count(*) FROM skill_scores WHERE ssr<=0 OR ssr>1e100").fetchone()[0] == 0)
            for mode, current in (("dan", "final_ratings"), ("native", "ratings")):
                h = history[mode]
                record(mode+"_current", h.get("current") == p.get(current))
                points = h["points"]
                dates = [date.fromisoformat(x["date"]) for x in points]
                record(mode+"_dates", dates == sorted(set(dates)))
                record(mode+"_history_values", all(rating_values(x.get("ratings")) and type(x.get("selected")) is int and x["selected"]>=0 for x in points))
                # Native retrospective and undated Dan scores can legitimately differ.
                if points:
                    record(mode+"_terminal_matches", h.get("terminal_matches_current") is True, warning=True)
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        # Never expose paths, raw exceptions, names or score identities in diagnostics.
        record("snapshot_unavailable_or_invalid", False)
    result["ok"] = all(x["status"] != "error" for x in result["checks"])
    result["elapsed_ms"] = round((time.monotonic()-began)*1000)
    return result


def export(path):
    from .desktop_runtime import atomic_json
    result = check(path)
    folder = Path(path).parent / "diagnostics"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    target = folder / ("health-"+stamp+".json")
    atomic_json(target, result)
    return {"report": result, "path": str(target)}
