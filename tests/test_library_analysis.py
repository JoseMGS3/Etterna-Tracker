import unittest
from pathlib import Path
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
