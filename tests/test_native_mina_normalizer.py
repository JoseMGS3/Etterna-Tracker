import tempfile
from pathlib import Path
import unittest
from scripts.native_mina_normalizer import Timing, f32, note_masks, normalize, beat, div, mul, sub, add
from scripts.native_mina_normalizer_audit import geometry,ordinal

class NativeNormalizerTests(unittest.TestCase):
    def test_constant_bpm(self):
        t=Timing([(0.,180.)],.125)
        self.assertEqual(t.elapsed([0,12,24,36]),[sub(div(beat(r),3.),f32(.125)) for r in (0,12,24,36)])
        self.assertNotEqual(t.elapsed([12])[0],round(t.elapsed([12])[0]*1000)/1000)

    def test_native_multi_bpm_interpolation(self):
        t=Timing([(0.,180.),(4.,210.)],.123)
        rows=[0,17,192,215,500]
        d=div(4.,3.);d2=div(beat(500-192),3.5)
        expected=[sub(mul(d,div(float(r),192.)),f32(.123)) for r in rows[:3]]
        expected += [sub(add(d,mul(d2,div(float(r-192),308.))),f32(.123)) for r in rows[3:]]
        self.assertEqual(t.elapsed(rows),expected)

    def test_redundant_bpm(self):
        t=Timing([(0.,180.),(4.,180.)])
        self.assertEqual(len(t.bps),1)

    def test_events_and_judgeability(self):
        t=Timing([(0.,120.)],0.,stops=[(1.,.25)],delays=[(2.,.125)],warps=[(3.,2.)],fakes=[(6.,1.)])
        self.assertEqual(t.elapsed([0,48,96,144,192,240,288,336]),[0.,.5,1.375,1.875,1.875,1.875,2.375,2.875])
        self.assertFalse(t.judgable(144));self.assertFalse(t.judgable(192));self.assertTrue(t.judgable(240))
        self.assertFalse(t.judgable(288));self.assertTrue(t.judgable(336))

    def test_stop_at_warp_is_judgable(self):
        t=Timing([(0.,120.)],stops=[(2.,.25)],warps=[(1.,2.)])
        self.assertTrue(t.judgable(96))
        self.assertEqual(t.elapsed([48,96,144]),[.5,.5,.75])

    def test_masks_and_holds(self):
        self.assertEqual(note_masks("M000\n1200\n0300\n0011"),{0:0,48:3,144:12})
        with self.assertRaises(NotImplementedError):note_masks("2000\n0000")
        with self.assertRaises(NotImplementedError):note_masks("3000")
        with self.assertRaises(NotImplementedError):note_masks("10000")

    def test_source_formats(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            sm=root/"a.sm"
            sm.write_text("#OFFSET:0.125;#BPMS:0=180;#NOTES:dance-single::Hard:5:0,0,0,0,0:\nM000\n1000\n0100\n0011\n;")
            n=normalize(sm,0)
            self.assertEqual(n["raw_rows"][0],[0,0,-.125])
            self.assertEqual(n["rows"],[[1,sub(sub(div(1.,3.),.125),-.125)],
                                        [2,sub(sub(div(2.,3.),.125),-.125)],[12,1.]])
            ssc=root/"a.ssc"
            ssc.write_text("#VERSION:0.83;#BPMS:0=120;#OFFSET:0.25;#NOTEDATA:;#STEPSTYPE:dance-single;#BPMS:0=240;#NOTES:\n1000\n0100\n0010\n0001\n;")
            n=normalize(ssc,0)
            self.assertEqual(n["rows"],[[1,0.],[2,.25],[4,.5],[8,.75]])
            self.assertEqual(n["raw_rows"][0][2],-.25)
            osu=root/"a.osu"
            osu.write_text("osu file format v14\n[General]\nMode:3\n[Difficulty]\nCircleSize:4\n[TimingPoints]\n0,500,4,2,0,100,1,0\n[HitObjects]\n64,192,1000,1,0\n192,192,1125,1,0\n")
            n=normalize(osu,None)
            self.assertEqual(n["raw_rows"],[[0,1,1.],[12,2,1.125]])
            self.assertEqual(n["rows"],[[1,0.],[2,.125]])

    def test_geometry_first_difference_and_variant(self):
        g=geometry([(0,1,0.),(1,2,.1)],[[0,1,0.],[1,2,.1001]])
        self.assertTrue(g["row_masks_equal"])
        self.assertFalse(g["absolute_times_exact"])
        self.assertEqual(g["first_difference"]["index"],1)
        self.assertFalse(geometry([(0,1,0.)],[[0,2,0.]])["row_masks_equal"])
        self.assertEqual(ordinal({"variant_key":"V1:"+"a"*64+":3","source_sha256":"a"*64}),3)
        with self.assertRaises(ValueError):ordinal({"variant_key":"V1:"+"a"*64+":3","source_sha256":"b"*64})
