import json
import sqlite3
import unittest
from tracker.desktop_api import SCHEMA
from tracker.desktop_charts import LIBRARY_SCHEMA,library_query

class LibraryQueryTests(unittest.TestCase):
    def test_paging_matches_original_query(self):
        with sqlite3.connect(":memory:") as db:
            db.executescript(SCHEMA)
            for sql in LIBRARY_SCHEMA:db.execute(sql)
            for i in range(29):
                k=f"C{i:02}";title=["a","B","A","b"][i%4];msd=[None,10.,20.][i%3]
                db.execute("INSERT INTO library VALUES(?,?,?,?,?,?,?,?,?)",(k,k,title,"Pack","Stream" if i%2 else "Technical",msd,"map "+title.lower(),"source",json.dumps({"chart_id":k,"title":title})))
                for n in range(i%3):
                    db.execute("INSERT INTO play_charts VALUES(?,?)",(f"S{i}-{n}",k))
            for sort in ("msd","title","plays"):
                for direction in ("asc","desc"):
                    for played in ("all","played","unplayed"):
                        for skill in ("Overall","Stream"):
                            clauses=[]
                            if played!="all":clauses.append(("NOT " if played=="unplayed" else "")+"EXISTS(SELECT 1 FROM play_charts pc WHERE pc.chart_id=c.chart_id)")
                            if skill!="Overall":clauses.append("c.dominant='Stream'")
                            base=" FROM library c"+(" WHERE "+" AND ".join(clauses) if clauses else "")
                            col={"msd":"c.msd","title":"c.title COLLATE NOCASE","plays":"play_count"}[sort]
                            total=db.execute("SELECT count(*)"+base).fetchone()[0]
                            for offset in (0,4,100):
                                rows=db.execute("SELECT c.payload,(SELECT count(*) FROM play_charts pc WHERE pc.chart_id=c.chart_id) AS play_count"+base+" ORDER BY "+col+" IS NULL,"+col+" "+direction+",c.chart_id LIMIT 5 OFFSET ?",(offset,))
                                expected=[dict(json.loads(r[0]),plays=r[1]) for r in rows]
                                got=library_query(db,dict(sort=sort,direction=direction,played=played,skill=skill,limit=5,offset=offset))
                                self.assertEqual((got["total"],got["items"]),(total,expected))
