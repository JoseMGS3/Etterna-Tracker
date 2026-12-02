import os
import unittest
from pathlib import Path
from tracker.ssr import Engine, SKILLSETS, aggregate_ssrs, calculate_profile, select_rating_plays


def play(key, rate, score_key, goal=0.98, status="matched_cache"):
    return {"chart_key": key, "rate": rate, "score_key": score_key,
            "ssr_norm_percent": goal, "chart_status": status,
            "valid": True, "wife_version": 3, "grade": "Tier01"}


class FakeEngine:
    def __init__(self):
        self.calls = []

    def compute(self, notes, rate, goals):
        self.calls.append((notes, rate, goals))
        return {"calc_runs": len(set(goals)), "rows": [
            {"goal": g, "values": dict.fromkeys(SKILLSETS, 30 * rate * g),
             "vibro_status": "clean"} for g in goals]}


class SsrTests(unittest.TestCase):
    def test_aggregation(self):
        self.assertEqual(aggregate_ssrs([]), 0)
        self.assertEqual(aggregate_ssrs([0, float("nan")]), 0)
        self.assertGreater(aggregate_ssrs([30] * 20), aggregate_ssrs([30]))
        self.assertGreater(aggregate_ssrs([35] * 20), aggregate_ssrs([30] * 20))

    def test_profile_grouping_and_selection(self):
        p = [play("X", 1, "A", 0.95), play("X", 1, "B"),
             play("X", 1.1, "C", status="matched_geometry"),
             play("X", 1.2, "D", status="matched_offset"),
             play("Y", 1, "E", status="missing_chart"),
             play("X", 1.3, "F", 0.79)]
        engine = FakeEngine()
        report = calculate_profile({"scores": p, "charts": {"X": {"notes": [(0, 0, None)]}}}, engine)
        self.assertEqual(len(engine.calls), 4)
        self.assertEqual(len(engine.calls[0][2]), 2)
        self.assertEqual(report["ssr_summary"]["statuses"], {"calculated": 5, "chart_unavailable": 1})
        self.assertEqual(report["ssr_summary"]["rating_score_keys"], ["D", "C"])
        self.assertIsNotNone(p[-1]["ssr"])
        self.assertTrue(p[-1]["ssr"]["rating_excluded"])

    def test_slot_best_goal_and_invalid(self):
        p = [play("X", 1, "A", 0.96), play("X", 1, "B", 0.98),
             play("X", 1, "C", 0.99)]
        p[2]["valid"] = False
        calculate_profile({"scores": p, "charts": {"X": {"notes": [(0, 0, None)]}}}, FakeEngine())
        self.assertEqual([x["score_key"] for x in select_rating_plays(p)], ["B"])

    @unittest.skipUnless(os.environ.get("TRACKER_SSR_ENGINE"), "requires built WASM worker")
    def test_worker(self):
        with Engine(Path(os.environ["TRACKER_SSR_ENGINE"])) as engine:
            notes = [(i % 4, i * 90, None) for i in range(1200)]
            response = engine.compute(notes, 1.0, [0.93, 0.98, 0.99, 0.93])
            self.assertEqual(response["version"], "0.72.3")
            self.assertEqual(response["calc_runs"], 2)
            self.assertEqual(set(response["rows"][0]["values"]), set(SKILLSETS))
            self.assertGreater(response["rows"][0]["values"]["Overall"], 0)
            self.assertEqual(response["rows"][0], response["rows"][3])
            collapsed = [(c, t, t) for c, t, _ in notes]
            self.assertEqual(engine.compute(collapsed, 1.0, [0.93, 0.98, 0.99, 0.93]),
                             response)
            bad = engine.compute([(0, 100, 99)], 1.0, [0.93])
            self.assertIn("hold tail precedes head", bad["error"])


if __name__ == "__main__":
    unittest.main()
