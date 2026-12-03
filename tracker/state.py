"""Optional local SQLite cache; never writes Etterna data."""
import hashlib
import json
import math
from pathlib import Path
import sqlite3


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def file_digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


class StateCache:
    def __init__(self, path):
        self.path = Path(path)
        self.db = None
        self.hits = {"chart": 0, "ssr": 0}
        self.misses = {"chart": 0, "ssr": 0}

    def __enter__(self):
        self.db = sqlite3.connect(self.path, timeout=60)
        try:
            # Reject unrelated SQLite databases instead of modifying them.
            tables = {r[0] for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if tables and tables != {"tracker_state_v1"}:
                raise ValueError("Not an Etterna-Tracker state cache")
            self.db.execute("CREATE TABLE IF NOT EXISTS tracker_state_v1 "
                            "(kind TEXT NOT NULL, key TEXT NOT NULL, payload TEXT NOT NULL, "
                            "PRIMARY KEY(kind,key))")
            self.db.commit()
            return self
        except BaseException:
            self.db.close()
            raise

    def __exit__(self, *exc):
        self.db.close()

    def get(self, kind, key):
        row = self.db.execute("SELECT payload FROM tracker_state_v1 WHERE kind=? AND key=?",
                              (kind, key)).fetchone()
        if row:
            try:
                value = json.loads(row[0])
                self.hits[kind] += 1
                return value
            except (ValueError, TypeError):
                pass
        self.misses[kind] += 1
        return None

    def put(self, kind, key, value):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO tracker_state_v1 VALUES (?,?,?)",
                            (kind, key, json.dumps(value, allow_nan=False, separators=(",", ":"))))

    def summary(self):
        return {"hits": dict(self.hits), "misses": dict(self.misses)}


def chart_namespace():
    root = Path(__file__).resolve().parent
    files = [root / "charts.py", root / "state.py"]
    files.extend(sorted((root / "vendor").rglob("*.py")))
    return digest([(str(p.relative_to(root)), file_digest(p)) for p in files])

    
def cached_normalizer(state):
    from .charts import normalize
    namespace = chart_namespace()

    def read(entry):
        before = file_digest(entry.path)
        key = digest([namespace, entry.to_dict(), before])
        chart = state.get("chart", key)
        if chart is not None:
            if file_digest(entry.path) != before:
                raise ValueError("Chart changed while reading cache")
            chart["notes"] = [tuple(n) for n in chart["notes"]]
            return chart
        chart = normalize(entry)
        if chart["file_sha256"] != before or file_digest(entry.path) != before:
            raise ValueError("Chart changed while normalizing")
        state.put("chart", key, chart)
        return chart

    return read


class CachedEngine:
    """Cache only successful raw rows, not eligibility or profile aggregates."""
    def __init__(self, engine, state):
        self.engine = engine
        self.state = state
        self.namespace = file_digest(engine.path)

    def compute(self, notes, rate, goals):
        from .ssr import VERSION, UPSTREAM_REV, SKILLSETS
        chart = digest(notes)
        keys = [digest([self.namespace, VERSION, UPSTREAM_REV, chart, rate, g]) for g in goals]
        rows = [self.state.get("ssr", key) for key in keys]
        missing = [i for i, row in enumerate(rows) if row is None]
        runs = 0
        if missing:
            response = self.engine.compute(notes, rate, [goals[i] for i in missing])
            runs = response.get("calc_runs", 0)
            fresh = response.get("rows", [{"error": response.get("error", "engine error")}] * len(missing))
            if len(fresh) != len(missing):
                raise ValueError("Unexpected cached engine response length")
            for i, row in zip(missing, fresh):
                rows[i] = row
                values = row.get("values", {})
                if ("error" not in row and not row.get("extrapolation_fallback")
                        and set(values) == set(SKILLSETS)
                        and all(isinstance(v, (int, float)) and math.isfinite(v) and v >= 0
                                for v in values.values())):
                    self.state.put("ssr", keys[i], row)
        return {"version": VERSION, "rows": rows, "calc_runs": runs}
