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

    def test_preparation_and_publication(self):
        from tracker.desktop_api import prepare
        from tracker.incremental_store import Store, file_hash, canonical_path
        from tracker.player_dan import aggregate
        from tracker.profile_view import make_view
        from tracker.ssr import UPSTREAM_REV
        with tempfile.TemporaryDirectory() as directory:
            work=Path(directory);root=work/"Etterna";(root/"Cache").mkdir(parents=True);(root/"Songs").mkdir()
            profile=root/"Etterna.xml"
            profile.write_text("""<Stats><GeneralData><DisplayName>Test player</DisplayName>
              <PlayerRating>22.4</PlayerRating><PlayerSkillsets><Stream>23</Stream></PlayerSkillsets>
              </GeneralData><PlayerScores><Chart Key="Xtest" Song="Test title" Pack="Pack">
              <ScoresAt Rate="1"><Score Key="one"><Grade>Failed</Grade><WifeScore>0.9</WifeScore>
              <DateTime>2026-01-01 10:00:00</DateTime></Score></ScoresAt></Chart>
              <Chart Key="Xnon4k" Song="Excluded"><ScoresAt Rate="1"><Score Key="two"/></ScoresAt></Chart>
              </PlayerScores></Stats>""",encoding="utf-8")
            with sqlite3.connect(root/"Cache/cache.db") as native:
                native.executescript("""CREATE TABLE songs(ID INTEGER PRIMARY KEY,TITLE TEXT,ARTIST TEXT,CREDIT TEXT);
                  CREATE TABLE steps(CHARTKEY TEXT,STEPFILENAME TEXT,CHARTNAME TEXT,DESCRIPTION TEXT,STEPSTYPE TEXT,CREDIT TEXT,MSD TEXT,SONGID INTEGER);""")
            native.close()
            report={"schema":"replay-profile-pilot-v12","upstream_revision":UPSTREAM_REV,"provisional":True,
                    "summary":{"considered":2},"scores":{"one":{"chart_key":"Xtest","rate":1.0,"status":"failed","player_dan_credit":None},
                    "two":{"chart_key":"Xnon4k","rate":1.0,"status":"ignored_non_4k","player_dan_credit":None}},
                    "incremental":{"profile_sha256":file_hash(profile)}}
            report["profile_view"]=make_view(report,aggregate(report))
            index=work/"inventory.db"
            with Store(index) as store:
                store.replace_snapshot(str(canonical_path(profile)),{},view=report["profile_view"])
            source=work/"report.json";source.write_text(json.dumps(report),encoding="utf-8")
            path=work/"ui.db"
            result=prepare(root,profile,index,source,path)
            self.assertEqual(result["plays"],1)
            view=dispatch(path,"profile",{})
            self.assertEqual(view["name"],"Test player")
            self.assertEqual(view["ratings"]["Overall"],22.4)
            self.assertEqual(view["ratings"]["Stream"],23)
            self.assertEqual(dispatch(path,"plays",{"tab":"unrated"})["total"],1)
            self.assertEqual(dispatch(path,"plays",{})["items"][0]["title"],"Test title")
            # Refuse a newer native profile instead of silently mixing publications.
            profile.write_text(profile.read_text(encoding="utf-8")+"\n",encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"Profile changed"):
                prepare(root,profile,index,source,path)
            self.assertEqual(dispatch(path,"profile",{}),view)

if __name__=="__main__":unittest.main()
