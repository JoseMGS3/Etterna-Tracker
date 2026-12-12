import unittest
from tracker.desktop_insights import build_personal_model,estimate_personal,model_dan_accuracy
from tracker.desktop_charts import compare_dan_score

def play(i,**patch):
    p={"score_key":str(i),"chart_key":"C"+str(i),"library_id":"L"+str(i),"date_time":"2026-12-01 12:00:00",
       "rate":1.0,"wife":.97,"ssr":25.,"ssrs":{"Stream":24.},"msds":{"Overall":25.,"Stream":24.},
       "dominant":"Stream","modifiers":"","status":"simulated","grade":"Tier01","wife_grade":"AA",
       "category":"rice","od":8.,"note_count":10,"holds":0,"side_judgments":{"rc":[0,8,1,1,0,0,0]},
       "dan_sides":["rc"],"dan_detail":{"rc":{"raw":8.2,"credit":7.8}},"dan_tiles":["speed","tech"]}
    p.update(patch);return p

class PersonalTests(unittest.TestCase):
    def test_support_and_independent_maps(self):
        rows=[play(i) for i in range(6)]+[play(0,score_key="retry",wife=.99)]
        m=build_personal_model(rows)
        self.assertEqual(m["native"]["Overall"]["maps"],6)
        self.assertEqual(m["native"]["Overall"]["observations"],7)
        self.assertEqual(m["native"]["Overall"]["anchor"],25.)
        self.assertEqual(m["native"]["Overall"]["curve"][0]["maps"],6)
        self.assertEqual(m["pb"][("L0",1.)]["attempts"],2)
        self.assertEqual(m["pb"][("L0",1.)]["best_wife"]["wife"],.99)
        self.assertIsNotNone(estimate_personal(m["native"]["Overall"],25.,1.))
        self.assertIsNone(estimate_personal(m["native"]["Overall"],25.,1.5))
        self.assertIsNone(estimate_personal(m["native"]["Overall"],25.1,1.))
        self.assertEqual(m["dan"]["speed"]["maps"],6)
        self.assertEqual(m["dan"]["tech"]["maps"],0)
    def test_exclusion_and_sparse(self):
        rows=[play(1),play(2,library_id=None),play(3,modifiers="NoHolds"),play(4,status="simulated_ambiguous_variant"),play(5,date_time="2024-01-01 00:00:00")]
        m=build_personal_model(rows)
        self.assertEqual(m["eligible_dated_plays"],2)
        self.assertEqual(m["recent_plays"],1)
        self.assertIsNone(m["native"]["Overall"]["anchor"])
        self.assertIsNone(m["native"]["Overall"]["curve"][0]["median"])
        self.assertEqual(len(m["pb"]),2)
    def test_side_counts_not_primary_accuracy(self):
        p=play(1,category="hybrid",holds=2,dan_sides=["rc","ln"],side_judgments={"rc":[0,8,1,1,0,0,0],"ln":[0,12,0,0,0,0,0]},
            dan_detail={"rc":{"raw":8.2,"credit":7.8},"ln":{"raw":9.1,"credit":8.8}},accuracy_v2=10)
        self.assertEqual(model_dan_accuracy(p,"ln"),1.)
        m=build_personal_model([p])
        self.assertEqual(m["dan"]["hybrid_ln"]["maps"],1)
        self.assertEqual(m["dan"]["ln"]["maps"],0)
        self.assertEqual(m["dan"]["speed"]["maps"],0)
        p["side_judgments"]["ln"][1]=11
        self.assertIsNone(model_dan_accuracy(p,"ln"))
    def test_parity(self):
        sha="a"*64;p=play(1,variant_key="V1:"+sha+":0")
        v={"od":8.,"category":"rice","rice":{"raw_dan":8.2},"tiles":["speed","tech"]}
        self.assertEqual(compare_dan_score(p,v,sha)[0],"match")
        self.assertEqual(compare_dan_score(p,dict(v,tiles=[]),sha)[0],"raw_only")
        self.assertEqual(compare_dan_score(p,dict(v,tiles=["tech","speed"]),sha)[0],"mismatch")
        self.assertEqual(compare_dan_score(p,dict(v,rice={"raw_dan":8.3}),sha)[0],"mismatch")
        self.assertEqual(compare_dan_score(p,dict(v,od=9.),sha)[0],"uncomparable")
        self.assertEqual(compare_dan_score(p,dict(v,category="ln",rice=None),sha)[0],"mismatch")
        self.assertEqual(compare_dan_score(dict(p,dan_sides=[]),v,sha)[0],"uncomparable")
        self.assertEqual(compare_dan_score(p,v,"b"*64)[0],"uncomparable")
