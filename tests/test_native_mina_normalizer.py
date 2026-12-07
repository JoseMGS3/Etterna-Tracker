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


    def test_osu_stoi_and_variable_timing(self):
        from scripts.native_mina_normalizer import stoi,osu_bpm_timing,osu_ms_row
        self.assertEqual(stoi("-15.3469"),-15)
        self.assertEqual(stoi("1250:0:0:0:0:"),1250)
        self.assertEqual(stoi("4.0"),4)
        timing=osu_bpm_timing({"TimingPoints":["-15.3469,500,4","1000,250,4","1500,-50,4"]})
        self.assertEqual(timing.bps,{0:2.,96:4.,192:2.})
        self.assertEqual([osu_ms_row(ms,timing) for ms in (0,1000,1250,1500,1750)],[0,96,144,192,216])

    def test_osu_shared_timing_holds_and_lifts(self):
        from scripts.native_mina_normalizer import normalize
        header="osu file format v14\n[General]\nMode:3\n[Difficulty]\nCircleSize:4\n[TimingPoints]\n-15.3469,500,4,2,0,100,1,0\n[HitObjects]\n"
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);a=root/"a.osu";b=root/"b.osu"
            a.write_text(header+"64,192,1000,128,0,1500:0:0:0:0:\n64,192,1250,1,0\n192,192,1750,1,0\n")
            b.write_text(header+"64,192,2000,1,0\n")
            self.assertEqual(normalize(a,None)["rows"],[[1,0.],[2,.75]])
            lifts=normalize(a,None,use_lifts=True)
            self.assertEqual(lifts["raw_rows"],[[0,1,1.],[48,0,1.5],[72,2,1.75]])
            self.assertEqual(lifts["rows"],[[1,0.],[2,.75]])
            b.write_text(header.replace(",500,",",250,")+"64,192,2000,1,0\n")
            with self.assertRaises(NotImplementedError):normalize(a,None)
            self.assertEqual(normalize(a,None,timing_override=Timing([(0.,120.)]))["rows"],[[1,0.],[2,.75]])

    def test_cache_timing_readonly_and_identity(self):
        import sqlite3
        from scripts.native_mina_cache_timing import cache_timing
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/"Cache").mkdir();path=root/"Cache"/"cache.db"
            with sqlite3.connect(path) as db:
                db.executescript("""CREATE TABLE dbinfo(VERSION); INSERT INTO dbinfo VALUES(248);
                CREATE TABLE songs(ID,OFFSET,BPMS,STOPS,DELAYS,WARPS,FAKES);
                INSERT INTO songs VALUES(1,0.125,'0=180.000001','','','','');
                CREATE TABLE timingdatas(ID,OFFSET,BPMS,STOPS,DELAYS,WARPS,FAKES);
                CREATE TABLE steps(STEPFILENAME,TIMINGDATAID,SONGID,CHARTKEY,STEPSTYPE);
                INSERT INTO steps VALUES('a.sm',NULL,1,'X1','dance-single');""")
            class Resolver:
                def source(self,p):return root/p
            before=path.read_bytes()
            timing=cache_timing(root,root/"a.sm","X1",Resolver())
            self.assertEqual(timing.offset,.125)
            with self.assertRaises(ValueError):cache_timing(root,root/"b.sm","X1",Resolver())
            self.assertEqual(path.read_bytes(),before)
