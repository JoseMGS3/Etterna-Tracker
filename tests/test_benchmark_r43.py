from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

from scripts.benchmark_r43 import compare, benchmark, save, numeric_metrics


def sample(plays, sha="a", rating=10):
    return ({"profile_sha256": sha, "ratings": {"Overall":rating},
             "calculated_ratings": {}, "final_ratings": {}, "published_at":sha},
            {k: {"chart_key":c, "rate":r, "rc":5, "status":"simulated"}
             for k,c,r in plays})


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.before = sample([("1","X",1.)])

    def test_scenarios(self):
        for ident, chart, rate in (("T04","X",1.), ("T05","X",1.1), ("T06","Y",1.)):
            after = sample([("1","X",1.), ("2",chart,rate)], "b")
            self.assertTrue(compare(ident,self.before,after)["scenario_valid"])
            self.assertFalse(compare("T02",self.before,after)["scenario_valid"])
            self.assertIsNone(compare(ident,self.before,after)["regression"])
        self.assertFalse(compare("T04",self.before,self.before)["scenario_valid"])
        after = sample([("1","X",1.)]+[(str(i),str(i),1.) for i in range(2,7)],"b")
        self.assertTrue(compare("T07",self.before,after)["scenario_valid"])

    def test_unchanged_regression(self):
        a = compare("T03",self.before,self.before)
        self.assertTrue(a["scenario_valid"])
        self.assertFalse(a["regression"])
        after = sample([("1","X",1.)],rating=11)
        after[1]["1"]["rc"]=6
        result = compare("T03",self.before,after)
        self.assertTrue(result["regression"])
        self.assertEqual(result["changed_existing_fields"],{"rc":1})
        self.assertEqual(result["changed_rating_fields"],["ratings"])

    def test_resume_and_export(self):
        metrics = {"elapsed_seconds":1.2,"timings":{"total_seconds":1},
                   "performance":{"scores_reused":1,"individual_keys_computed":0},
                   "delta":{"changed":0},"snapshot_matches_live":True}
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with patch("scripts.benchmark_r43.fingerprint",return_value={"test":1}), \
                 patch("scripts.benchmark_r43.run_update",return_value=(self.before,self.before,metrics)) as run:
                with patch("builtins.input",side_effect=["","q"]):
                    benchmark(folder/"db",folder)
                with patch("builtins.input",side_effect=["","s","q"]):
                    benchmark(folder/"db",folder)
                self.assertEqual(run.call_count,2)
            data = json.loads((folder/"r43_benchmark.json").read_text())
            self.assertEqual([r["id"] for r in data["results"]],["T01","T02","T03"])
            self.assertEqual(data["results"][-1]["state"],"skipped")
            self.assertIn("Median unchanged-profile update: 1.000 s",(folder/"r43_benchmark.md").read_text())
            self.assertIn("individual_keys_computed",(folder/"r43_benchmark.csv").read_text(encoding="utf-8-sig"))

    def test_failed_attempt_can_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with patch("scripts.benchmark_r43.fingerprint",return_value={"test":1}), \
                 patch("scripts.benchmark_r43.run_update",side_effect=RuntimeError("private path")), \
                 patch("builtins.input",return_value=""):
                benchmark(folder/"db",folder)
            data = json.loads((folder/"r43_benchmark.json").read_text())
            self.assertEqual(data["results"][0]["state"],"failed")
            self.assertNotIn("private path",str(data))
            self.assertNotIn("in_progress",data)

    def test_filter_metrics(self):
        self.assertEqual(numeric_metrics({"path":"private","cache":{"hit":1,"path":"p"}}),{"cache":{"hit":1}})


    def test_quick_four_runs(self):
        metrics={"elapsed_seconds":1.0,"timings":{"total_seconds":1},
                 "performance":{},"delta":{},"snapshot_matches_live":True}
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            with patch("scripts.benchmark_r43.fingerprint",return_value={"test":1}), \
                 patch("scripts.benchmark_r43.run_update",return_value=(self.before,self.before,metrics)) as run:
                benchmark(folder/"db",folder,quick=True)
            self.assertEqual(run.call_count,4)
            self.assertEqual([c.kwargs for c in run.call_args_list],
                             [{"full":True},{"no_unchanged":True},{"no_unchanged":True},{}])
            data=json.loads((folder/"r43_benchmark.json").read_text())
            self.assertEqual([r["id"] for r in data["results"]],["T01","T02","T03","T09"])
            self.assertTrue(all(r["scenario_valid"] for r in data["results"]))
