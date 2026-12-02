import os
from types import SimpleNamespace
import unittest

from tracker.replay_events import decode_input_timeline
from tracker.replay_judge import prepare_request, ReplayJudge

SCORE = SimpleNamespace(chart_key="Xchart", score_key="Sscore", rate=1.5)
HEADER = "Xchart Sscore 1.5 0 -0.2 nomods 123 3\n"
EVENTS = "0 1 1.325 48 0.016666 1 0\n0 0 1.340 48 0.026666 1 0\n"
CLOCK = {"anchors": 1, "unmatched_press_references": 0,
         "global_corrected_max_abs_ms": 0.01}


class ReplayJudgeAdapterTests(unittest.TestCase):
    def test_preserves_raw_times_and_rate(self):
        t = decode_input_timeline(HEADER + EVENTS, SCORE)
        r = prepare_request(t, [(0, 1000, None)], 5, CLOCK)
        self.assertEqual(r["rate"], 1.5)
        self.assertEqual(r["global_offset"], -.2)
        self.assertEqual(r["events"][0]["song_seconds"], 1.325)
        self.assertEqual(r["notes"], [(0, 1000, None)])

    def test_rejects_mods_from_either_source(self):
        for header, mods in [(HEADER.replace("nomods", "Left"), None),
                             (HEADER, "Hidden, NoHolds")]:
            with self.subTest(header=header, mods=mods), self.assertRaisesRegex(ValueError, "modifier"):
                prepare_request(decode_input_timeline(header+EVENTS, SCORE),
                                [(0, 1000, None)], 5, CLOCK, profile_modifiers=mods)

    def test_unverified_clock_and_missing_release_rejected(self):
        t = decode_input_timeline(HEADER+EVENTS, SCORE)
        for clock in ({}, dict(CLOCK, global_corrected_max_abs_ms=2),
                      dict(CLOCK, unmatched_press_references=1)):
            with self.assertRaisesRegex(ValueError, "clock"):
                prepare_request(t, [(0, 1000, None)], 5, clock)
        with self.assertRaisesRegex(ValueError, "input sequence"):
            prepare_request(decode_input_timeline(HEADER+EVENTS.splitlines()[0]+"\n", SCORE),
                            [(0, 1000, None)], 5, CLOCK)

    @unittest.skipUnless(os.environ.get("ETTERNA_REPLAY_REFERENCE"),
                         "pinned upstream checkout not configured")
    def test_actual_worker_two_requests(self):
        t = decode_input_timeline(HEADER+EVENTS, SCORE)
        r = prepare_request(t, [(0, 1000, None)], 5, CLOCK)
        with ReplayJudge(os.environ["ETTERNA_REPLAY_REFERENCE"]) as worker:
            a = worker.judge(r)
            self.assertEqual(a["counts"], [0, 1, 0, 0, 0, 0, 0])
            self.assertEqual(a["accuracy_percent"], 100)
            self.assertIsNone(a["player_dan_credit"])
            with self.assertRaisesRegex(ValueError, "invalid score modifier"):
                worker.judge(dict(r, header_modifiers="Left"))
            self.assertEqual(worker.judge(r), a)


if __name__ == "__main__":
    unittest.main()
