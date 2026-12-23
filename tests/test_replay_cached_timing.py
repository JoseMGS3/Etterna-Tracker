from contextlib import closing
import hashlib
import sqlite3
import struct
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from tracker.replay_cached_timing import (
    FloatRowClock,NativeForwardRowClock,prepare_native_float_geometry,cache_bpms,source_timing,prepare_cached_geometry,verify_cached_replay,
    extended_source_timing,normalize_cached_objects,segment_row,omit_combo_flagged_holds,precision_timing_matches)
from tracker.replay_events import InputHeader,InputTimeline,InputEvent,InputMarker

OSU="""osu file format v14
[General]
Mode:3
[Difficulty]
CircleSize:4
OverallDifficulty:8
[TimingPoints]
0,500,4,2,0,100,1,0
[HitObjects]
64,192,500,1,0,0:0:0:0:
192,192,1000,128,0,1500:0:0:0:0:
320,192,2000,1,0,0:0:0:0:
"""

class CachedTimingTests(unittest.TestCase):
    def test_float_rows_and_cache_serialization(self):
        bpm=cache_bpms("0.000=120.000,\r\n1.000=240.000")
        mapper=FloatRowClock(bpm)
        self.assertEqual([mapper.row(t,bpm) for t in (0,250,500,750,1000)],
                         [0,24,48,96,144])
        for bad in ("0.00=120.000","0.000=0.000","0.000=120.000,0.000=130.000",
                    "0.000=120.000,0.010=150.000","1.000=120.000"):
            with self.assertRaises(ValueError):
                cache_bpms(bad)
        with self.assertRaises(ValueError):
            source_timing(OSU,{0:121.0})

    def test_float_segment_placement(self):
        from tracker.replay_osu_clock import ms_to_row
        self.assertEqual(ms_to_row(250188,{0:123.0}),24619)
        self.assertEqual(segment_row(250188,{0:123.0}),24618)

    def test_sibling_timing_requires_exact_unique_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"map.osu"
            path.write_text(OSU.replace("0,500,","0,600,"),encoding="utf-8")
            sibling=Path(tmp)/"sibling.osu"
            sibling.write_text(OSU,encoding="utf-8")
            original,policies,proof=extended_source_timing(
                path.read_text(),{0:120.0},path)
            self.assertEqual(original,{0:120.0})
            self.assertEqual(proof["timing_recovery"],"same_directory_song_timing_v1")
            self.assertEqual(proof["timing_sources"][0]["filename"],sibling.name)
            with self.assertRaises(ValueError):
                extended_source_timing(path.read_text(),{0:121.0},path)

    def test_combo_hold_candidate_does_not_modify_other_types(self):
        source=OSU.replace(",128,0,",",132,0,")
        normalized,count=normalize_cached_objects(source)
        self.assertEqual(count,1)
        self.assertEqual(normalized,OSU.rstrip())
        for kind in (2,8,129,140):
            bad=source.replace(",132,0,",f",{kind},0,")
            self.assertEqual(normalize_cached_objects(bad),(bad,0))

    def test_cache_source_blob_and_exact_replay(self):
        key="X"+hashlib.sha1(b"100012002001200010120").hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/"Songs"/"pack"/"map.osu"
            path.parent.mkdir(parents=True)
            path.write_bytes(OSU.encode())
            chart={"chart_key":key,"path":str(path),"format":"osu","original_od":8,
                   "notes":[[0,500,None],[1,1000,1500],[2,2000,None]],
                   "file_sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
            cache=root/"Cache"/"cache.db"
            cache.parent.mkdir()
            with closing(sqlite3.connect(cache)) as db, db:
                db.executescript("""CREATE TABLE dbinfo(VERSION INTEGER);
                   INSERT INTO dbinfo VALUES(248);
                   CREATE TABLE songs(id INTEGER, offset REAL, bpms TEXT,
                         stops TEXT, delays TEXT, warps TEXT, fakes TEXT);
                   INSERT INTO songs VALUES(1,-0.5,'0.000=120.000','','','','');
                   CREATE TABLE steps(id INTEGER, stepfilename TEXT, timingdataid INTEGER,
                         serializednotedata BLOB, songid INTEGER, chartkey TEXT);""")
                blob=struct.pack("<IfIfIf",1,0.,2,.5,4,1.5)
                db.execute("INSERT INTO steps VALUES(1,?,NULL,?,1,?)",
                           ("/Songs/pack/map.osu",blob,key))
            native,nproof=prepare_native_float_geometry(root,chart)
            self.assertEqual(native.notes,[(0,500,None),(1,1000,1500),(2,2000,None)])
            self.assertEqual(native.holds,{(1,48):96})
            self.assertEqual(native.anchors,{(0,0):.5,(1,48):1.,(2,144):2.})
            self.assertEqual(nproof["native_forward_policy"],"osu_native_forward_float32_diagnostic_v1")
            self.assertEqual(nproof["verified_endpoints"],4)
            self.assertEqual(nproof["serialized_max_delta_ms"],0.)
            geo,proof=prepare_cached_geometry(root,chart)
            self.assertEqual(geo.notes,[(0,500,None),(1,1000,1500),(2,2000,None)])
            self.assertEqual(geo.holds,{(1,48):96})
            self.assertEqual(proof["cache_step_id"],1)
            self.assertEqual(proof["verified_endpoints"],4)
            self.assertEqual(proof["serialized_heads"],3)
            self.assertFalse(proof["native_lifts"])
            header=InputHeader(key,"S",1,-.5,0,"nomods",0,3)
            events=(InputEvent(0,True,.5,0,0,1,3),
                    InputEvent(0,False,.55,-1,0,9,3),
                    InputEvent(1,True,1.,48,0,2,0),
                    InputEvent(1,False,1.5,-1,0,9,3))
            timeline=InputTimeline(header,events,(InputMarker("miss",144,2,1,3),))
            clock,audit=verify_cached_replay(timeline,geo,proof)
            self.assertEqual(clock["global_corrected_max_abs_ms"],0)
            self.assertEqual(audit["inventory"]["source_heads"],3)
            # A flagged LN must satisfy the same native ChartKey, blob and
            # full replay proof; changing the flag is not sufficient.
            path.write_bytes(OSU.replace(",128,0,",",132,0,").encode())
            chart["file_sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
            flagged,flagged_proof=prepare_cached_geometry(root,chart)
            self.assertEqual(flagged,geo)
            self.assertEqual(flagged_proof["combo_flagged_hold_candidates"],1)
            verify_cached_replay(timeline,flagged,flagged_proof)
            with self.assertRaises(ValueError):
                verify_cached_replay(replace(timeline,markers=()),flagged,flagged_proof)
            # A native cache may instead omit a type-132 object entirely.
            # The imported endpoint inventory must account for precisely that LN.
            extra="448,192,750,132,0,900:0:0:0:0:\n"
            path.write_bytes((OSU+extra).encode())
            chart["file_sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
            chart["notes"].append([3,750,900])
            omitted,omitted_proof=prepare_cached_geometry(root,chart)
            self.assertEqual(omitted,geo)
            self.assertEqual(omitted_proof["object_recovery"],"osu_type132_native_omission_v1")
            self.assertEqual(omitted_proof["omitted_type132_endpoints"],[[3,750,900]])
            self.assertEqual(omitted_proof["imported_source_heads"],4)
            from tracker.desktop_dan_plot import plot_geometry
            # Both an older desktop snapshot and a new policy-pinned one
            # reconstruct precisely the same independently proven native notes.
            for play in ({},{"geometry_policy":"osu_cached_timing_float32_v1",
                              "cached_osu_source_rows":False}):
                recovered=plot_geometry(root,chart,timeline,play)
                self.assertEqual(recovered,omitted)
                with self.assertRaises(ValueError):
                    plot_geometry(root,chart,replace(timeline,markers=()),play)
            with self.assertRaises(ValueError):
                plot_geometry(root,chart,timeline,{},mirror=True)
            verify_cached_replay(timeline,omitted,omitted_proof)
            with self.assertRaises(ValueError):
                verify_cached_replay(replace(timeline,markers=timeline.markers+(
                    InputMarker("miss",24,3,2,3),)),omitted,omitted_proof)
            chart["notes"].pop()
            with self.assertRaises(ValueError):
                prepare_cached_geometry(root,chart)
            chart["notes"].append([3,750,900])
            with closing(sqlite3.connect(cache)) as db, db:
                db.execute("UPDATE steps SET SERIALIZEDNOTEDATA=?",
                           (struct.pack("<IfIfIfIf",1,0.,8,.25,2,.5,4,1.5),))
            with self.assertRaises(ValueError):
                prepare_cached_geometry(root,chart)
            with closing(sqlite3.connect(cache)) as db, db:
                db.execute("UPDATE steps SET SERIALIZEDNOTEDATA=?",(blob,))
            chart["notes"].pop()
            # Prove shared song timing while retaining this source's own notes.
            path.write_bytes(OSU.replace("0,500,","0,600,").encode())
            chart["file_sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
            sibling=path.with_name("sibling.osu")
            sibling.write_bytes(OSU.encode())
            shared,shared_proof=prepare_cached_geometry(root,chart)
            self.assertEqual(shared,geo)
            self.assertEqual(shared_proof["timing_recovery"],"same_directory_song_timing_v1")
            verify_cached_replay(timeline,shared,shared_proof)
            sibling.unlink()
            path.write_bytes(OSU.encode())
            chart["file_sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
            for bad in (replace(timeline,markers=()),
                        replace(timeline,header=replace(header,song_offset=-.51)),
                        replace(timeline,markers=(InputMarker("miss",145,2,1,3),))):
                with self.assertRaises(ValueError):
                    verify_cached_replay(bad,geo,proof)
            with closing(sqlite3.connect(cache)) as db, db:
                db.execute("UPDATE steps SET SERIALIZEDNOTEDATA=?",
                           (struct.pack("<IfIfIf",1,0.,2,.5,8,1.5),))
            with self.assertRaisesRegex(ValueError,"serialized note mask"):
                prepare_cached_geometry(root,chart)
            with self.assertRaisesRegex(ValueError,"serialized note mask"):
                prepare_native_float_geometry(root,chart)
            with closing(sqlite3.connect(cache)) as db, db:
                db.execute("UPDATE steps SET SERIALIZEDNOTEDATA=?",(blob,))
                db.execute("UPDATE songs SET BPMS='0.000=121.000'")
            with self.assertRaisesRegex(ValueError,"corroborated"):
                prepare_cached_geometry(root,chart)

    def test_precision_recovery_keeps_native_chord_and_rejects_wrong_blob(self):
        # A 0.000244 BPM serialization loss separates two notes that native
        # float32 puts in the same row, changing both key and row count.
        source=OSU.split("[HitObjects]")[0].replace("0,500,","0,499.999,")
        source+="[HitObjects]\n64,192,500,1,0,0:0:0:0:\n"
        source+="192,192,100505,1,0,0:0:0:0:\n320,192,100506,1,0,0:0:0:0:\n"
        key="X"+hashlib.sha1(b"10001200110120").hexdigest()
        cached={0:120.0}
        matches=precision_timing_matches(source,cached)
        self.assertEqual(len(matches),1)
        bpm=dict(next(iter(matches)))[0]
        self.assertGreater(bpm,120)
        self.assertFalse(precision_timing_matches(source,{0:120.001}))
        self.assertEqual(FloatRowClock({0:bpm}).row(100005,{0:bpm}),9601)
        self.assertEqual(FloatRowClock(cached).row(100005,cached),9600)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/"Songs"/"pack"/"map.osu"
            path.parent.mkdir(parents=True)
            path.write_bytes(source.encode())
            chart={"chart_key":key,"path":str(path),"format":"osu","original_od":8,
                   "notes":[[0,500,None],[1,100505,None],[2,100506,None]],
                   "file_sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
            cache=root/"Cache"/"cache.db"
            cache.parent.mkdir()
            with closing(sqlite3.connect(cache)) as db, db:
                db.executescript("""CREATE TABLE dbinfo(VERSION INTEGER);
                   INSERT INTO dbinfo VALUES(248);
                   CREATE TABLE songs(id INTEGER, offset REAL, bpms TEXT,
                         stops TEXT, delays TEXT, warps TEXT, fakes TEXT);
                   INSERT INTO songs VALUES(1,-0.5,'0.000=120.000','','','','');
                   CREATE TABLE steps(id INTEGER, stepfilename TEXT, timingdataid INTEGER,
                         serializednotedata BLOB, songid INTEGER, chartkey TEXT);""")
                blob=struct.pack("<IfIf",1,0.,6,9601*60/(48*bpm))
                db.execute("INSERT INTO steps VALUES(1,?,NULL,?,1,?)",
                           ("/Songs/pack/map.osu",blob,key))
            geo,proof=prepare_cached_geometry(root,chart)
            self.assertEqual(proof["precision_recovery"],"osu_cache_source_precision_v1")
            self.assertEqual(proof["serialized_rows"],2)
            self.assertEqual(set(geo.anchors),{(0,0),(1,9601),(2,9601)})
            self.assertLess(proof["serialized_rounded_clock_max_delta_ms"],1)
            with closing(sqlite3.connect(cache)) as db, db:
                db.execute("UPDATE steps SET SERIALIZEDNOTEDATA=?",
                           (struct.pack("<IfIf",1,0.,5,9601*60/(48*bpm)),))
            with self.assertRaises(ValueError):
                prepare_cached_geometry(root,chart)

    def test_precision_sequence_uses_native_segment_positions(self):
        source=OSU.replace("0,500,4,2,0,100,1,0",
            "0,500,4,2,0,100,1,0\n1000,250,4,2,0,100,1,0")
        matches=precision_timing_matches(source,{0:120.0,97:240.0})
        self.assertEqual(len(matches),1)
        pairs,proof=next(iter(matches.items()))
        self.assertEqual(dict(pairs),{0:120.0,97:240.0})
        self.assertEqual(proof[0]["segment_rows_differ"],1)
        self.assertFalse(precision_timing_matches(source,{0:120.0,97:241.0}))

    def test_distinct_source_and_rounded_rows_need_separate_replay_proof(self):
        source=OSU.split("[HitObjects]")[0].replace("0,500,","0,499.999,")
        source+="[HitObjects]\n64,192,500,1,0,0:0:0:0:\n"
        source+="192,192,100505,1,0,0:0:0:0:\n"
        key="X"+hashlib.sha1(b"10001200100120").hexdigest()
        bpm=dict(next(iter(precision_timing_matches(source,{0:120.0}))))[0]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/"Songs"/"pack"/"map.osu"
            path.parent.mkdir(parents=True)
            path.write_bytes(source.encode())
            chart={"chart_key":key,"path":str(path),"format":"osu","original_od":8,
                   "notes":[[0,500,None],[1,100505,None]],
                   "file_sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
            cache=root/"Cache"/"cache.db"
            cache.parent.mkdir()
            with closing(sqlite3.connect(cache)) as db, db:
                db.executescript("""CREATE TABLE dbinfo(VERSION INTEGER);
                   INSERT INTO dbinfo VALUES(248);
                   CREATE TABLE songs(id INTEGER, offset REAL, bpms TEXT,
                         stops TEXT, delays TEXT, warps TEXT, fakes TEXT);
                   INSERT INTO songs VALUES(1,-0.5,'0.000=120.000','','','','');
                   CREATE TABLE steps(id INTEGER, stepfilename TEXT, timingdataid INTEGER,
                         serializednotedata BLOB, songid INTEGER, chartkey TEXT);""")
                blob=struct.pack("<IfIf",1,0.,2,9601*60/(48*bpm))
                db.execute("INSERT INTO steps VALUES(1,?,NULL,?,1,?)",
                           ("/Songs/pack/map.osu",blob,key))
            rounded,rproof=prepare_cached_geometry(root,chart)
            original,oproof=prepare_cached_geometry(root,chart,source_rows=True)
            self.assertEqual(set(rounded.anchors),{(0,0),(1,9600)})
            self.assertEqual(set(original.anchors),{(0,0),(1,9601)})
            self.assertEqual(rproof["source_playback_head_row_difference"],1)
            self.assertEqual(oproof["row_clock_recovery"],"osu_cache_source_rows_source_clock_v1")
            self.assertEqual(oproof["float_error_bound_rows"],0.125)
            header=InputHeader(key,"S",1,-.5,0,"nomods",0,3)
            def timeline(geo,row):
                return InputTimeline(header,(
                    InputEvent(0,True,.5,0,0,1,3),
                    InputEvent(0,False,.6,-1,0,9,3),
                    InputEvent(1,True,geo.anchors[1,row],row,0,1,3)),())
            old=timeline(rounded,9600)
            new=timeline(original,9601)
            verify_cached_replay(old,rounded,rproof)
            verify_cached_replay(new,original,oproof)
            with self.assertRaisesRegex(ValueError,"press reference differs"):
                verify_cached_replay(new,rounded,rproof)
            with self.assertRaisesRegex(ValueError,"press reference differs"):
                verify_cached_replay(old,original,oproof)
            with closing(sqlite3.connect(cache)) as db, db:
                db.execute("UPDATE steps SET SERIALIZEDNOTEDATA=?",
                           (struct.pack("<IfIf",1,0.,4,9601*60/(48*bpm)),))
            with self.assertRaises(ValueError):
                prepare_cached_geometry(root,chart,source_rows=True)


    def test_native_forward_clock_is_independent_of_input_data(self):
        # Changing tempo accumulates float32 rounding, unlike an exact
        # mathematical sum. The same model must validate inverse rows.
        bpms={i*12:123.456 if i%2==0 else 234.567 for i in range(2000)}
        clock=NativeForwardRowClock(bpms,-.5)
        for row in (0,12,24,48,480,12000,23988,24000):
            ms=clock.relative_seconds(row)*1000
            self.assertEqual(clock.row(ms,bpms),row)
            self.assertAlmostEqual(clock.seconds(row/48),ms/1000+.5,places=5)
        self.assertNotEqual(clock.floats[-1],clock.exact[-1])
