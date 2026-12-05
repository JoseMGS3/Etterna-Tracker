import unittest
from dataclasses import replace
from tracker.replay_events import InputHeader, InputTimeline, InputEvent
from tracker.replay_input_diagnostics import chronological_candidate
from tracker.replay_clock_segments import summarize_reference_segments


class IncompatibleInputTests(unittest.TestCase):
    def timeline(self, entries):
        return InputTimeline(InputHeader("X","S",1.,0.,0.,"nomods",0,3),
            tuple(InputEvent(c,p,t,-1,0.,9,3) for c,p,t in entries),())

    def test_complete_pairs_reordered_only_as_diagnostic_hypothesis(self):
        t=self.timeline([(0,True,2.),(0,False,2.1),
                         (0,True,1.),(0,False,1.1)])
        original=t.events
        candidate,proof=chronological_candidate(t)
        self.assertEqual(candidate.events,original[2:]+original[:2])
        self.assertEqual(t.events,original)
        self.assertEqual(proof["same_lane_reordered_positions"],4)
        self.assertEqual(proof["timestamps_modified"],0)
        self.assertFalse(proof["historical_order_confirmed"])
        self.assertFalse(proof["credit_eligible"])
        self.assertIsNone(proof["player_dan_credit"])

    def test_overlap_and_ties_are_not_repaired(self):
        for entries in ([(0,True,1.),(0,False,3.),(0,True,2.),(0,False,4.)],
                        [(0,True,2.),(0,False,2.),(0,True,1.),(0,False,1.1)],
                        [(0,True,2.),(0,False,2.1),(0,True,1.)]):
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                chronological_candidate(self.timeline(entries))

    def test_clock_segments_bracket_unreferenced_events(self):
        refs=[(i,i/10,i,i%4,.002*(i%2)) for i in range(8)]
        refs += [(i,i/10,i,i%4,-4.+.002*(i%2)) for i in range(10,18)]
        evidence=summarize_reference_segments(refs)
        self.assertEqual(len(evidence["segments"]),2)
        self.assertEqual(evidence["reference_count"],16)
        self.assertTrue(evidence["all_segments_well_supported"])
        self.assertEqual(evidence["transitions"][0]["unreferenced_event_count"],2)
        self.assertAlmostEqual(evidence["transitions"][0]["delta_median_residual_ms"],-4.)
        self.assertFalse(evidence["physical_input_simulated"])
        self.assertFalse(evidence["historical_sync_confirmed"])
        self.assertIsNone(evidence["player_dan_credit"])

    def test_one_reference_is_not_supported_segment(self):
        refs=[(i,i/10,i,i%4,0.) for i in range(8)]+[(9,.9,9,1,3.)]
        e=summarize_reference_segments(refs)
        self.assertFalse(e["all_segments_well_supported"])
        with self.assertRaises(ValueError):
            summarize_reference_segments(refs+[(8,.8,8,0,0.)])
