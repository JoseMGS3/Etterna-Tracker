import unittest
from dataclasses import replace
from tracker.replay_events import InputHeader,InputEvent,InputTimeline
from tracker.replay_geometry import Geometry
from tracker.replay_failed_prefix import observed_prefix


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
