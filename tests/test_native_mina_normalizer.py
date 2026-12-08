from contextlib import closing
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
            with closing(sqlite3.connect(path)) as db, db:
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

    def test_cache_roundtrip_segments_and_offset(self):
        from scripts.native_mina_normalizer import cache_roundtrip
        original=Timing([(0.,123.456789),(1.25,200.123456)],.123456789,
                        stops=[(2.,f32(.123456789))],delays=[(3.,f32(.23456789))],
                        warps=[(4.,.5)],fakes=[(5.,.25)])
        result=cache_roundtrip(original,decimals=6)
        self.assertIsNot(result,original)
        self.assertEqual(result.offset,original.offset)
        self.assertEqual(result.bps,{r:div(f32(float(f"{mul(v,60.):.6f}")),60.)
                                     for r,v in original.bps.items()})
        self.assertEqual(result.stops,{96:f32(.123457)})
        self.assertEqual(result.delays,{144:f32(.234568)})
        self.assertEqual(result.warps,original.warps)
        self.assertEqual(result.fakes,original.fakes)
        self.assertNotEqual(result.stops,original.stops)
        self.assertEqual(original.stops,{96:f32(.123456789)})
        with self.assertRaises(NotImplementedError):
            cache_roundtrip(Timing([(0.,120.)],stops=[(1.,.0000001)]),decimals=6)
        song=cache_roundtrip(original,decimals=3)
        self.assertEqual(song.bps,{0:div(f32(123.457),60.),60:div(f32(200.123),60.)})
        self.assertEqual(song.stops,{96:f32(.123)})
        self.assertEqual(song.delays,{144:f32(.235)})
        self.assertEqual(song.offset,original.offset)
        self.assertNotEqual(song.bps,result.bps)
        with self.assertRaises(ValueError):cache_roundtrip(original,decimals=4)

    def test_cache_emulation_sm_and_osu(self):
        from scripts.native_mina_normalizer import cache_roundtrip, osu_bpm_timing
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            sm=root/"a.sm"
            sm.write_text("#OFFSET:0.123456789;#BPMS:0=123.456789;#STOPS:1=0.123456789;#NOTES:dance-single::Hard:5:0,0,0,0,0:\n1000\n0100\n0010\n0001\n;")
            original=Timing([(0.,123.456789)],.123456789,stops=[(1.,.123456789)])
            raw=normalize(sm,0)
            emulated=normalize(sm,0,emulate_cache=True)
            self.assertEqual(emulated["timing_source"],"emulated_cache")
            self.assertEqual(emulated["raw_rows"],normalize(sm,0,timing_override=cache_roundtrip(original,decimals=3))["raw_rows"])
            self.assertNotEqual(raw["raw_rows"],emulated["raw_rows"])
            with self.assertRaises(ValueError):
                normalize(sm,0,timing_override=original,emulate_cache=True)
            osu=root/"a.osu"
            osu.write_text("osu file format v14\n[General]\nMode:3\n[Difficulty]\nCircleSize:4\n[TimingPoints]\n0,487.123456,4,2,0,100,1,0\n1000,375.123456,4,2,0,100,1,0\n[HitObjects]\n64,192,1000,1,0\n192,192,1125,1,0\n320,192,2000,128,0,2500:0:0:0:0:\n448,192,3000,1,0\n")
            timing=osu_bpm_timing({"TimingPoints":["0,487.123456,4","1000,375.123456,4"]})
            for lifts in (False,True):
                result=normalize(osu,None,emulate_cache=True,use_lifts=lifts)
                reference=normalize(osu,None,timing_override=cache_roundtrip(timing,decimals=3),use_lifts=lifts)
                self.assertEqual(result["raw_rows"],reference["raw_rows"])
                self.assertEqual(result["rows"],reference["rows"])

    def test_reference_identity_diagnostics(self):
        from scripts.native_mina_normalizer_audit import verify_reference_identity
        from scripts.native_mina_export import digest
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/"a.sm";source.write_bytes(b"chart")
            class Resolver:
                def source(self,p):return {"a":source,"b":root/"b.sm"}.get(p)
            resolver=Resolver()
            c={"source":"a","chart_key":"X1","source_sha256":digest(b"chart")}
            e={"filename":"a","key":"X1"}
            self.assertEqual(verify_reference_identity(c,e,resolver),source)
            for change,message in [({"filename":"z"},"Native exported source not resolved"),
                                   ({"filename":"b"},"Native filename mismatch"),
                                   ({"key":"X2"},"Native ChartKey mismatch")]:
                with self.assertRaisesRegex(ValueError,message):
                    verify_reference_identity(c,dict(e,**change),resolver)
            with self.assertRaisesRegex(ValueError,"Manifest source not resolved"):
                verify_reference_identity(dict(c,source="z"),e,resolver)
            with self.assertRaisesRegex(ValueError,"Manifest source SHA256 mismatch"):
                verify_reference_identity(dict(c,source_sha256="bad"),e,resolver)

    def test_cache_precision_uses_song_or_chart_timing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);path=root/"a.ssc"
            header="#VERSION:0.83;#BPMS:0=123.456789;#OFFSET:0.125;"
            notes="#NOTES:\n1000\n0100\n0010\n0001\n;"
            chart="#NOTEDATA:;#STEPSTYPE:dance-single;"
            path.write_text(header+chart+notes+chart+"#BPMS:0=123.456789;"+notes)
            # Expected independently from the song and steps SQL strings.
            song=Timing([(0.,f32(123.457))],.125)
            local=Timing([(0.,f32(123.456787))],.125)
            for index,expected in ((0,song),(1,local)):
                a=normalize(path,index,emulate_cache=True)
                b=normalize(path,index,timing_override=expected)
                self.assertEqual(a["raw_rows"],b["raw_rows"])
                self.assertEqual(a["rows"],b["rows"])
            self.assertNotEqual(normalize(path,0,emulate_cache=True)["raw_rows"],
                                normalize(path,1,emulate_cache=True)["raw_rows"])

    def test_legacy_sm_finite_warps(self):
        from scripts.native_mina_normalizer import legacy_sm_timing
        bp,st,w,offset=legacy_sm_timing([(0.,120.)],[(1.,-1.)],0.)
        self.assertEqual((bp,st,w,offset), ([(0.,120.)],[],[(1.,2.)],0.))
        bp,st,w,offset=legacy_sm_timing([(0.,120.),(1.,-120.),(2.,120.)],[],0.)
        self.assertEqual(w,[(1.,2.)])
        bp,st,w,offset=legacy_sm_timing([(0.,120.),(1.,10000000.),(3.,120.)],[],0.)
        self.assertEqual(w,[(1.,2.)])
        bp,st,w,offset=legacy_sm_timing([(0.,120.)],[(1.,-1.),(2.,1.)],0.)
        self.assertEqual((w,st), ([(1.,1.)],[(2.,.5)]))
        with self.assertRaises(NotImplementedError):
            legacy_sm_timing([(0.,120.),(1.,-120.)],[],0.)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"warp.sm"
            p.write_text("#BPMS:0=120;#STOPS:1=-1;#NOTES:dance-single::Hard:5:0,0,0,0,0:\n1000\n0100\n0010\n0001\n,\n1000\n0100\n0010\n0001\n;")
            expected=[[0,1,0.],[144,8,.5],[192,1,1.],[240,2,1.5],[288,4,2.],[336,8,2.5]]
            for cached in (False,True):
                self.assertEqual(normalize(p,0,emulate_cache=cached)["raw_rows"],expected)

    def test_osu_native_hold_merge(self):
        from scripts.native_mina_normalizer import osu_add_hold
        lane={0:(1,0),12:(1,0),24:(1,0),36:(1,0),48:(1,0)}
        osu_add_hold(lane,0,24)
        self.assertEqual(lane,{0:(2,24),36:(1,0),48:(1,0)})
        osu_add_hold(lane,24,48)
        self.assertEqual(lane,{0:(2,48)})
        osu_add_hold(lane,49,60)
        self.assertEqual(lane,{0:(2,48),49:(2,11)})
        # A lift immediately before a later start prevents looking past it.
        lane={0:(2,48),24:(0,0)}
        osu_add_hold(lane,30,60)
        self.assertEqual(lane,{0:(2,48),24:(0,0),30:(2,30)})
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"a.osu"
            p.write_text("osu file format v14\n[General]\nMode:3\n[Difficulty]\nCircleSize:4\n[TimingPoints]\n0,500,4,2,0,100,1,0\n[HitObjects]\n64,192,1000,128,0,1500:0:0:0:0:\n64,192,1250,128,0,1750:0:0:0:0:\n192,192,2000,1,0\n")
            self.assertEqual(normalize(p,None)["raw_rows"],[[0,1,1.],[96,2,2.]])
            self.assertEqual(normalize(p,None,use_lifts=True)["raw_rows"],[[0,1,1.],[72,0,1.75],[96,2,2.]])

    def test_expanded_native_requests(self):
        from scripts.native_mina_export import expanded_cases
        real={"id":"S1","chart_key":"X1","rate":1.,"goal":.93,"expected_ssr":{"Overall":1.}}
        cases=expanded_cases([real],[.9,1.],[.93,.965])
        self.assertEqual(len(cases),4)
        self.assertEqual(cases[0],real)
        self.assertTrue(all(c["expected_ssr"] is None for c in cases[1:]))
        self.assertEqual(len({c["id"] for c in cases}),4)
        self.assertEqual({c["chart_key"] for c in cases},{"X1"})

    def test_osu_cached_shared_file_order(self):
        header="osu file format v14\n[General]\nMode:3\n[Difficulty]\nCircleSize:4\n[TimingPoints]\n"
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);first=root/"a.osu";chart=root/"B.osu"
            first.write_text(header+"0,500,4,2,0,100,1,0\n[HitObjects]\n64,192,1000,1,0\n")
            chart.write_text(header+"0,250,4,2,0,100,1,0\n[HitObjects]\n64,192,1000,1,0\n192,192,1250,1,0\n")
            self.assertEqual(normalize(chart,None,emulate_cache=True)["raw_rows"],[[0,1,1.],[24,2,1.25]])
            with self.assertRaises(NotImplementedError):normalize(chart,None)
            (root/"mixed.sm").write_text("")
            with self.assertRaises(NotImplementedError):normalize(chart,None,emulate_cache=True)

    def test_shared_geometry_export_and_baseline(self):
        from scripts.native_mina_export import parse_export
        from scripts.native_mina_normalizer_audit import baseline_check
        filename="a.sm".encode().hex()
        score="S\t"+"\t".join(["1"]*8)
        raw="MINA527\tt\nC\ta\tX1\t"+filename+"\nR\t0\t1\t0\n"+score+"\nC\tb\tX1\t"+filename+"\nG\ta\n"+score+"\nEND\t2"
        out=parse_export(raw,"t")
        self.assertIs(out["a"]["raw"],out["b"]["raw"])
        with self.assertRaises(ValueError):parse_export(raw.replace("G\ta","G\tz"),"t")
        with self.assertRaises(ValueError):parse_export(raw.replace("C\tb\tX1","C\tb\tX2"),"t")
        case={"id":"a","status":"compared","chart_key":"X1","rate":1.,"goal":.93,"format":"sm",
              "geometry":{"absolute_times_exact":True},"serialized_rows_exact":True,
              "live_vs_offline":{"max_abs_error":0}}
        base={"token":"t","engine_sha256":"h","osu_lifts":False,"rows":[case]}
        self.assertTrue(baseline_check(base,base)["passed"])
        self.assertEqual(baseline_check(dict(base,rows=[]),base)["regressions"],["a"])

    def test_osu_timing_clamps_and_overwrites_before_validation(self):
        from scripts.native_mina_normalizer import osu_effective_bpms,osu_bpm_timing
        self.assertEqual(osu_effective_bpms({"TimingPoints":["-100,-50","-50,500","0,-50"]}),((0,60.),))
        self.assertEqual(osu_effective_bpms({"TimingPoints":["-100,500","-50,250","0,500"]}),((0,120.),))
        self.assertEqual(osu_effective_bpms({"TimingPoints":["-100,500","-100,250","0,400"]}),((0,150.),))
        with self.assertRaises(NotImplementedError):
            osu_effective_bpms({"TimingPoints":["0,500","1000,500","1000,-50"]})
        with self.assertRaises(NotImplementedError):
            osu_effective_bpms({"TimingPoints":["0,-50"]})
        self.assertEqual(osu_bpm_timing({"TimingPoints":["0,500","1000,250","1001,500"]}).bps,{0:2.})
        self.assertEqual(osu_bpm_timing({"TimingPoints":["0,500","1000,250","1001,300"]}).bps,{0:2.,96:div(200.,60.)})

    def test_osu_ignores_other_objects_and_nonowner_timing(self):
        header="osu file format v14\n[General]\nMode:3\n[Difficulty]\nCircleSize:4\n[TimingPoints]\n"
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);first=root/"a.osu";chart=root/"b.osu"
            first.write_text(header+"0,500\n[HitObjects]\n64,192,1000,1,0\n")
            chart.write_text(header+"0,-50\n[HitObjects]\n64,192,500,2,0\n64,192,1000,1,0\n192,192,1250,1,0\n")
            self.assertEqual(normalize(chart,None,emulate_cache=True)["raw_rows"],[[0,1,1.],[24,2,1.25]])
            with self.assertRaises(NotImplementedError):normalize(chart,None)

    def test_alias_diagnostics_do_not_relax_identity(self):
        from scripts.native_mina_normalizer_audit import diagnose_identity,verify_reference_identity
        from scripts.native_mina_export import digest
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/"a.sm";alias=root/"b.sm"
            raw=b"#BPMS:0=120;#NOTES:dance-single::Hard:5:0,0,0,0,0:\n1000\n0100\n0010\n0001\n;"
            source.write_bytes(raw);alias.write_bytes(raw)
            class Resolver:
                def source(self,p):return root/p
            sha=digest(raw)
            c={"source":"a.sm","chart_key":"X1","source_sha256":sha,"variant_key":"V1:"+sha+":0"}
            e={"filename":"b.sm","key":"X1","raw":[(0,1,0.),(48,2,.5),(96,4,1.),(144,8,1.5)]}
            result=diagnose_identity(c,e,Resolver(),emulate_cache=True)
            self.assertEqual(result["classification"],"byte_identical_alias")
            self.assertTrue(result["geometry"]["absolute_times_exact"])
            self.assertTrue(result["serialized_rows_exact"])
            with self.assertRaisesRegex(ValueError,"Native filename mismatch"):
                verify_reference_identity(c,e,Resolver())
            alias.write_bytes(raw+b"\n")
            self.assertEqual(diagnose_identity(c,e,Resolver())["classification"],"different_source_bytes")

    def test_source_feature_inventory_and_preference(self):
        from scripts.native_mina_normalizer import source_features
        from scripts.native_mina_export import parse_export
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);sm=root/"a.sm";osu=root/"a.osu"
            sm.write_text("#BPMS:0=120,1=-120,2=10000000;#STOPS:4=-1;")
            self.assertEqual(source_features(sm),["sm_fast_bpm","sm_negative_bpm","sm_negative_stop"])
            osu.write_text("[HitObjects]\n64,192,1000,128,0,1500:0:0:0:0:\n64,192,1250,128,0,1750:0:0:0:0:\n64,192,1750,128,0,2000:0:0:0:0:\n")
            self.assertEqual(source_features(osu),["osu_holds","osu_overlapping_holds","osu_touching_holds"])
        metadata={}
        raw="MINA527\tt\nP\tLiftsOnOsuHolds\t1\nEND\t0"
        self.assertEqual(parse_export(raw,"t",metadata=metadata),{})
        self.assertEqual(metadata,{"osu_lifts":True})
        with self.assertRaises(ValueError):parse_export(raw.replace("\t1\n","\t2\n"),"t")

    def test_variant_diagnostics_independent_sources(self):
        from scripts.native_mina_normalizer import source_ordinals
        from scripts.native_mina_normalizer_audit import diagnose_variants
        from scripts.native_mina_export import digest
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/"a.sm";native=root/"b.sm"
            head="#BPMS:0=120;"
            block="#NOTES:dance-single::Hard:5:0,0,0,0,0:\n1000\n0100\n0010\n0001\n;"
            different=block.replace("1000","0001")
            source.write_text(head+block)
            native.write_text(head+different+block)
            class Resolver:
                def source(self,p):return root/p
            sha=digest(source.read_bytes())
            case={"source":"a.sm","chart_key":"X1","source_sha256":sha,"variant_key":"V1:"+sha+":0"}
            ref={"filename":"b.sm","key":"X1","raw":[(0,1,0.),(48,2,.5),(96,4,1.),(144,8,1.5)]}
            self.assertEqual(source_ordinals(native),[0,1])
            result=diagnose_variants(case,ref,Resolver(),emulate_cache=True)
            self.assertEqual(result["exact_native_ordinals"],[1])
            self.assertTrue(result["unique_native_geometry_match"])
            self.assertTrue(result["manifest_variant"]["serialized_rows_exact"])
            self.assertFalse(result["identity_promoted"])
            native.write_text(head+block+block)
            self.assertFalse(diagnose_variants(case,ref,Resolver())["unique_native_geometry_match"])

    def test_candidate_acceptance_is_not_full_inventory_parity(self):
        from scripts.native_mina_normalizer_audit import candidate_acceptance
        ok={"id":"a","status":"compared","chart_key":"X1","rate":1.,"goal":.93,"format":"sm",
            "geometry":{"absolute_times_exact":True},"serialized_rows_exact":True,
            "live_vs_offline":{"max_abs_error":0}}
        unsupported={"id":"b","status":"unsupported","chart_key":"X2","rate":1.,"goal":.93,"format":"osu"}
        base={"token":"t","engine_sha256":"h","osu_lifts":False,"timing_source":"emulated_cache",
              "all_comparable_exact":True,"passed":False,"rows":[ok,unsupported]}
        self.assertTrue(candidate_acceptance(base,base)["passed"])
        self.assertFalse(base["passed"])
        self.assertFalse(candidate_acceptance(dict(base,rows=[ok]),base)["passed"])
        self.assertFalse(candidate_acceptance(dict(base,rows=[ok,dict(unsupported,status="error")]),base)["passed"])
        self.assertFalse(candidate_acceptance(dict(base,all_comparable_exact=False),base)["passed"])
        self.assertFalse(candidate_acceptance(dict(base,timing_source="native_cache"),base)["passed"])
