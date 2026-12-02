import gzip
import sqlite3
import tempfile
import unittest
from pathlib import Path

from tracker.profile import read_profile
from tracker.charts import build_index, resolve_chart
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
        with sqlite3.connect(self.cache) as db:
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

    def test_original_osu_od(self):
        (self.root / "song.osu").write_text(
            "osu file format v14\n[General]\nMode:3\n[Difficulty]\n"
            "CircleSize:4\nOverallDifficulty:8.3\n[HitObjects]\n"
            "64,192,1000,1,0,0:0:0:0:\n")
        with sqlite3.connect(self.cache) as db:
            db.execute("UPDATE steps SET STEPFILENAME='song.osu'")
        status, chart, issues = resolve_chart(build_index(self.root), "Xexample")
        self.assertEqual(status, "matched_cache", issues)
        self.assertEqual(chart["original_od"], 8.3)
        self.assertEqual(chart["notes"], [(0, 1000, None)])


if __name__ == "__main__":
    unittest.main()
