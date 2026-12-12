import unittest
from tracker.desktop_charts import recommend_options,recommendation_difficulty,training_recommendation,pb_recommendation,TRAINING_BANDS

SHA="a"*64
def model(anchor=25):
    cell={"lower":24,"upper":28,"maps":12,"median":.98,"q25":.96,"q75":.99,"confidence":"moderate","observed_min":24.,"observed_max":27.9}
    return {"anchor":anchor,"by_rate":{"base":[cell],"fast":[cell],"slow":[]}}
def chart(**patch):
    c={"chart_id":"A","chart_key":"K","title":"Test","dominant":"Stream","msds":{"Overall":25.8,"Stream":25.5},"analysis_rate":1.,"plays":1}
    c.update(patch);return c
def score(**patch):
    p={"score_key":"S","chart_key":"K","library_id":"A","variant_key":"V1:"+SHA+":0","modifiers":"",
       "rate":1.,"wife":.96,"ssr":25.,"date_time":"2026-11-01 10:00:00","status":"simulated","grade":"Tier01",
       "wife_grade":"AA","dominant":"Stream","category":"rice","od":8.,"note_count":100,"holds":0,
       "dan_sides":["rc"],"side_judgments":{"rc":[0,88,0,12,0,0,0]},"dan_tiles":["speed"]}
    p.update(patch);return p

class RecommendedTests(unittest.TestCase):
    def test_training_bounds_and_sparse(self):
        a=recommend_options({})
        r=training_recommendation(chart(),a,model())
        self.assertEqual(r["reason"],"training_progressive")
        self.assertAlmostEqual(r["delta"],.8)
        self.assertEqual(r["estimate"]["median"],.98)
        self.assertIsNone(training_recommendation(chart(),a,model(None)))
        self.assertIsNone(training_recommendation(chart(msds={"Overall":26.25}),a,model()))
        self.assertIsNotNone(training_recommendation(chart(msds={"Overall":26.25}),dict(a,level="challenge"),model()))
        self.assertIsNone(recommendation_difficulty(chart(),dict(a,pool="JackSpeed")))
        r=training_recommendation(chart(analysis_rate=.8),a,model())
        self.assertIsNone(r["estimate"])
    def test_dan_primary_and_hybrid(self):
        v={"category":"rice","candidate_sides":["rice"],"primary":{"family":"rice","raw_dan":8.4},"tiles":["speed","tech"]}
        c=chart(analysis=v)
        a=recommend_options({"mode":"dan","pool":"speed"})
        self.assertEqual(recommendation_difficulty(c,a),8.4)
        self.assertIsNone(recommendation_difficulty(c,dict(a,pool="tech")))
        self.assertIsNone(recommendation_difficulty(c,dict(a,pool="ln")))
        c["analysis"]=dict(v,category="hybrid")
        self.assertIsNone(recommendation_difficulty(c,a))
        self.assertEqual(recommendation_difficulty(c,dict(a,pool="hybrid_rc")),8.4)
        self.assertIsNone(recommendation_difficulty(c,dict(a,pool="hybrid_ln")))
        with self.assertRaises(ValueError):recommend_options({"mode":"dan","tab":"pb","pool":"hybrid_rc"})
    def test_pb_uses_best_not_last(self):
        a=recommend_options({"tab":"pb"})
        rows=[score(),score(score_key="old",wife=.97,date_time="2026-10-01 10:00:00")]
        r=pb_recommendation(chart(),a,model(),rows,SHA,"2026-12-01T00:00:00")
        self.assertEqual(r["pb"]["score_key"],"old")
        self.assertAlmostEqual(r["pb"]["gain"],.01)
        self.assertEqual(r["pb"]["attempts"],2)
        self.assertIsNone(pb_recommendation(chart(),a,model(),rows+[score(score_key="better",wife=.98)],SHA,None))
        self.assertIsNone(pb_recommendation(chart(),a,model(),rows,"b"*64,None))
        self.assertIsNone(pb_recommendation(chart(analysis_rate=1.5),a,model(),rows,SHA,None))
    def test_rate_push_no_target_pb_and_supported(self):
        a=recommend_options({"tab":"pb","pb_mode":"faster","rate":105})
        c=chart(analysis_rate=1.05)
        r=pb_recommendation(c,a,model(),[score(wife=.98)],SHA,None)
        self.assertEqual(r["reason"],"higher_rate")
        self.assertIsNone(r["pb"]["gain"])
        self.assertIsNotNone(pb_recommendation(c,a,model(),[score(wife=.96)],SHA,None))
        self.assertIsNone(pb_recommendation(c,a,model(),[score(wife=.9599)],SHA,None))
        self.assertIsNone(pb_recommendation(c,a,model(),[score(wife=.98),score(score_key="target",rate=1.05)],SHA,None))
        self.assertIsNone(pb_recommendation(c,a,model(),[score(wife=.98,rate=.8)],SHA,None))
    def test_dan_pb_uses_side_accuracy(self):
        a=recommend_options({"tab":"pb","mode":"dan","pool":"rc"})
        v={"category":"rice","candidate_sides":["rice"],"primary":{"family":"rice","raw_dan":25.8},"tiles":["speed"],"od":8.}
        c=chart(analysis=v)
        p=score(wife=.99)
        r=pb_recommendation(c,a,model(),[p],SHA,None)
        self.assertAlmostEqual(r["pb"]["accuracy"],.96)
        self.assertIsNone(pb_recommendation(c,a,model(),[dict(p,od=9.)],SHA,None))
    def test_options(self):
        for a in ({"rate":101},{"pool":"bad"},{"level":"bad"},{"tab":"gain"},{"limit":1000},{"min_rate":110,"max_rate":100},{"min_rate":71},{"min_increase":0},{"max_increase":20},{"min_increase":15,"max_increase":5},{"rate":100,"min_rate":95}):
            with self.assertRaises(ValueError):recommend_options(a)

    def test_installed_dedup_and_paging(self):
        import json
        import sqlite3
        from contextlib import closing
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from tracker.desktop_api import SCHEMA
        from tracker.desktop_charts import LIBRARY_SCHEMA,recommend
        with TemporaryDirectory() as tmp,closing(sqlite3.connect(":memory:")) as db:
            root=Path(tmp).resolve()
            (root/"Songs"/"Pack").mkdir(parents=True)
            db.executescript(SCHEMA)
            for sql in LIBRARY_SCHEMA:db.execute(sql)
            for i in range(7):
                cid="hist"+str(i);key="K"+str(i)
                p=score(score_key="S"+str(i),chart_key=key,library_id=cid,msds={"Overall":25.,"Stream":24.},ssrs={"Overall":25.,"Stream":24.})
                db.execute("INSERT INTO plays VALUES("+",".join("?"*22)+")",(p["score_key"],key,cid,None,None,None,"Pack",p["date_time"],1.,.96,25.,25.,"Stream",None,None,None,1,0,"simulated",0,"history",json.dumps(p)))
                db.execute("INSERT INTO play_charts VALUES(?,?)",(p["score_key"],cid))
            for i,key in enumerate(("new1","new1","new2","new3")):
                cid="candidate"+str(i);rel="Songs/Pack/"+cid+".sm"
                if i!=3:(root/rel).write_text("test")
                c=chart(chart_id=cid,chart_key=key,title=cid,msds={"Overall":25.8+i*.01,"Stream":24.})
                db.execute("INSERT INTO library VALUES(?,?,?,?,?,?,?,?,?)",(cid,key,cid,"Pack","Stream",25.8,"test",rel,json.dumps(c)))
            with patch("tracker.desktop_library_analysis.config_root",return_value=({},root)),patch("tracker.desktop_charts.recommendation_inventory",return_value=({}, {}, False)):
                p=recommend(root/"desktop.db",db,{"limit":1,"played":"unplayed"})
                self.assertEqual(p["total"],2)
                self.assertEqual(len(p["items"]),1)
                self.assertIn(p["items"][0]["chart"]["chart_key"],("new1","new2"))
                q=recommend(root/"desktop.db",db,{"limit":1,"offset":1,"played":"unplayed"})
                self.assertNotEqual(p["items"][0]["chart"]["chart_key"],q["items"][0]["chart"]["chart_key"])


    def test_interval_options_and_relative_increment(self):
        a=recommend_options({"min_rate":95,"max_rate":115,"min_increase":10,"max_increase":15,"tab":"pb","pb_mode":"faster"})
        self.assertEqual((a["min_rate"],a["max_rate"]),(95,115))
        self.assertIsNone(pb_recommendation(chart(analysis_rate=1.05),a,model(),[score(wife=.98)],SHA,None))
        r=pb_recommendation(chart(analysis_rate=1.1),a,model(),[score(wife=.98)],SHA,None)
        self.assertEqual(r["reason"],"higher_rate")
        self.assertIsNone(pb_recommendation(chart(analysis_rate=1.2),a,model(),[score(wife=.98)],SHA,None))
        old=recommend_options({"rate":105})
        self.assertEqual((old["min_rate"],old["max_rate"]),(105,105))

    def test_range_ranks_across_rates_before_paging(self):
        import json
        import sqlite3
        from contextlib import closing
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from tracker.desktop_api import SCHEMA,msd_at_rate,parse_msd_grid,msd_from_grid
        from tracker.desktop_charts import LIBRARY_SCHEMA,recommend
        def raw(base):
            return ":".join(",".join(str(base+(i-3)*2) for _ in range(8)) for i in range(14))
        with TemporaryDirectory() as tmp,closing(sqlite3.connect(":memory:")) as db:
            root=Path(tmp).resolve();(root/"Songs"/"Pack").mkdir(parents=True)
            db.executescript(SCHEMA)
            for sql in LIBRARY_SCHEMA:db.execute(sql)
            for i in range(7):
                cid="hist"+str(i);key="K"+str(i)
                p=score(score_key="S"+str(i),chart_key=key,library_id=cid,msds={"Overall":25.,"Stream":24.},ssrs={"Overall":25.,"Stream":24.})
                db.execute("INSERT INTO plays VALUES("+",".join("?"*22)+")",(p["score_key"],key,cid,None,None,None,"Pack",p["date_time"],1.,.96,25.,25.,"Stream",None,None,None,1,0,"simulated",0,"history",json.dumps(p)))
                db.execute("INSERT INTO play_charts VALUES(?,?)",(p["score_key"],cid))
            data={}
            for i,base in enumerate((24.75,25.75,26.75)):
                cid="candidate"+str(i);rel="Songs/Pack/"+cid+".sm"
                (root/rel).write_text("test")
                data[cid]=(rel,raw(base))
                c=chart(chart_id=cid,chart_key="new"+str(i),title=cid,msds=msd_at_rate(raw(base),1.))
                db.execute("INSERT INTO library VALUES(?,?,?,?,?,?,?,?,?)",(cid,c["chart_key"],cid,"Pack","Stream",base,"test",rel,json.dumps(c)))
                for r in range(70,201,5):
                    self.assertEqual(msd_at_rate(raw(base),r/100),msd_from_grid(parse_msd_grid(raw(base)),r/100))
            with patch("tracker.desktop_library_analysis.config_root",return_value=({},root)),patch("tracker.desktop_charts.recommendation_inventory",return_value=(data,{},False)):
                p=recommend(root/"desktop.db",db,{"min_rate":95,"max_rate":105,"limit":2})
                self.assertEqual(p["total"],3)
                self.assertEqual(p["available_rates"],[95,100,105])
                q=recommend(root/"desktop.db",db,{"min_rate":95,"max_rate":105,"limit":2,"offset":2})
                all_rows=p["items"]+q["items"]
                self.assertEqual(len({x["chart"]["chart_key"] for x in all_rows}),3)
                self.assertEqual({x["chart"]["chart_id"]:x["chart"]["analysis_rate"] for x in all_rows},{"candidate0":1.05,"candidate1":1.,"candidate2":.95})


    def test_updated_training_bands_inclusive(self):
        expected={"native":{"comfortable":(-1.5,-.5),"progressive":(.1,1.2),"challenge":(1.25,2.)},
                  "dan":{"comfortable":(-1.5,-1.),"progressive":(.1,.5),"challenge":(.75,1.)}}
        self.assertEqual(TRAINING_BANDS,expected)
        for mode,bands in expected.items():
            anchor=25. if mode=="native" else 10.
            for level,(lo,hi) in bands.items():
                a=recommend_options({"mode":mode,"level":level})
                for delta,accepted in ((lo,True),(hi,True),((lo+hi)/2,True),(lo-.001,False),(hi+.001,False)):
                    with self.subTest(mode=mode,level=level,delta=delta):
                        difficulty=anchor+delta
                        c=chart(msds={"Overall":difficulty}) if mode=="native" else chart(analysis={
                            "category":"rice","candidate_sides":["rice"],
                            "primary":{"family":"rice","raw_dan":difficulty},"tiles":["speed"]})
                        self.assertEqual(training_recommendation(c,a,model(anchor)) is not None,accepted)


    def test_higher_rate_accuracy_thresholds_by_metric(self):
        from tracker.desktop_charts import higher_rate_min_previous
        for pool in ("rc","speed","stamina","jack","tech","ln"):
            a=recommend_options({"tab":"pb","mode":"dan","pool":pool,"pb_mode":"faster","rate":105})
            self.assertEqual(higher_rate_min_previous(a),.97 if pool=="ln" else .98)
            family="ln" if pool=="ln" else "rice"
            tiles=[pool] if pool not in ("rc","ln") else ["speed"]
            c=chart(analysis_rate=1.05,analysis={"category":family,"candidate_sides":[family],
                "primary":{"family":family,"raw_dan":25.8},"tiles":tiles,"od":8.})
            # ScoreV1: 2% or 3% miss. ScoreV2: all judgments are max/miss.
            side="ln" if family=="ln" else "rc"
            n=3 if side=="ln" else 2
            for misses,accepted in ((n,True),(n+1,False)):
                p=score(wife=.999,category=family,dan_sides=[side],dan_tiles=tiles,
                    side_judgments={side:[0,100-misses,0,0,0,0,misses]})
                self.assertEqual(pb_recommendation(c,a,model(),[p],SHA,None) is not None,accepted)
        a=recommend_options({"tab":"pb","pb_mode":"faster","rate":105})
        self.assertEqual(higher_rate_min_previous(a),.96)
        c=chart(analysis_rate=1.05)
        p=score(wife=.96)
        for target,accepted in ((.95,True),(.9499,False)):
            m=model()
            m["by_rate"]["base"][0]["median"]=target
            self.assertEqual(pb_recommendation(c,a,m,[p],SHA,None) is not None,accepted)


    def test_gain_options_and_target(self):
        from tracker.desktop_contributions import gain_candidate
        a=recommend_options({"tab":"ssr_gain","mode":"native"})
        self.assertEqual(gain_candidate(chart(),a,model())["target_accuracy"],.98)
        self.assertIsNone(gain_candidate(chart(analysis_rate=.8),a,model()))
        with self.assertRaises(ValueError):recommend_options({"tab":"dan_gain","mode":"native"})
        with self.assertRaises(ValueError):recommend_options({"tab":"dan_gain","mode":"dan","pool":"hybrid_rc"})

    def test_native_counterfactual_uses_pb_selection(self):
        from tracker.desktop_contributions import native_gain_context,native_counterfactual
        from tracker.ssr import SKILLSETS
        values={k:25. for k in SKILLSETS}
        row={"chart_key":"K","score_key":"old","rate":1.,"date_time":"2026-11-01 00:00:00",
             "calc_version":527,"ssr_norm_percent":.96,"stored_ssrs":values,"valid":True,
             "no_chord_cohesion":True,"grade":"Tier01"}
        context=native_gain_context({"calc_version":527,"native":[row]},"Overall")
        self.assertIsNone(native_counterfactual(context,chart(),.95,{k:40. for k in SKILLSETS},"Overall"))
        after=native_counterfactual(context,chart(),.98,{k:40. for k in SKILLSETS},"Overall")
        self.assertGreater(after,context[3])
        self.assertEqual(context[0]["K"][1.][0].score_key,"old")

    def test_dan_counterfactual_uses_family_and_floor(self):
        from tracker.desktop_contributions import dan_gain_context,dan_counterfactual
        from tracker.player_dan import aggregate_side
        clears=[];variants={}
        for i in range(5):
            k="K"+str(i);v="V1:"+format(i,"064x")+":single";variants[k]=v
            clears.append({"score_key":k,"chart_key":k,"family_key":k,"rate":1.,"side":"rc",
                           "credited_dan":10.,"tiles":["speed"]})
        r=aggregate_side(clears,"rc")
        profile={"calculated_ratings":{"rc":r,"ln":None},"final_ratings":{"rice":{"final_raw":10.,"verified_clear_raw":None}}}
        context=dan_gain_context({"dan":clears},profile,variants,"rice")
        c=chart(chart_key="new",analysis={"tiles":["speed"]})
        self.assertGreater(dan_counterfactual(context,c,"V1:"+"a"*64+":single",12.,"rice"),10.)
        self.assertIsNone(dan_counterfactual(context,c,variants["K0"],9.,"rice"))
        self.assertIsNone(dan_counterfactual((context[0],context[1],20.,20.),c,"V1:"+"a"*64+":single",12.,"rice"))
        self.assertEqual(len(context[0]),5)


    def test_dan_gain_context_rejects_incomplete_evidence(self):
        from tracker.desktop_contributions import dan_gain_context
        from tracker.player_dan import aggregate_side
        rows=[{"score_key":str(i),"chart_key":str(i),"family_key":str(i),"rate":1.,"side":"rc",
               "credited_dan":10.,"tiles":["speed"]} for i in range(5)]
        variants={str(i):"V1:"+format(i,"064x")+":single" for i in range(5)}
        profile={"calculated_ratings":{"rc":aggregate_side(rows,"rc"),"ln":None},
                 "final_ratings":{"rice":{"final_raw":10.,"verified_clear_raw":None}}}
        with self.assertRaises(ValueError):dan_gain_context({"dan":rows[:-1]},profile,variants,"rice")
        with self.assertRaises(ValueError):dan_gain_context({"dan":rows},profile,{},"rice")
        profile["final_ratings"]["rice"]["final_raw"]=11.
        with self.assertRaises(ValueError):dan_gain_context({"dan":rows},profile,variants,"rice")

    def test_native_gain_depth_options(self):
        for depth in ("quick","deep"):
            self.assertEqual(recommend_options({"tab":"ssr_gain","gain_depth":depth})["gain_depth"],depth)
        for a in ({"tab":"training","gain_depth":"deep"},{"tab":"ssr_gain","gain_depth":"invalid"},
                  {"tab":"dan_gain","mode":"dan","gain_depth":"quick"}):
            with self.assertRaises(ValueError):recommend_options(a)

    def test_native_gain_model_options(self):
        for model in ("dominant","selected","hybrid"):
            self.assertEqual(recommend_options({"tab":"ssr_gain","gain_model":model})["gain_model"],model)
        for a in ({"tab":"training","gain_model":"dominant"},{"tab":"ssr_gain","gain_model":"invalid"}):
            with self.assertRaises(ValueError):recommend_options(a)

    def test_hybrid_overall_only(self):
        with self.assertRaises(ValueError):recommend_options({"tab":"ssr_gain","pool":"Stream","gain_model":"hybrid"})

    def test_native_geometry_policy(self):
        for mode in ("auto","exact"):
            self.assertEqual(recommend_options({"tab":"ssr_gain","gain_geometry":mode})["gain_geometry"],mode)
        for args in ({"tab":"training","gain_geometry":"auto"},{"tab":"ssr_gain","gain_geometry":"unknown"}):
            with self.assertRaises(ValueError):recommend_options(args)
