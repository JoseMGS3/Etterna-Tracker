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

    def test_simulation_status_filter_preserves_pagination_and_ranked_queries(self):
        from tracker.desktop_api import query_plays
        with sqlite3.connect(":memory:") as db:
            db.executescript(SCHEMA)
            for key,status,unrated in [("a","diagnostic_simulated",1),("b","diagnostic_simulated",1),
                                       ("c","pending",1),("d","simulated",0)]:
                row=(key,"chart","Song",None,None,None,None,"2026-01-01",1,.95,25,20,"Stream",None,None,None,0,0,status,unrated,"song",json.dumps({"score_key":key}))
                db.execute("INSERT INTO plays VALUES("+",".join("?" for _ in row)+")",row)
            page=query_plays(db,{"tab":"tracked","status":"diagnostic_simulated","limit":1,"offset":1})
            self.assertEqual(page["total"],2)
            self.assertEqual(page["items"],[{"score_key":"b"}])
            self.assertEqual(query_plays(db,{"tab":"unrated","status":"pending"})["total"],1)
            self.assertEqual(query_plays(db,{"tab":"tracked"})["total"],4)
            with self.assertRaises(ValueError):query_plays(db,{"status":"x' OR 1=1"})
            with self.assertRaises(ValueError):query_plays(db,{"tab":"top","sort":"ssr","status":"pending"})

    def test_top_ssr_one_best_per_chart_and_rate(self):
        from tracker.desktop_api import query_plays
        with sqlite3.connect(":memory:") as db:
            db.executescript(SCHEMA)
            # Same name, different difficulties; multiple scores at same
            # and different rates, ties, and an unrated score.
            inputs=[("a","X1",1.,20.,.99,"2026-01-01"),
                    ("b","X1",1.,22.,.97,"2026-01-02"),
                    ("c","X1",1.2,24.,.96,"2026-01-03"),
                    ("d","X1",1.2,24.,.98,"2026-01-04"),
                    ("e","X2",1.,23.,.97,"2026-01-01"),
                    ("f","X2",1.,23.,.97,"2026-01-02"),
                    ("g","X3",1.,None,.99,"2026-01-02")]
            for k,ck,rate,ssr,wife,date in inputs:
                row=(k,ck,"Same title",None,None,None,None,date,rate,wife,25,ssr,None,
                     10.,None,10.,1,0,"simulated",0,"same title",json.dumps({"score_key":k}))
                db.execute("INSERT INTO plays VALUES("+",".join("?" for _ in row)+")",row)
            def page(**kw):return query_plays(db,dict(tab="top",sort="ssr",**kw))
            def keys(p):return [r["score_key"] for r in p["items"]]
            self.assertEqual(keys(page()),["d","f","b"])
            self.assertEqual(page()["total"],3)
            self.assertEqual(keys(page(direction="asc")),["b","f","d"])
            self.assertEqual(keys(page(limit=1,offset=1)),["f"])
            self.assertEqual(keys(page(limit=1,offset=2)),["b"])
            self.assertEqual(page(limit=1,offset=1)["total"],3)
            self.assertEqual(keys(page(query="same")),["d","f","b"])
            self.assertEqual(query_plays(db,{"tab":"tracked","sort":"date"})["total"],7)
            self.assertEqual(query_plays(db,{"tab":"top","sort":"dan"})["total"],4)
            # Rated ranks by the selected SSR, not by date or direction.
            # Give a different winner from the overall SSR in X1 at 1x.
            for key,ssr in [("a",30.),("b",28.),("c",26.),("d",25.),("e",23.),("f",24.)]:
                db.execute("INSERT INTO skill_scores VALUES(?,?,?)",("Overall",key,ssr))
            def rated(**kw):return query_plays(db,dict(tab="rated",**kw))
            self.assertEqual(keys(rated(sort="ssr")),["a","c","f"])
            self.assertEqual(keys(rated(sort="date")),["c","f","a"])
            self.assertEqual(keys(rated(sort="ssr",direction="asc")),["f","c","a"])
            self.assertEqual(rated(sort="date")["total"],3)
            self.assertEqual(keys(rated(sort="ssr",limit=1,offset=1)),["c"])
            db.execute("UPDATE plays SET dan=20 WHERE score_key='a'")
            db.execute("UPDATE plays SET dan=19 WHERE score_key='b'")
            dan=query_plays(db,{"tab":"top","sort":"dan"})
            self.assertEqual(keys(dan)[0],"a")
            self.assertEqual(len(keys(dan)),4)

    def test_dan_best_per_chart_rate_and_selected_family(self):
        from tracker.desktop_api import query_plays
        with sqlite3.connect(":memory:") as db:
            db.executescript(SCHEMA)
            inputs=[("a","X1",1.,12.,9.,"2026-01-01"),
                    ("b","X1",1.,11.,13.,"2026-01-05"),
                    ("c","X1",1.1,10.,8.,"2026-01-03"),
                    ("d","X1",1.1,9.,10.,"2026-01-04"),
                    ("e","X2",1.,8.,None,"2026-01-02"),
                    ("f","X2",1.,7.,None,"2026-01-06")]
            for k,ck,rate,rc,ln,date in inputs:
                row=(k,ck,"Same title",None,None,None,None,date,rate,.98,25.,20.,None,
                     rc,ln,max(rc,ln or 0),1,int(ln is not None),"simulated",0,
                     "same title",json.dumps({"score_key":k}))
                db.execute("INSERT INTO plays VALUES("+",".join("?" for _ in row)+")",row)
            def page(**kw):return query_plays(db,dict(tab="dan",**kw))
            def keys(p):return [r["score_key"] for r in p["items"]]
            self.assertEqual(keys(page(sort="dan")),["a","c","e"])
            self.assertEqual(keys(page(sort="date")),["c","e","a"])
            self.assertEqual(keys(page(sort="dan",direction="asc")),["e","c","a"])
            self.assertEqual(keys(page(sort="dan",side="ln")),["b","d"])
            self.assertEqual(keys(page(sort="date",side="ln")),["b","d"])
            self.assertEqual(keys(page(sort="dan",limit=1,offset=1)),["c"])
            self.assertEqual(page(sort="dan",limit=1)["total"],3)
            self.assertEqual(page(sort="dan",side="ln")["total"],2)
            self.assertEqual(query_plays(db,{"tab":"tracked","sort":"date"})["total"],6)

    def test_regular_rating_uses_exact_published_window(self):
        from tracker.desktop_api import regular_rating_details
        with sqlite3.connect(":memory:") as db:
            db.executescript(SCHEMA)
            # A higher-looking non-window score must not enter the list.
            for k,credit,tiles,selected in [("a",12.,["jack","speed"],["rc"]),
                    ("b",11.,["jack"],["rc"]),("c",10.,["jack"],["rc"]),
                    ("d",9.,["jack"],["rc"]),("excluded",19.,["jack"],[])]:
                p={"score_key":k,"rc":credit,"dan_tiles":tiles,"selected_sides":selected}
                row=(k,k,k,None,None,None,None,"2026-01-01",1.,.98,25.,20.,None,
                     credit,None,credit,1,0,"simulated",0,k,json.dumps(p))
                db.execute("INSERT INTO plays VALUES("+",".join("?" for _ in row)+")",row)
            profile={"name":"Player","calculated_ratings":{"rc":{"headline_method":"skillset_mean",
                "primary_counts":{"jack":4},"skillsets":{"jack":{"raw_dan":10.5,
                "window_score_keys":["a","b","c","d"],"unique_clears":5,"ignored_strays":1}}}},
                "final_ratings":{"rice":{"final_raw":11.},"jack":{"calculated_raw":10.5,"final_raw":12.}}}
            db.execute("INSERT INTO meta VALUES('profile',?)",(json.dumps(profile),))
            summary=regular_rating_details(db,{})
            self.assertEqual(summary["items"],[])
            self.assertEqual(summary["skills"][0]["counted"],4)
            self.assertEqual(summary["skills"][0]["rating"]["final_raw"],12.)
            result=regular_rating_details(db,{"skill":"jack"})
            self.assertEqual([p["score_key"] for p in result["items"]],["a","b","c","d"])
            self.assertEqual(regular_rating_details(db,{"skill":"tech"})["items"],[])
            with self.assertRaises(ValueError):regular_rating_details(db,{"skill":"invalid"})
            profile["calculated_ratings"]["rc"]["skillsets"]["jack"]["window_score_keys"][0]="excluded"
            db.execute("UPDATE meta SET value=? WHERE key='profile'",(json.dumps(profile),))
            with self.assertRaises(ValueError):regular_rating_details(db,{"skill":"jack"})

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
            self.assertEqual(view["ui_revision"],7)
            top=dispatch(path,"contributions",{"mode":"dan","axis":"rice","start":"2026-01-01","end":"2026-01-01"})
            self.assertEqual(top["items"],[])
            credentials=dispatch(path,"clears",{})
            self.assertFalse(credentials["reform"]["evaluated"])
            self.assertFalse(credentials["registry"]["evaluated"])
            self.assertTrue(credentials["registry"]["groups"])
            history=dispatch(path,"progression",{})
            self.assertEqual(history["dan"]["points"],[])
            self.assertEqual(history["native"]["points"],[])
            self.assertEqual(dispatch(path,"charts",{})["total"],0)
            self.assertEqual(view["insights"]["rhythm"]["hours"][10],1)
            self.assertEqual(view["insights"]["judgements"]["plays"],0)
            self.assertIsNone(view["insights"]["sessions"]["avg_seconds"])
            self.assertEqual(view["best_day_plays"],1)
            self.assertEqual(view["longest_streak"],1)
            self.assertEqual(view["ratings"]["Overall"],22.4)
            self.assertEqual(view["ratings"]["Stream"],23)
            self.assertEqual(dispatch(path,"plays",{"tab":"unrated"})["total"],1)
            self.assertEqual(dispatch(path,"plays",{})["items"][0]["title"],"Test title")
            # A captured snapshot can be published under the same native identity
            # even after Etterna writes a newer profile.
            snapshot=work/"snapshot.xml";snapshot.write_bytes(profile.read_bytes())
            report["incremental"]["profile_identity"]=str(canonical_path(profile))
            report["incremental"]["dependencies"]={"cache":file_hash(root/"Cache/cache.db"),"cache_wal":None,"prefs":None}
            source.write_text(json.dumps(report),encoding="utf-8")
            # Refuse a newer native profile instead of silently mixing publications.
            profile.write_text(profile.read_text(encoding="utf-8")+"\n",encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"Profile changed"):
                prepare(root,profile,index,source,path)
            self.assertEqual(dispatch(path,"profile",{}),view)
            again=prepare(root,profile,index,source,path,profile_snapshot=snapshot)
            self.assertEqual(again["publication_delta"]["plays"],{"added":0,"changed":0,"removed":0,"unchanged":1})
            self.assertEqual(dispatch(path,"profile",{}),view)
            snapshot.write_text("<Stats/>",encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"Profile changed"):
                prepare(root,profile,index,source,path,profile_snapshot=snapshot)
            self.assertEqual(dispatch(path,"profile",{}),view)

    def test_presentation_j4_grade_and_activity(self):
        from tracker.desktop_presentation import grade_for,j4_accuracy,activity,rejection_details
        play={"wife_version":3,"grade":"Tier10","wife_score":.92,"ssr_norm_percent":.965,"judge_scale":.84}
        self.assertEqual(j4_accuracy(play),.965)
        self.assertEqual(grade_for(j4_accuracy(play),play["grade"]),"AA.")
        self.assertEqual([grade_for(n,"Tier13") for n in (.8,.85,.9,.93,.99,.997,.998,.999,.99955,.9997,.9998,.999935)],
                         ["A","A.","A:","AA","AA:","AAA","AAA.","AAA:","AAAA","AAAA.","AAAA:","AAAAA"])
        self.assertIsNone(j4_accuracy(dict(play,ssr_norm_percent=0)))
        self.assertEqual(j4_accuracy(dict(play,ssr_norm_percent=0,judge_scale=1)),.92)
        self.assertIsNone(j4_accuracy(dict(play,grade="Failed")))
        self.assertEqual(grade_for(None,"Failed"),"F")
        self.assertIsNone(grade_for(None,"Tier13"))
        a=activity([{"date_time":x} for x in ("2026-01-01 01:00:00","2026-01-01 23:00:00","2026-01-02","2026-01-04","2026-01-05","2026-01-06",None,"invalid")])
        self.assertEqual((a["active_days"],a["best_day"],a["best_day_plays"],a["longest_streak"],a["streak_start"],a["streak_end"]),
                         (5,"2026-01-01",2,3,"2026-01-04","2026-01-06"))
        self.assertIn("Incompatible modifiers: NoHolds",rejection_details({"status":"invalid","invalid_modifiers":["NoHolds"]},{"rejections":{"score":"excluded_status:invalid"}}))

    def test_avatar_selected_by_current_theme_and_guid(self):
        from tracker.desktop_presentation import avatar_data
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            assets=root/"Assets/Avatars";assets.mkdir(parents=True)
            (assets/"player.png").write_bytes(b"\x89PNG\r\n\x1a\nplayer")
            (assets/"_fallback.png").write_bytes(b"\x89PNG\r\n\x1a\nfallback")
            config=root/"Save/Rebirth_settings";config.mkdir(parents=True)
            (root/"Save/Preferences.ini").write_text("[Options]\nTheme=Rebirth\n")
            (config/"assetsConfig.lua").write_text('return {avatar = {["123456"] = "Assets/Avatars/player.png"}, judgment = {}}')
            import base64
            expected=lambda raw:"data:image/png;base64,"+base64.b64encode(raw).decode("ascii")
            self.assertEqual(avatar_data(root,"123456"),expected((assets/"player.png").read_bytes()))
            self.assertEqual(avatar_data(root,"other"),expected((assets/"_fallback.png").read_bytes()))
            (root/"secret.png").write_bytes(b"\x89PNG\r\n\x1a\nsecret")
            (config/"assetsConfig.lua").write_text('return {avatar = {["123456"] = "Assets/Avatars/../../secret.png"}}')
            self.assertEqual(avatar_data(root,"123456"),expected((assets/"_fallback.png").read_bytes()))

    def test_phase6f_insights(self):
        from tracker.desktop_insights import insights, judgment_counts, modifier_set
        c=[0,3,1,0,0,0,1]
        sim={"counts":c,"total_judgments":5,"accuracy_v1_percent":80.0,
             "accuracy_v2_percent":100*1215/1525}
        self.assertEqual(judgment_counts(sim),c)
        self.assertIsNone(judgment_counts(dict(sim,accuracy_v2_percent=99)))
        self.assertEqual(modifier_set("Mirror, mirror, C1025, Hidden, NoMines, NotNoHolds"),{"Mirror","NoMines"})
        rows=[
            {"dominant":"Stream","date_time":"2026-01-01 10:00:00","played_seconds":120,"modifiers":"Mirror, Hidden","insight_judgments":c},
            {"dominant":"Stream","date_time":"2026-01-01 10:10:00","played_seconds":60,"modifiers":"Mirror, NoMines"},
            {"dominant":"Technical","date_time":"2026-01-01 11:00:00","played_seconds":180,"modifiers":""},
            {"dominant":None,"date_time":"2026-01-01","modifiers":None},
        ]
        v=insights(rows)
        self.assertEqual(v["diet"]["analyzed"],3)
        self.assertEqual(v["diet"]["rows"][0]["plays"],2)
        self.assertAlmostEqual(v["diet"]["rows"][0]["pct"],200/3)
        self.assertEqual(v["rhythm"]["hours"][10],2)
        self.assertEqual(v["rhythm"]["peak_weekday"],3)
        self.assertEqual(v["mods"]["sample"],3)
        self.assertEqual(v["mods"]["rows"][0]["mod"],"Mirror")
        self.assertAlmostEqual(v["mods"]["rows"][0]["pct"],200/3)
        self.assertEqual(v["sessions"]["total"],2)
        self.assertEqual(v["sessions"]["avg_plays"],1.5)
        self.assertEqual(v["sessions"]["longest"]["seconds"],720)
        self.assertEqual(v["sessions"]["avg_seconds"],450)
        self.assertEqual(v["judgements"]["max_ratio"],3)
        self.assertEqual(v["judgements"]["miss_per_1k"],200)
        self.assertAlmostEqual(v["judgements"]["accuracy_v1"],80)
        self.assertAlmostEqual(v["judgements"]["accuracy_v2"],100*1215/1525)
        empty=insights([])
        self.assertIsNone(empty["judgements"]["accuracy_v2"])
        self.assertIsNone(empty["sessions"]["avg_seconds"])
        self.assertEqual(empty["rhythm"]["hours"],[0]*24)

    def test_publication_path_memo_scope_and_identity(self):
        from tracker.desktop_charts import LibraryResolver,library_identity,library_rows
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory).resolve()
            folder=root/"Songs"/"Pack"/"Song";folder.mkdir(parents=True)
            source=folder/"chart.sm";source.write_text("notes")
            a={"key":"a","path":str(source),"name":"Hard","description":None}
            b=dict(a,key="b",name="Challenge")
            resolver=LibraryResolver(root)
            with patch.object(Path,"is_file",autospec=True,side_effect=Path.is_file) as check:
                first=resolver.identity(a)
                second=resolver.identity(b)
                self.assertEqual(resolver.identity(a),first)
                self.assertEqual(check.call_count,1)
            self.assertNotEqual(first,second)
            self.assertEqual(first,library_identity(root,a))
            self.assertEqual(second,library_identity(root,b))
            self.assertEqual(resolver.checks,1)
            self.assertEqual(library_rows(root,{"a":[a],"b":[b]},msd_at_rate,resolver=resolver),
                             library_rows(root,{"a":[a],"b":[b]},msd_at_rate))
            source.unlink()
            fresh=LibraryResolver(root)
            self.assertIsNone(fresh.identity(a))
            outside=root/"outside.sm";outside.write_text("notes")
            self.assertIsNone(fresh.identity(dict(a,path=str(outside))))

    def test_chart_art_and_library_identity(self):
        from tracker.desktop_charts import source_image,library_identity,artwork,library_rows
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);folder=root/"Songs"/"Pack"/"Map";folder.mkdir(parents=True)
            sim=folder/"map.sm";sim.write_text("#BACKGROUND:../outside.png;\n#BANNER:banner.png;")
            (folder.parent/"outside.png").write_bytes(b"not an image")
            image=folder/"banner.png";image.write_bytes(b"placeholder")
            self.assertEqual(source_image(root,str(sim)),image.resolve())
            self.assertIsNone(library_identity(root,{"key":"a","path":str(folder.parent/"outside.png.missing")}))
            row={"key":"a","path":str(sim),"title":"Map","name":"Hard"}
            self.assertEqual(len(library_rows(root,{"a":[row,row]},msd_at_rate)),1)
            self.assertIsNone(artwork(root,root/"cache",str(sim),"small"))
            db=sqlite3.connect(":memory:")
            from tracker.desktop_charts import LIBRARY_SCHEMA,library_query,history_query
            db.executescript(SCHEMA)
            for sql in LIBRARY_SCHEMA:db.execute(sql)
            records=library_rows(root,{"a":[row]},msd_at_rate)
            db.executemany("INSERT INTO library VALUES(?,?,?,?,?,?,?,?,?)",records)
            cid=records[0][0]
            self.assertEqual(library_query(db,{"query":"Pack","sort":"title"})["total"],1)
            self.assertEqual(library_query(db,{"played":"played"})["total"],0)
            self.assertEqual(library_query(db,{"played":"unplayed","sort":"plays"})["items"][0]["chart_id"],cid)
            self.assertEqual(history_query(db,{"chart_id":cid})["total"],0)
            db.close()

    def test_progression_native_prefix(self):
        from types import SimpleNamespace
        from tracker.desktop_progression import native_history,native_aggregate,dan_history
        from tracker.ssr import SKILLSETS
        self.assertEqual(native_aggregate([]),0)
        self.assertGreater(native_aggregate([25,25]),native_aggregate([25]))
        def score(key,chart,stamp,rating,acc=.95,rate=1,version=527,valid=True,nocc=True):
            return SimpleNamespace(score_key=key,chart_key=chart,date_time=stamp,rate=rate,calc_version=version,
                ssr_norm_percent=acc,stored_ssrs={k:rating for k in SKILLSETS},valid=valid,no_chord_cohesion=nocc,grade="Tier10")
        scores=[score("a","A","2026-01-01 10:00:00",20),score("b","A","2026-01-02 10:00:00",25,.98),
                score("c","B","2026-01-03 10:00:00",23),score("d","B","2026-01-04 10:00:00",40,.99,valid=False)]
        history=native_history(scores,{"A":[],"B":[]},{k:None for k in SKILLSETS})
        self.assertEqual(history["calc_version"],527)
        self.assertEqual([p["selected"] for p in history["points"]],[1,1,2,1])
        self.assertGreater(history["points"][1]["ratings"]["Overall"],history["points"][0]["ratings"]["Overall"])
        self.assertEqual(history["points"][1]["changes"],[{"score_key":"b"}])
        self.assertEqual(dan_history({"candidate_clears":[],"ratings":{"rc":None,"ln":None}}, {})["points"],[])

    def test_clears_unification_and_registry_separation(self):
        from tracker.desktop_clears import clears_view
        from tracker.verified_clears import credit
        from tracker.profile_view import compose
        base={"kind":"course","skillset":None,"level":"alpha","bar":.96,"played_rate":1.,
              "required_rate":1.,"ordinary_simulation_reproduced":True,
              "registry_membership_inferred":False,"player_dan_credit":None}
        v1=dict(base,archive_version="V1",score_key="a",reference_id="one",status="local_archive_clear",accuracy=.97,course_raw_dan=11.07)
        v2=dict(base,archive_version="V2",score_key="b",reference_id="two",status="local_archive_near_clear",accuracy=.95,course_raw_dan=10.71)
        def registry(key,bid,level,acc,registration,scope,verified):
            row=dict(credit({"kind":"course","side":"rc","level":level},acc),kind="course",side="rc",score_key=key,
                     beatmap_id=bid,registration=registration,credential_scope=scope,ordinary_simulation_reproduced=True,
                     player_dan_credit=None,verified_registry_credential=verified)
            if not verified:row["status"]="candidate_clear"
            return row
        verified=registry("a",2259544,"alpha",.97,"upstream_registry","local_etterna_equivalent",True)
        candidate=registry("b",999,"beta",.99,"public_pack_candidate","unconfirmed_catalog_candidate",False)
        reform={"local_attempts":[v1,v2],"matches":[],"pending":[]}
        hub={"all_qualifying_attempts":[verified,candidate],"pending":[]}
        final=compose({"rc":None,"ln":None},reform,hub)
        view=clears_view({"reform_audit":reform,"mania_hub_audit":hub},[{"score_key":"a","title":"Map"}],final,"2026-01-01")
        g=view["reform"]["groups"][0]
        self.assertEqual(g["status"],"local_archive_clear")
        self.assertEqual(g["versions"],["V1","V2"])
        self.assertEqual(g["best"]["score_key"],"a")
        self.assertEqual(g["best"]["title"],"Map")
        self.assertEqual(view["registry"]["headline"]["rice"]["highest_clear"],"alpha")
        self.assertEqual(view["registry"]["clear_credentials"],1)
        self.assertEqual(next(g for g in view["registry"]["groups"] if g["category"]=="rice" and g["level"]=="beta")["status"],"candidate_clear")
        self.assertEqual(view["final"],final)
        self.assertFalse(view["registry"]["catalog_complete"])
        self.assertEqual([g["level"] for g in view["registry"]["groups"] if g["category"]=="ln"],[str(i) for i in range(1,18)])

    def test_public_practice_local_floor_is_separate_from_registry(self):
        from tracker.verified_clears import credit,local_practice_status,LOCAL_PRACTICE_SCOPE
        from tracker.profile_view import compose
        from tracker.desktop_clears import clears_view
        entry={"kind":"practice","side":"rc","level":"alpha"}
        row=dict(credit(entry,.98),kind="practice",side="rc",skillset="speed",
            registration="public_pack_candidate",beatmap_id=4969879,
            status="local_practice_clear",credential_scope=LOCAL_PRACTICE_SCOPE,
            ordinary_simulation_reproduced=True,player_dan_credit=None,
            verified_registry_credential=False,played_rate=1.0,
            identity_relation="local_simfile_geometry",score_key="S1")
        self.assertEqual(local_practice_status(row),"local_practice_clear")
        hub={"all_qualifying_attempts":[row]}
        final=compose({"rc":None,"ln":None},registry=hub)
        self.assertEqual(final["speed"]["final_raw"],11)
        self.assertEqual(final["speed"]["final_source"],"reform_public_practice")
        self.assertIsNone(final["rice"]["final_raw"])
        view=clears_view({"mania_hub_audit":hub},[],final,"2026-12-05")
        g=next(g for g in view["registry"]["groups"] if g["category"]=="speed" and g["level"]=="alpha")
        self.assertEqual(g["status"],"local_practice_clear")
        self.assertFalse(g["best"]["registry_verified"])
        for invalid in (dict(row,registration="unknown"),dict(row,beatmap_id=999),
                        dict(row,ordinary_simulation_reproduced=False),
                        dict(row,accuracy=.95),dict(row,played_rate=.9)):
            self.assertIsNone(compose({"rc":None,"ln":None},registry={"all_qualifying_attempts":[invalid]})["speed"]["final_raw"])

    def test_top_contributions(self):
        from tracker.desktop_contributions import contributions
        from tracker.desktop_progression import native_history
        from tracker.ssr import SKILLSETS
        from types import SimpleNamespace
        def clear(key,chart,day,value,side="rc"):
            return {"score_key":key,"chart_key":chart,"family_key":chart,"side":side,"rate":1.,
                    "date_time":day+" 10:00:00","credited_dan":value,"tiles":["jack"]}
        rows=[clear(str(i),str(i),"2026-01-01",10) for i in range(4)]
        rows += [clear("better","0","2026-01-02",14),clear("worse","1","2026-01-02",9),
                 clear("ln","L","2026-01-02",15,"ln"),clear("later","2","2026-01-03",18)]
        inputs={"dan":rows,"native":[],"calc_version":527}
        v=contributions(inputs,"dan","rice","2026-01-01","2026-01-02")
        self.assertEqual(v["items"],[{"score_key":"better","date_time":"2026-01-02 10:00:00","before":10.,"after":11.,"gain":1.}])
        self.assertEqual(contributions(inputs,"dan","ln","2026-01-02","2026-01-02")["items"],[])
        self.assertEqual(contributions(inputs,"dan","jack","2026-01-02","2026-01-02")["items"][0]["score_key"],"better")
        self.assertEqual(contributions(inputs,"dan","rice","2026-01-01","2026-01-01")["unrated_transitions"],1)
        def score(key,chart,day,value,acc):
            return {"score_key":key,"chart_key":chart,"date_time":day+" 10:00:00","rate":1.,"calc_version":527,
                    "ssr_norm_percent":acc,"stored_ssrs":{k:value for k in SKILLSETS},"valid":True,
                    "no_chord_cohesion":True,"grade":"Tier10"}
        native=[score("a","A","2026-01-01",20,.95),score("b","A","2026-01-02",25,.99),score("c","B","2026-01-03",23,.96)]
        inputs["native"]=native
        expected=native_history([SimpleNamespace(**r) for r in native],{"A":[],"B":[]},{k:None for k in SKILLSETS})
        v=contributions(inputs,"native","Overall","2026-01-01","2026-01-03")
        self.assertEqual(v["after"],expected["points"][-1]["ratings"]["Overall"])
        self.assertEqual(v["before"],expected["points"][0]["ratings"]["Overall"])
        self.assertEqual(v["items"][0]["score_key"],"b")
        self.assertTrue(all(r["gain"]>0 for r in v["items"]))
        with self.assertRaises(ValueError):contributions(inputs,"native","rice","2026-01-01","2026-01-03")

if __name__=="__main__":unittest.main()


class RankedQueryRegressionTests(unittest.TestCase):
    def test_narrow_ranked_page_matches_original_sql(self):
        from tracker.desktop_api import query_plays
        import random
        rng=random.Random(614)
        with sqlite3.connect(":memory:") as db:
            db.executescript(SCHEMA)
            for i in range(100):
                key=f"S{i:03}";chart=f"X{i%9}";rate=rng.choice([1.,1.1,1.2])
                ssr=rng.choice([None,20.,21.,22.]);rc=rng.choice([None,10.,11.])
                ln=rng.choice([None,8.,9.]);dan=max((x for x in (rc,ln) if x is not None),default=None)
                wife=rng.choice([.98,.99]);date=f"2026-01-{rng.randint(1,5):02}"
                row=(key,chart,"Map",None,None,None,None,date,rate,wife,25.,ssr,"Stream",rc,ln,dan,int(rc is not None),int(ln is not None),"simulated",0,"map",json.dumps({"score_key":key,"audit":"x"*3000}))
                db.execute("INSERT INTO plays VALUES("+",".join("?" for _ in row)+")",row)
                if ssr is not None:db.execute("INSERT INTO skill_scores VALUES(?,?,?)",("Stream",key,ssr+1))
            for tab,sort,side in [("top","ssr","rc"),("top","dan","rc"),("rated","ssr","rc"),("rated","date","rc"),("dan","dan","rc"),("dan","dan","ln"),("dan","date","ln")]:
                metric={"top":"p."+sort,"rated":"ss.ssr","dan":"p."+side}[tab]
                join=" JOIN skill_scores ss ON ss.score_key=p.score_key AND ss.skill='Stream'" if tab=="rated" else ""
                where="p."+sort+" IS NOT NULL" if tab=="top" else "p.has_"+side+"=1" if tab=="dan" else "p.dominant='Stream'"
                old="WITH ranked AS (SELECT p.*,"+metric+" AS ranking_metric,ROW_NUMBER() OVER(PARTITION BY p.chart_key,p.rate ORDER BY "+metric+" DESC,p.wife DESC,p.date_time DESC,p.score_key ASC) AS rank_in_chart FROM plays p"+join+" WHERE "+where+")"
                order="ranking_metric" if sort!="date" else "date_time"
                total=db.execute(old+" SELECT count(*) FROM ranked WHERE rank_in_chart=1").fetchone()[0]
                for direction in ("asc","desc"):
                    for offset in (0,3,1000):
                        expected=[json.loads(r[0]) for r in db.execute(old+" SELECT payload FROM ranked WHERE rank_in_chart=1 ORDER BY "+order+" IS NULL,"+order+" "+direction+",score_key LIMIT 5 OFFSET ?",(offset,))]
                        result=query_plays(db,dict(tab=tab,sort=sort,side=side,skill="Stream",direction=direction,limit=5,offset=offset))
                        self.assertEqual((result["total"],result["items"]),(total,expected))
