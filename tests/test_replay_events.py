from types import SimpleNamespace
import unittest

from tracker.replay_events import decode_input_timeline, inspect_timeline

SCORE = SimpleNamespace(chart_key="Xchart", score_key="Sscore", rate=1.2)
HEADER = "Xchart Sscore 1.200000 0.01 -0.02 nomods 123 3\n"


class ReplayEventsTests(unittest.TestCase):
    def test_preserve_raw_times_offsets_and_markers(self):
        t = decode_input_timeline(HEADER + "0 1 1.000000 48 0.005000 1 0\n"
                                  "0 0 1.500000 96 -0.003000 2 0\n"
                                  "H 96 0 1\nM 144 1\nX 2 192 1 0\n", SCORE)
        self.assertEqual(t.header.rate, 1.2)
        self.assertEqual(t.header.global_offset, -0.02)
        self.assertEqual(t.header.song_offset, 0.01)
        self.assertEqual(t.header.rng_seed, 123)
        self.assertEqual(t.events[0].song_seconds, 1.0)
        self.assertEqual(t.events[0].nearest_offset_seconds, 0.005)
        self.assertEqual(t.events[1].song_seconds, 1.5)
        self.assertEqual((t.markers[2].row, t.markers[2].column), (192, 2))
        self.assertEqual(t.markers[0].note_subtype, 1)
        self.assertEqual(inspect_timeline(t, 4), {"event_count": 2,
            "backwards_events": 0, "duplicate_presses": 0, "orphan_releases": 0,
            "outside_columns": 0, "held_at_end": [], "outside_marker_columns": 0})

    def test_implicit_normal_hold_subtype(self):
        t = decode_input_timeline(HEADER + "0 1 1 48 0 2 0\n"
            "0 0 1.5 96 0 2 0\nH 72 0\nH 96 1 0\nH 120 2 1\n", SCORE)
        self.assertEqual([m.note_subtype for m in t.markers], [0, 0, 1])
        self.assertEqual([e.song_seconds for e in t.events], [1, 1.5])

    def test_diagnostics_do_not_repair_unbalanced_input(self):
        t = decode_input_timeline(HEADER + "0 1 2 48 0 1 0\n"
            "0 1 1 48 0 1 0\n1 0 3 96 0 1 0\n"
            "6 1 4 96 0 1 0\nX 6 192 1 0\n", SCORE)
        result = inspect_timeline(t, 4)
        self.assertEqual(result, {"event_count": 4, "backwards_events": 1,
            "duplicate_presses": 1, "orphan_releases": 1,
            "outside_columns": 1, "held_at_end": [0], "outside_marker_columns": 1})
        self.assertEqual([e.song_seconds for e in t.events], [2, 1, 3, 4])
        self.assertEqual(len(t.events), 4)

    def test_identity_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "identity mismatch"):
            decode_input_timeline(HEADER.replace("Xchart", "Xother") +
                                  "0 1 1 48 0 1 0\n", SCORE)


if __name__ == "__main__":
    unittest.main()
