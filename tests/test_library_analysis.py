import unittest
from pathlib import Path
from contextlib import closing
from tempfile import TemporaryDirectory
from tracker.desktop_library_analysis import options,plan,connect,DEFAULT

class LibraryTests(unittest.TestCase):
    def test_rate_specific_filter(self):
        raw=":".join(",".join([str(20+i)]*8) for i in range(14))
        c=options(dict(DEFAULT,min_msd=25,max_msd=26))
        targets,unknown=plan({"a":("a.sm",raw,"key","",""),"bad":("b.sm",None,"key","","")},c)
        self.assertEqual(targets,{"a":[120,125,130]})
        self.assertEqual(unknown,1)
    def test_benchmark_subset(self):
        raw=":".join(",".join(["27"]*8) for _ in range(14))
        rows={str(i):("x.sm",raw,"key","","") for i in range(30)}
        selected,_=plan(rows,options(dict(DEFAULT,sample_limit=12)))
        self.assertEqual(len(selected),12)
        self.assertTrue(all(len(v)==15 for v in selected.values()))
    def test_options(self):
        for invalid in ({"min_msd":40},{"min_rate":0},{"step":1},{"max_rate":151},{"min_rate":81},{"min_msd":float("nan")}):
            with self.assertRaises(ValueError):options(invalid)
    def test_separate_cache(self):
        with TemporaryDirectory() as temp:
            db=Path(temp)/"desktop.db"
            conn=connect(db)
            try:
                conn.execute("INSERT INTO results VALUES(?,?,?,?,?)",("id",100,"ns","sha","{}"));conn.commit()
            finally:conn.close()
            self.assertFalse(db.exists())
            conn=connect(db)
            try:self.assertEqual(conn.execute("SELECT count(*) FROM results").fetchone()[0],1)
            finally:conn.close()

    def test_query_only_policy_keeps_existing_cache(self):
        from tracker import desktop_library_analysis as la
        from tracker.desktop_charts import library_analysis_policy_digest,msd_bounds,within_msd
        source=Path(la.__file__)
        raw=source.read_bytes().replace(b"\r\n",b"\n")
        with TemporaryDirectory() as temp:
            p=Path(temp)/"analysis.py"
            p.write_bytes(raw)
            self.assertEqual(library_analysis_policy_digest(p),"5c9f54617f37a51bb86a49e4ed31fb8ba92df9389c4ae9af5ce777a4c40c6a78")
            p.write_bytes(raw.replace(b"\n",b"\r\n"))
            self.assertEqual(library_analysis_policy_digest(p),"2d1517fd3082743240961dae160d58efe52e7f004ed2b9583153f164d8634124")
            p.write_bytes(raw.replace(b"def chart_page(db,args):",b"def chart_page(db,args):\n    # presentation change"))
            self.assertEqual(library_analysis_policy_digest(p),"5c9f54617f37a51bb86a49e4ed31fb8ba92df9389c4ae9af5ce777a4c40c6a78")
            p.write_bytes(raw.replace(b"def analyze(entry,rates,engine,judge):",b"def analyze(entry,rates,engine,judge):\n    # changed calculation"))
            self.assertNotEqual(library_analysis_policy_digest(p),"5c9f54617f37a51bb86a49e4ed31fb8ba92df9389c4ae9af5ce777a4c40c6a78")
        bounds=msd_bounds(dict(min_msd=25,max_msd=30))
        self.assertTrue(within_msd(25,bounds))
        self.assertTrue(within_msd(30,bounds))
        self.assertFalse(within_msd(24.99,bounds))
        self.assertFalse(within_msd(None,bounds))
        self.assertTrue(within_msd(None,msd_bounds({})))

    def test_analyzed_rate_range_before_pagination(self):
        import json
        import sqlite3
        from contextlib import contextmanager
        from unittest.mock import patch
        from tracker import desktop_library_analysis as la
        from tracker.desktop_api import SCHEMA
        from tracker.desktop_charts import LIBRARY_SCHEMA
        with TemporaryDirectory() as temp:
            root=Path(temp);dbpath=root/"desktop.db"
            with closing(sqlite3.connect(dbpath)) as db, db:
                db.executescript(SCHEMA)
                for sql in LIBRARY_SCHEMA:db.execute(sql)
                for i,msd in enumerate((20.,25.,27.,30.,35.)):
                    k=str(i);values={s:msd for s in la.SKILLSETS}
                    payload=json.dumps({"chart_id":k,"title":k,"msds":values,"msd":msd})
                    db.execute("INSERT INTO library VALUES(?,?,?,?,?,?,?,?,?)",(k,k,k,"Pack","Stream",msd,"test","source",payload))
            conn=la.connect(dbpath)
            try:
                with conn:
                    conn.execute("INSERT INTO meta VALUES(?,?)",("root",str(root)))
                    for i,base in enumerate((20.,25.,27.,30.,35.)):
                        raw=":".join(",".join([str(base+j-3)]*8) for j in range(14))
                        conn.execute("INSERT INTO inventory VALUES(?,?,?)",(str(i),"unused.sm",raw))
            finally:conn.close()
            @contextmanager
            def read_db(path,check=True):
                with closing(sqlite3.connect(path)) as db:
                    yield db
            with patch.object(la,"config_root",return_value=({},root)),patch.object(la,"namespace",return_value="none"),patch.object(la,"readonly",read_db):
                p=la.chart_page(dbpath,dict(rate=120,min_msd=25,max_msd=30,limit=1,offset=1))
                self.assertEqual(p["total"],2)
                self.assertEqual([x["chart_id"] for x in p["items"]],["1"])
                self.assertAlmostEqual(p["items"][0]["msd"],27.)
                self.assertEqual(la.chart_page(dbpath,dict(rate=100,min_msd=25,max_msd=30))["total"],3)
