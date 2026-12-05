import unittest
from dataclasses import replace
from tracker.replay_events import InputHeader,InputEvent,InputTimeline
from tracker.replay_geometry import Geometry
from tracker.replay_failed_prefix import observed_prefix, safe_neutral_prefix, reference_clock_spread


class FailedPrefixTests(unittest.TestCase):
    def fixture(self):
        h=InputHeader("X","S",1.,0.,0.,"nomods",0,3)
        t=InputTimeline(h,(
            InputEvent(0,True,1.,0,0.,1,0),
            InputEvent(0,False,1.05,0,.05,1,0),
            InputEvent(2,True,2.5,-1,0.,0,0),
            InputEvent(2,False,2.6,-1,0.,0,0),
            InputEvent(3,True,2.7,-1,0.,0,0),
        ),())
        g=Geometry(anchors={(0,0):1.,(1,192):4.},
                   notes=[(0,1000,None),(1,4000,None)],mines=set(),
                   rolls={},holds={},head_delta_ms=0.,tail_delta_ms=0.)
        return t,g,{(0,0):(0.,1)}

    def test_future_notes_and_unreleased_suffix_are_excluded(self):
        t,g,heads=self.fixture()
        prefix,indices,proof=observed_prefix(t,g,heads)
        self.assertEqual(indices,[0])
        self.assertEqual(prefix.events,t.events[:-1])
        self.assertEqual(proof["unreleased_suffix_events"],1)
        self.assertFalse(proof["all_source_heads_selected"])
        self.assertEqual(len(g.notes),2)

    def test_missing_first_head_and_mismatched_source_fail_closed(self):
        t,g,heads=self.fixture()
        with self.assertRaises(ValueError):
            observed_prefix(t,g,{})
        with self.assertRaises(ValueError):
            observed_prefix(t,g,{(3,999):(0.,1)})

    def test_crossing_hold_is_not_treated_as_finished(self):
        t,g,heads=self.fixture()
        g=replace(g,notes=[(0,1000,3000),(1,4000,None)],holds={(0,0):144})
        t=replace(t,events=tuple(replace(e,note_type=2) if e.nearest_row==0 else e for e in t.events))
        with self.assertRaises(ValueError):
            observed_prefix(t,g,{(0,0):(0.,2)})

    def test_recover_prefix_before_inversion_without_reordering_bad_lane(self):
        t,g,heads=self.fixture()
        # The final lane inversion is after the first neutral boundary.
        # The earlier of the two corrupt timestamps also bounds observation.
        t=replace(t,events=t.events[:-1]+(
            InputEvent(3,True,3.0,-1,0.,0,0),
            InputEvent(3,False,2.0,-1,0.,0,0)))
        prefix,n,end,audit=safe_neutral_prefix(t)
        self.assertEqual(prefix.events,t.events[:4])
        self.assertEqual(n,4)
        self.assertEqual(end,2.)
        self.assertEqual(audit["omitted_events"],2)
        # A late inversion cannot turn an unobserved note into a judgment.
        with self.assertRaises(ValueError):
            observed_prefix(t,g,heads,allow_recovery=True)

    def test_partial_roll_head_only_uses_validated_native_subtype(self):
        t,g,heads=self.fixture()
        g=replace(g,rolls={(0,0):48})
        t=replace(t,events=tuple(replace(e,note_type=2,note_subtype=1)
                      if e.nearest_row==0 else e for e in t.events))
        prefix,indices,proof=observed_prefix(t,g,{(0,0):(0.,2)},allow_recovery=True)
        self.assertEqual(indices,[0])
        self.assertEqual(proof["roll_policy"],"flattened_roll_heads_only_v1")
        self.assertEqual(proof["selected_roll_heads"],1)

    def test_partial_native_row_shift_requires_clock_and_typed_inventory(self):
        t,g,heads=self.fixture()
        g=replace(g,anchors={(0,48):1.,(1,240):4.})
        # All referenced events and the V2 head map to source row 48.
        prefix,indices,proof=observed_prefix(t,g,heads,allow_recovery=True)
        self.assertEqual(indices,[0])
        self.assertEqual(proof["native_row_offset_recovery"]["offset_rows"],48)
        self.assertEqual(prefix.events[0].nearest_row,48)
        self.assertEqual(prefix.events[0].song_seconds,t.events[0].song_seconds)
        g=replace(g,anchors={(0,48):1.003,(1,240):4.})
        with self.assertRaisesRegex(ValueError,"all-event clock"):
            observed_prefix(t,g,heads,allow_recovery=True)

    def test_short_guard_only_when_first_window_is_observed(self):
        t,g,heads=self.fixture()
        t=replace(t,events=t.events[:2]+(
            InputEvent(2,True,1.65,-1,0.,0,0),
            InputEvent(2,False,1.7,-1,0.,0,0)))
        with self.assertRaises(ValueError):
            observed_prefix(t,g,heads)
        prefix,indices,proof=observed_prefix(t,g,heads,allow_recovery=True)
        self.assertEqual(indices,[0])
        self.assertEqual(proof["guard_ms"],500.)
        self.assertEqual(prefix.events,t.events)
        t=replace(t,events=t.events[:2])
        with self.assertRaises(ValueError):
            observed_prefix(t,g,heads,allow_recovery=True)


    def test_reference_clock_spread_never_rewrites_events(self):
        t,_,_=self.fixture()
        coherent=reference_clock_spread(t)
        self.assertEqual(coherent["inconsistent_rows"],0)
        shifted=replace(t,events=(t.events[0],
            replace(t.events[1],song_seconds=1.056),*t.events[2:]))
        before=shifted.events
        audit=reference_clock_spread(shifted)
        self.assertEqual(audit["inconsistent_rows"],1)
        self.assertAlmostEqual(audit["max_spread_ms"],6.)
        self.assertEqual(audit["example_rows"],[0])
        self.assertEqual(shifted.events,before)
