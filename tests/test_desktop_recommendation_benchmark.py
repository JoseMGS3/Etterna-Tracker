import unittest
from unittest.mock import patch
from scripts.desktop_recommendation_benchmark import matrix,run_case


class RecommendationBenchmarkTests(unittest.TestCase):
    def test_matrix_matches_supported_ui_options(self):
        cases=matrix("all",95,105)
        self.assertEqual(len(cases),41)
        self.assertEqual(len({name for name,_ in cases}),41)
        self.assertEqual(len(matrix("impact",95,105)),6)
        self.assertEqual(len(matrix("expected",95,105)),24)
        self.assertEqual(len(matrix("other",95,105)),11)
        for _,options in cases:
            self.assertEqual(options["min_rate"],95)
            self.assertEqual(options["max_rate"],105)

    def test_output_fingerprint_excludes_timing(self):
        result={"items":[{"chart":{"chart_id":"a"},"rating_gain":.1}],
                "total":1,"gain_elapsed_seconds":1.,"gain_diagnostics":{"cache":0}}
        later=dict(result,gain_elapsed_seconds=.1,gain_diagnostics={"cache":1})
        with patch("scripts.desktop_recommendation_benchmark.dispatch",side_effect=[result,later]):
            report=run_case("dummy",{},2)
        self.assertEqual(report["status"],"ok")
        self.assertTrue(report["exact_output_match"])
        later=dict(later,items=[{"chart":{"chart_id":"b"},"rating_gain":.1}])
        with patch("scripts.desktop_recommendation_benchmark.dispatch",side_effect=[result,later]):
            self.assertEqual(run_case("dummy",{},2)["status"],"output_changed")

    def test_empty_blocked_and_time_limit_are_distinct(self):
        for result,status in [
                ({"items":[],"reason":"No support"},"empty_result"),
                ({"items":[],"gain_blocked":True},"failed_or_incomplete"),
                ({"items":[{}],"gain_time_truncated":True},"failed_or_incomplete"),
                ({"items":[{}],"gain_truncated":True},"ok")]:
            with patch("scripts.desktop_recommendation_benchmark.dispatch",return_value=result):
                self.assertEqual(run_case("dummy",{},2)["status"],status)
