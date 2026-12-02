import tempfile
import unittest
from pathlib import Path
from tracker.families import assign_families, geometry, equivalent
from tracker.state import StateCache, CachedEngine, cached_normalizer
from tracker.ssr import SKILLSETS, select_rating_plays
from tracker.charts import Chart
from tracker.validate_profile import stable_report, family_review


def notes():
    return [(i % 4, i * 200, i * 200 + 90 if i % 3 == 0 else None)
            for i in range(100)]


class FamilyTests(unittest.TestCase):
    def test_offset_and_rate_edit(self):
        a = notes()
        b = [(c, round(h / 1.2) + 300, None if t is None else round(t / 1.2) + 300)
             for c, h, t in a]
        self.assertTrue(equivalent(geometry(a), geometry(b)))
        modified = b.copy()
        c, h, t = modified[30]
        modified[30] = (c, h + 20, None if t is None else t + 20)
        self.assertFalse(equivalent(geometry(a), geometry(modified)))
        f = assign_families({k: {"notes": v} for k, v in
                             [("A", a), ("B", b), ("C", modified)]})
        self.assertEqual(f["A"], f["B"])
        self.assertNotEqual(f["A"], f["C"])

    def test_changed_hold_and_lane_do_not_merge(self):
        a = notes()
        b = a.copy()
        b[0] = (0, 0, None)
        c = a.copy()
        c[0] = (1, 0, 90)
        self.assertFalse(equivalent(geometry(a), geometry(b)))
        self.assertFalse(equivalent(geometry(a), geometry(c)))

    def test_overall_first_and_two_per_family(self):
        def p(key, rate, identity, overall, goal):
            return {"chart_key": key, "chart_family": "family", "rate": rate,
                    "score_key": identity, "ssr": {"goal": goal, "values": {"Overall": overall}}}
        rows = [p("A", 1, "A-high-goal", 20, .99), p("A", 1, "A-high-ssr", 21, .97),
                p("B", 1, "B", 24, .97), p("C", 1, "C", 19, .99)]
        self.assertEqual([p["score_key"] for p in select_rating_plays(rows)], ["B", "A-high-ssr"])


class FakeEngine:
    def __init__(self, path):
        self.path = path
        self.calls = []

    def compute(self, notes, rate, goals):
        self.calls.append(goals)
        return {"calc_runs": len(goals), "rows": [
            {"goal": g, "values": dict.fromkeys(SKILLSETS, g * rate * 30)} for g in goals]}


class CacheTests(unittest.TestCase):
    def test_persistence_invalidation_and_new_goal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / "worker"
            binary.write_bytes(b"v1")
            engine = FakeEngine(binary)
            with StateCache(root / "state.db") as db:
                first = CachedEngine(engine, db).compute(notes(), 1, [.95, .98])
                self.assertEqual(first["calc_runs"], 2)
            with StateCache(root / "state.db") as db:
                second = CachedEngine(engine, db).compute(notes(), 1, [.95, .98, .99])
                self.assertEqual(second["calc_runs"], 1)
                self.assertEqual(first["rows"], second["rows"][:2])
                self.assertEqual(db.hits["ssr"], 2)
                self.assertEqual(engine.calls[-1], [.99])
                binary.write_bytes(b"v2")
                third = CachedEngine(engine, db).compute(notes(), 1, [.95])
                self.assertEqual(third["calc_runs"], 1)
                changed = notes() + [(0, 22000, None)]
                self.assertEqual(CachedEngine(engine, db).compute(changed, 1, [.95])["calc_runs"], 1)

    def test_chart_cache_invalidates_on_file_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            chart = root / "chart.osu"
            header = ("osu file format v14\n[General]\nMode:3\n[Difficulty]\n"
                      "CircleSize:4\nOverallDifficulty:8\n[HitObjects]\n")
            chart.write_text(header + "64,192,1000,1,0,0:0:0:0:\n")
            entry = Chart("X", str(chart), "", "", "hard", 10, "", "", "dance-single")
            with StateCache(root / "state.db") as db:
                normalizer = cached_normalizer(db)
                a = normalizer(entry)
                b = normalizer(entry)
                self.assertEqual(a, b)
                self.assertEqual(db.hits["chart"], 1)
                chart.write_text(header + "64,192,1100,1,0,0:0:0:0:\n")
                c = normalizer(entry)
                self.assertNotEqual(a["notes"], c["notes"])
                self.assertEqual(db.misses["chart"], 2)

    
class AcceptanceTests(unittest.TestCase):
    def test_only_instrumentation_is_ignored(self):
        a = {"summary": {"state_cache": {"hits": 0}}, "ssr_summary": {"calc_runs": 5},
             "scores": [{"score_key": "S", "ssr": {"goal": .98}}]}
        b = {"summary": {"state_cache": {"hits": 1}}, "ssr_summary": {"calc_runs": 0},
             "scores": [{"score_key": "S", "ssr": {"goal": .98}}]}
        self.assertEqual(stable_report(a), stable_report(b))
        b["scores"][0]["ssr"]["goal"] = .99
        self.assertNotEqual(stable_report(a), stable_report(b))
        self.assertIn("state_cache", a["summary"])

    def test_family_audit_checks_pairs_and_pool(self):
        a = notes()
        b = [(c, h + 100, None if t is None else t + 100) for c, h, t in a]
        report = {"charts": {"A": {"notes": a, "chart_family": "F"},
                             "B": {"notes": b, "chart_family": "F"}},
                  "scores": []}
        for key, rate, score, overall in [("A", 1, "S1", 20), ("A", 1.1, "S2", 21),
                                           ("B", 1, "S3", 22)]:
            report["scores"].append({"chart_key": key, "chart_family": "F",
                "score_key": score, "rate": rate,
                "ssr": {"goal": .98, "values": {"Overall": overall}}})
        rows, stats = family_review(report)
        self.assertEqual(len(rows), 1)
        self.assertEqual(stats["non_equivalent_pairs"], 0)
        self.assertEqual(stats["selected_with_family_cap"], 2)
        self.assertEqual(stats["selected_with_chartkey_cap_only"], 3)
        report["charts"]["B"]["notes"] = [(3, 0, None)]
        self.assertEqual(family_review(report)[1]["non_equivalent_pairs"], 1)


if __name__ == "__main__":
    unittest.main()
