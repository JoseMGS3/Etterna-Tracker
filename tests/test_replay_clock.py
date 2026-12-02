from types import SimpleNamespace
import unittest

from tracker.replay_clock import sm_row_clock, clock_residuals
from tracker.replay_events import decode_input_timeline


class ReplayClockTests(unittest.TestCase):
    def test_row_clock_bpm_stop_delay_and_offset(self):
        data = {"format": "sm", "bpms": [(0, 120), (2, 240)],
                "stops": [(1, .2)], "delays": [(2, .1)], "offset": .05}
        chart = {"note_data": "1000\n0200\n0030\n0001"}
        anchors = sm_row_clock(data, chart)
        self.assertAlmostEqual(anchors[(0, 0)], -.05)
        self.assertAlmostEqual(anchors[(1, 48)], .45)
        self.assertAlmostEqual(anchors[(3, 144)], 1.5)
        self.assertNotIn((2, 96), anchors)

    def test_rate_scaled_offset_and_global_offset_sign(self):
        score = SimpleNamespace(chart_key="Xchart", score_key="Sscore", rate=1.5)
        text = ("Xchart Sscore 1.5 0.05 0.02 nomods 0 3\n"
                "0 1 1.985 96 0.01 1 0\n"
                "0 0 2.100 96 0.1 1 0\n"
                "1 1 2.955 192 -0.01 1 0\n"
                "2 1 4.000 288 0 1 0\n"
                "3 1 4.100 -1 0 1 0\n")
        timeline = decode_input_timeline(text, score)
        r = clock_residuals(timeline, {(0, 96): 2.0, (1, 192): 3.0})
        self.assertEqual(r["anchors"], 2)
        self.assertEqual(r["unmatched_press_references"], 1)
        self.assertAlmostEqual(r["raw_median_ms"], -30)
        self.assertAlmostEqual(r["global_corrected_max_abs_ms"], 0)
        self.assertEqual(r["global_corrected_within_1ms"], 2)

    def test_no_anchors_is_not_a_pass(self):
        score = SimpleNamespace(chart_key="Xchart", score_key="Sscore", rate=1)
        timeline = decode_input_timeline(
            "Xchart Sscore 1 0 0 nomods 0 3\n0 1 1 -1 0 1 0\n", score)
        result = clock_residuals(timeline, {})
        self.assertEqual(result["anchors"], 0)
        self.assertNotIn("global_corrected_max_abs_ms", result)


if __name__ == "__main__":
    unittest.main()
