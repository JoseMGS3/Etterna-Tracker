from contextlib import closing
import gzip
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from tracker.profile import read_profile
from tracker.charts import build_index, resolve_chart, resolve_path, offset_equivalence
from tracker.__main__ import import_profile

XML = """<Stats><PlayerScores><Chart Key="Xexample" Song="Test">
<ScoresAt Rate="1.250"><Score Key="S1"><WifeScore>0.99</WifeScore>
<SSRNormPercent>0.98</SSRNormPercent><wv>3</wv><EtternaValid>1</EtternaValid>
<TapNoteScores><W1>4</W1></TapNoteScores></Score></ScoresAt>
</Chart><ChartScores Key="Xmissing"><ScoresAt Rate="1.000"><Score Key="S2"/>
</ScoresAt></ChartScores></PlayerScores></Stats>"""
SM = """#TITLE:Test;
#BPMS:0=120;
#OFFSET:0;
#NOTES:dance-single::Hard:5:0,0,0,0,0:
1000
0200
0300
0001
;
"""


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.profile = self.root / "Etterna.xml"
        self.profile.write_text(XML)
        self.sm = self.root / "song.sm"
        self.sm.write_text(SM)
        (self.root / "Cache").mkdir()
        self.cache = self.root / "Cache" / "cache.db"
        with closing(sqlite3.connect(self.cache)) as db, db:
            db.executescript("""CREATE TABLE songs(ID INTEGER, TITLE TEXT, ARTIST TEXT);
            CREATE TABLE steps(CHARTKEY TEXT, STEPFILENAME TEXT, CHARTNAME TEXT,
              DESCRIPTION TEXT, DIFFICULTY INTEGER, METER INTEGER,
              SONGID INTEGER, STEPSTYPE TEXT);
            INSERT INTO songs VALUES(1,'Test','Artist');
            INSERT INTO steps VALUES('Xexample','song.sm','','',3,5,1,'dance-single');""")

    def test_xml_and_gzip(self):
        compressed = self.root / "Etterna.xml.gz"
        with gzip.open(compressed, "wt") as f:
            f.write(XML)
        a, issues = read_profile(self.profile)
        b, _ = read_profile(compressed)
        self.assertEqual(a, b)
        self.assertEqual(issues, [])
        self.assertEqual(a[0].rate, 1.25)
        self.assertEqual(a[0].ssr_norm_percent, 0.98)
        self.assertEqual(a[0].tap_scores, {"W1": 4})
        self.assertIsNone(a[1].ssr_norm_percent)

    def test_invalid_xml_characters(self):
        raw = XML.encode("utf-8").replace(b'Song="Test"', b'Song="T\x01est\xff"')
        self.profile.write_bytes(raw)
        scores, issues = read_profile(self.profile)
        self.assertEqual(len(scores), 2)
        self.assertEqual(scores[0].song, "T\ufffdest\ufffd")
        self.assertEqual(scores[0].ssr_norm_percent, 0.98)
        self.assertEqual(self.profile.read_bytes(), raw)
        self.assertIn("replaced 2 illegal character(s)", issues[0])
        self.assertIn("1 invalid UTF-8 byte(s)", issues[0])

    def test_invalid_xml_gzip(self):
        raw = XML.encode("utf-8").replace(b'Song="Test"', b'Song="T\x0best"')
        path = self.root / "compressed.xml"
        path.write_bytes(gzip.compress(raw))
        scores, issues = read_profile(path)
        self.assertEqual(scores[0].song, "T\ufffdest")
        self.assertEqual(len(issues), 1)
        self.assertEqual(gzip.decompress(path.read_bytes()), raw)

    def test_structural_error_is_not_silently_repaired(self):
        self.profile.write_text(XML.replace("</PlayerScores>", "</Wrong>"))
        with self.assertRaisesRegex(ValueError, "structural recovery not attempted"):
            read_profile(self.profile)

    def test_invalid_key_is_not_guessed(self):
        self.profile.write_bytes(XML.encode().replace(b'Key="S1"', b'Key="S\x011"'))
        scores, issues = read_profile(self.profile)
        self.assertEqual([s.score_key for s in scores], ["S2"])
        self.assertTrue(any("damaged" in s for s in issues))

    def test_valid_utf8_is_preserved(self):
        self.profile.write_bytes(XML.replace('Song="Test"', 'Song="曲 é"').encode("utf-8"))
        scores, issues = read_profile(self.profile)
        self.assertEqual(scores[0].song, "曲 é")
        self.assertEqual(issues, [])

    def test_virtual_song_paths(self):
        path = self.root / "Songs" / "Pack" / "Song" / "chart.sm"
        path.parent.mkdir(parents=True)
        path.write_text(SM)
        for cached_path in ("/Songs/Pack/Song/chart.sm",
                            r"\Songs\Pack\Song\chart.sm",
                            "Songs/Pack/Song/chart.sm"):
            with self.subTest(path=cached_path):
                with closing(sqlite3.connect(self.cache)) as db, db:
                    db.execute("UPDATE steps SET STEPFILENAME=?", (cached_path,))
                status, chart, issues = resolve_chart(build_index(self.root), "Xexample")
                self.assertEqual(status, "matched_cache", issues)
                self.assertEqual(Path(chart["path"]), path.resolve())
        self.assertEqual(resolve_path(self.root, str(path.resolve())), path.resolve())

    def test_sm_native_metadata(self):
        for desc, difficulty, meter, cached_diff, cached_meter in [
            ("Mapper", "Hard", "5", 3, 5),
            ("Mapper", "Heavy", "5", 3, 5),
            ("Mapper", "Oni", "5", 4, 5),
            ("SMANIAC", "Hard", "5", 4, 5),
            ("Mapper", "Hard", "0", 3, 1),
            ("Mapper", "Hard", "", 3, 1),
            ("Mapper", "unknown", "5", 2, 5),
        ]:
            with self.subTest(desc=desc, difficulty=difficulty, meter=meter):
                self.sm.write_text(SM.replace("dance-single::Hard:5:",
                                             f"dance-single:{desc}:{difficulty}:{meter}:"))
                with closing(sqlite3.connect(self.cache)) as db, db:
                    db.execute("UPDATE steps SET CHARTNAME=?, DESCRIPTION=?, DIFFICULTY=?, METER=?",
                               (desc, desc, cached_diff, cached_meter))
                status, chart, issues = resolve_chart(build_index(self.root), "Xexample")
                self.assertEqual(status, "matched_cache", issues)
                self.assertEqual(chart["chart_index"], 0)

    def test_sm_wrong_description_still_rejected(self):
        self.sm.write_text(SM.replace("dance-single::", "dance-single:Mapper:"))
        with closing(sqlite3.connect(self.cache)) as db, db:
            db.execute("UPDATE steps SET CHARTNAME='Other', DESCRIPTION='Other'")
        status, _, issues = resolve_chart(build_index(self.root), "Xexample")
        self.assertEqual(status, "unresolved")
        self.assertIn("file candidates=", issues[0])

    def test_offset_equivalence_all_heads_and_tails(self):
        a = {"original_od": None, "notes": [(0, 100, None), (1, 100, 300),
                                             (2, 400, None), (3, 700, None)]}
        b = {"original_od": None, "notes": [(1, 108, 309), (0, 109, None),
                                             (2, 408, None), (3, 710, None)]}
        self.assertEqual(offset_equivalence(a, b), (8, 10))
        self.assertIsNone(offset_equivalence(a, {**b, "original_od": 8.5}))
        self.assertEqual(offset_equivalence(a, {**b, "original_od": 8.5},
                                            compare_od=False), (8, 10))
        altered = dict(b, notes=[(1, 108, 320), *b["notes"][1:]])
        self.assertIsNone(offset_equivalence(a, altered))
        altered = dict(b, notes=[*b["notes"][:2], (3, 408, None), b["notes"][3]])
        self.assertIsNone(offset_equivalence(a, altered))
        altered = dict(b, notes=[*b["notes"][:2], (2, 450, None), b["notes"][3]])
        self.assertIsNone(offset_equivalence(a, altered))
        self.assertIsNone(offset_equivalence(a, dict(b, notes=b["notes"][:-1])))

    def test_resolve_shifted_duplicate(self):
        second = self.root / "shifted.sm"
        second.write_text(SM.replace("#OFFSET:0;", "#OFFSET:-0.008;"))
        with closing(sqlite3.connect(self.cache)) as db, db:
            db.execute("INSERT INTO steps VALUES('Xexample','shifted.sm','','',3,5,1,'dance-single')")
        report = import_profile(self.root, self.profile)
        self.assertEqual(report["scores"][0]["chart_status"], "matched_offset")
        self.assertTrue(report["scores"][0]["chart_source_ambiguous"])
        chart = report["charts"]["Xexample"]
        self.assertEqual(len(chart["variants"]), 2)
        self.assertTrue(any(v["offset_range_ms"] in ([8, 8], [-8, -8])
                            for v in chart["variants"]))
        self.assertEqual(report["summary"]["matched_4k_charts"], 1)

    def test_resolve_equivalent_osu_and_sm_keeps_od_unresolved(self):
        second = self.root / "copy.osu"
        second.write_text(
            "osu file format v14\n[General]\nMode:3\n[Difficulty]\n"
            "CircleSize:4\nOverallDifficulty:8.5\n[HitObjects]\n"
            "64,192,100,1,0,0:0:0:0:\n"
            "192,192,600,128,0,1100:0:0:0:0:\n"
            "448,192,1600,1,0,0:0:0:0:\n")
        with closing(sqlite3.connect(self.cache)) as db, db:
            db.execute("INSERT INTO steps VALUES('Xexample','copy.osu','','',3,5,1,'dance-single')")
        report = import_profile(self.root, self.profile)
        self.assertEqual(report["scores"][0]["chart_status"], "matched_geometry")
        self.assertTrue(report["scores"][0]["chart_od_ambiguous"])
        chart = report["charts"]["Xexample"]
        self.assertIsNone(chart["reference_od"])
        self.assertIsNone(chart["original_od"])
        self.assertTrue(chart["od_ambiguous"])
        self.assertEqual({v["original_od"] for v in chart["variants"]}, {None, 8.5})
        self.assertIn("native SSR only", report["chart_issues"]["Xexample"][0])
        self.assertEqual(report["summary"]["matched_4k_charts"], 1)
        # Differing OD must not mask a genuine change of note geometry.
        second.write_text(second.read_text().replace("448,192,1600", "320,192,1600"))
        status, chart, issues = resolve_chart(build_index(self.root), "Xexample")
        self.assertEqual(status, "ambiguous")
        self.assertIsNone(chart)
        self.assertIn("relative note timing or hold structure differs", issues)
        self.assertIn("different OD policies or original OD values", issues)

    def test_resolve_duplicate_different_structure(self):
        second = self.root / "different.sm"
        second.write_text(SM.replace("0001", "0010"))
        with closing(sqlite3.connect(self.cache)) as db, db:
            db.execute("INSERT INTO steps VALUES('Xexample','different.sm','','',3,5,1,'dance-single')")
        status, chart, issues = resolve_chart(build_index(self.root), "Xexample")
        self.assertEqual(status, "ambiguous")
        self.assertIsNone(chart)
        self.assertIn("relative note timing or hold structure differs", issues)

    def test_matching_and_hold(self):
        status, chart, issues = resolve_chart(build_index(self.root), "Xexample")
        self.assertEqual(status, "matched_cache", issues)
        self.assertEqual(chart["notes"], [(0, 0, None), (1, 500, 1000), (3, 1500, None)])
        self.assertIsNone(chart["reference_od"])
        self.assertEqual(chart["chart_index"], 0)

    def test_import_keeps_unresolved(self):
        report = import_profile(self.root, self.profile)
        self.assertEqual(report["summary"]["statuses"], {"matched_cache": 1, "missing_chart": 1})
        self.assertEqual(len(report["scores"]), 2)

    def test_ambiguous(self):
        self.sm.write_text(SM + SM)
        status, _, _ = resolve_chart(build_index(self.root), "Xexample")
        self.assertEqual(status, "unresolved")

    def test_cache_invalid_title_and_artist(self):
        with closing(sqlite3.connect(self.cache)) as db, db:
            db.execute("UPDATE songs SET TITLE=CAST(? AS TEXT), ARTIST=CAST(? AS TEXT)",
                       (b"164 - \xff\xfe remix", b"Artist \x80"))
        report = import_profile(self.root, self.profile)
        chart = report["charts"]["Xexample"]
        self.assertEqual(chart["title"], "164 - \ufffd\ufffd remix")
        self.assertEqual(chart["artist"], "Artist \ufffd")
        self.assertEqual(report["scores"][0]["chart_status"], "matched_cache")
        self.assertTrue(any("TITLE=1" in s and "ARTIST=1" in s for s in report["issues"]))
        json.dumps(report, ensure_ascii=False).encode("utf-8")
        with closing(sqlite3.connect(self.cache)) as db:
            self.assertEqual(db.execute("SELECT CAST(TITLE AS BLOB) FROM songs").fetchone()[0],
                             b"164 - \xff\xfe remix")

    def test_cache_valid_unicode(self):
        with closing(sqlite3.connect(self.cache)) as db, db:
            db.execute("UPDATE songs SET TITLE=?, ARTIST=?", ("曲 é", "日本語"))
        report = import_profile(self.root, self.profile)
        self.assertEqual(report["charts"]["Xexample"]["title"], "曲 é")
        self.assertEqual(report["charts"]["Xexample"]["artist"], "日本語")
        self.assertEqual(report["issues"], [])

    def test_cache_damaged_identifiers(self):
        with closing(sqlite3.connect(self.cache)) as db, db:
            db.execute("UPDATE steps SET STEPFILENAME=CAST(? AS TEXT)", (b"song\xff.sm",))
            db.execute("INSERT INTO steps VALUES(CAST(? AS TEXT),'song.sm','','',3,5,1,'dance-single')",
                       (b"X\xff",))
        report = import_profile(self.root, self.profile)
        self.assertEqual(report["scores"][0]["chart_status"], "unresolved")
        self.assertEqual(report["summary"]["indexed_keys"], 1)
        self.assertIn("STEPFILENAME", report["chart_issues"]["Xexample"][0])
        self.assertTrue(any("CHARTKEY=1" in s for s in report["issues"]))
        json.dumps(report, ensure_ascii=False).encode("utf-8")

    def test_zero_duration_osu_holds_preserve_heads(self):
        path = self.root / "song.osu"
        original = (
            "osu file format v14\n[General]\nMode:3\n[Difficulty]\n"
            "CircleSize:4\nOverallDifficulty:8.5\n[HitObjects]\n"
            "64,0,19880,128,0,19880:1:0:0:0:\n"
            "448,0,19987,128,0,20095:1:0:0:0:\n"
            "192,0,20100,1,0,0:0:0:0:\n")
        path.write_text(original)
        with closing(sqlite3.connect(self.cache)) as db, db:
            db.execute("UPDATE steps SET STEPFILENAME='song.osu'")
        status, chart, issues = resolve_chart(build_index(self.root), "Xexample")
        self.assertEqual(status, "matched_cache", issues)
        self.assertEqual(chart["notes"], [(0, 19880, None), (3, 19987, 20095), (1, 20100, None)])
        self.assertEqual(chart["zero_duration_holds"], 1)
        self.assertEqual(chart["original_od"], 8.5)
        self.assertIn("Normalized 1 zero-duration hold(s) as taps", chart["warnings"])
        self.assertEqual(path.read_text(), original)

    def test_original_osu_od(self):
        (self.root / "song.osu").write_text(
            "osu file format v14\n[General]\nMode:3\n[Difficulty]\n"
            "CircleSize:4\nOverallDifficulty:8.3\n[HitObjects]\n"
            "64,192,1000,1,0,0:0:0:0:\n")
        with closing(sqlite3.connect(self.cache)) as db, db:
            db.execute("UPDATE steps SET STEPFILENAME='song.osu'")
        status, chart, issues = resolve_chart(build_index(self.root), "Xexample")
        self.assertEqual(status, "matched_cache", issues)
        self.assertEqual(chart["original_od"], 8.3)
        self.assertEqual(chart["notes"], [(0, 1000, None)])


if __name__ == "__main__":
    unittest.main()
