import unittest
from tracker.replay_geometry import simfile_objects, compare_geometry, GeometryMismatch
from tracker.replay_sm_precision import verify_decimal_row_segments
from tracker.vendor.stepmania_timing import SSCWarpTiming
from tracker.vendor import chart_loader as loader
import math


class DecimalBpmRowTests(unittest.TestCase):
    def test_exact_legacy_and_native_proof(self):
        data={"format":"sm","bpms":[(0.,10.),(1.0004,600.)],
              "offset":-0.5,"stops":[],"delays":[]}
        chart={"note_data":"1000\n0100\n0010\n0001"}
        def clock(d):
            return SSCWarpTiming(bpms=d["bpms"],offset=d["offset"],
                                 stops=[],delays=[],warps=[])
        c=clock(data)
        _,_,_,_,objects,_=simfile_objects(loader._parse_sm_rows(chart["note_data"]),c)
        raw=[(col,math.floor(loader._beat_to_seconds(b,data["bpms"],[],[],
                         data["offset"])*1000+1e-7),None)
             for col,b,_ in loader._stepmania_hold_events(chart["note_data"])]
        with self.assertRaises(GeometryMismatch):
            compare_geometry(raw,objects)
        fixed,e=verify_decimal_row_segments(data,chart,raw,objects,c)
        self.assertLessEqual(compare_geometry(fixed,objects)[0],1.000001)
        self.assertEqual(e["policy"],"simfile_decimal_bpm_rows_v1")
        self.assertEqual(e["endpoint_count"],4)
        self.assertEqual(e["non_grid_bpm_segments"],1)
        self.assertGreater(e["max_untruncated_delta_ms"],2)
        with self.assertRaises(ValueError):
            verify_decimal_row_segments(data,chart,[(0,raw[0][1]+1,None)]+raw[1:],objects,c)
        for d in (dict(data,stops=[(1.,.1)]),
                  dict(data,bpms=[(0.,10.),(1.001,600.)])):
            with self.assertRaises(ValueError):
                verify_decimal_row_segments(d,chart,raw,objects,clock(d))
        bad=list(objects)
        col,h,t,k=bad[-1]
        bad[-1]=(col,h+.01,t,k)
        with self.assertRaises(ValueError):
            verify_decimal_row_segments(data,chart,raw,bad,c)
