import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from tracker.desktop_api import APP,VERSION,SCHEMA,dispatch,msd_at_rate

class DesktopReadModelTests(unittest.TestCase):
    def test_native_msd(self):
        raw=":".join(",".join(str(i*10+j) for j in range(8)) for i in range(14))
        self.assertAlmostEqual(msd_at_rate(raw,1.05)["Overall"],35)
        self.assertAlmostEqual(msd_at_rate(raw,2.2)["Overall"],143)
        self.assertIsNone(msd_at_rate("1,2",1))
    def test_search_order_tabs_and_read_only(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"ui.db"
            db=sqlite3.connect(path)
            db.executescript(SCHEMA)
            db.execute(f"PRAGMA application_id={APP}")
            db.execute(f"PRAGMA user_version={VERSION}")
            for key,title,dominant,rc,ln,ssr in [("a","Song A","Stream",10,None,20),("b","Song B","JackSpeed",9,11,22)]:
                data={"score_key":key,"title":title}
                row=(key,"chart",title,"Artist","Charter",None,None,"2026-01-01",1,.95,25,ssr,dominant,rc,ln,max(x for x in (rc,ln) if x is not None),1,int(ln is not None),"simulated",0,(title+" Artist Charter").casefold(),json.dumps(data))
                db.execute("INSERT INTO plays VALUES("+",".join("?" for _ in row)+")",row)
                db.execute("INSERT INTO skill_scores VALUES(?,?,?)",("Stream",key,ssr))
            db.execute("INSERT INTO meta VALUES('profile','{}')")
            db.commit();db.close()
            def keys(**kw):return [r["score_key"] for r in dispatch(path,"plays",kw)["items"]]
            self.assertEqual(keys(query="ARTIST charter",sort="dan"),["b","a"])
            self.assertEqual(keys(tab="rated",skill="Stream",sort="ssr"),["a"])
            self.assertEqual(keys(tab="dan",side="ln",sort="dan"),["b"])
            self.assertEqual(keys(tab="top",sort="ssr",limit=1),["b"])
            self.assertEqual(keys(query="' OR 1=1 --"),[])
            self.assertEqual(keys(sort="date",offset=1,limit=1),["b"])
            with self.assertRaises(ValueError):keys(sort="date; DROP TABLE plays")
            with self.assertRaises(ValueError):dispatch(path,"delete",{})
            self.assertEqual(dispatch(path,"score",{"score_key":"a"})["title"],"Song A")
            self.assertEqual(dispatch(path,"profile",{}),{})

if __name__=="__main__":unittest.main()
