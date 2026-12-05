import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tracker.replay_events import InputHeader, InputTimeline
from tracker.replay_geometry import Geometry
from tracker.replay_partial_timing import translate_origin, ssc_header_candidates
from tracker.vendor.stepmania_timing import SSCWarpTiming


class PartialTimingTests(unittest.TestCase):
    def test_origin_translation_uses_header_not_replay_fit(self):
        clock=SSCWarpTiming(bpms=[(0,120)],stops=[],delays=[],warps=[],offset=-1)
        g=Geometry({(0,0):1.},[(0,1000,1500)],set(),{}, {(0,0):48},0.,0.,row_clock=clock)
        recovered,proof=translate_origin(g,-1,-.5)
        self.assertEqual(recovered.notes,[(0,500.,1000.)])
        self.assertEqual(recovered.anchors,{(0,0):.5})
        self.assertEqual(recovered.row_clock.seconds(1),1.)
        self.assertEqual(g.row_clock.seconds(1),1.5)
        self.assertEqual(g.notes,[(0,1000,1500)])
        self.assertEqual(proof["translation_ms"],-500.)
        with self.assertRaises(ValueError):
            translate_origin(g,-1,-1)
