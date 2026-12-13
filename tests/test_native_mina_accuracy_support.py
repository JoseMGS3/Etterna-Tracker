import unittest
from unittest.mock import patch
from scripts import native_mina_accuracy_support as a
from scripts import native_mina_low_accuracy as low
from scripts.native_mina_export import SKILLS,f32

def query(x=25.,rate=1.):
    return {"msds":dict.fromkeys(SKILLS,x),"rate":rate,"dominant":"JackSpeed"}

def neighbors(n=6):
    return {"base":[(tuple([24.5 if i%2 else 25.5]*7),.9+i*.001,
                     f"key{i}",f"score{i}","Technical") for i in range(n)]}

class AccuracySupportTests(unittest.TestCase):
    def test_cross_dominant_independent_neighbors(self):
        r=a.vector_estimate(neighbors(),query())
        self.assertIsNotNone(r)
        self.assertEqual(r["keys"],6)
        self.assertAlmostEqual(r["effective_keys"],6)
        self.assertEqual(r["dominant_neighbors"],{"Technical":6})
        self.assertAlmostEqual(r["goal"],.9025)

    def test_support_gates(self):
        self.assertIsNone(a.vector_estimate(neighbors(5),query()))
        self.assertIsNone(a.vector_estimate(neighbors(),query(rate=1.2)))
        self.assertIsNone(a.vector_estimate(neighbors(),query(x=26.)))
        duplicate={"base":[(v,y,"same",score,skill) for v,y,key,score,skill in neighbors()["base"]]}
        self.assertIsNone(a.vector_estimate(duplicate,query()))
        invalid=query()
        invalid["msds"]["JackSpeed"]=float("nan")
        self.assertIsNone(a.vector_estimate(neighbors(),invalid))

    def test_cascade_preserves_v3_and_continuous_priority(self):
        with patch.object(a,"hybrid",return_value={"median":.95}),patch.object(a,"continuous_estimate") as c,patch.object(a,"vector_estimate") as v:
            values,source,_=a.predict(({}, {}, {}),query(),all_models=False)
            self.assertEqual(source,"v3")
            self.assertEqual(values["v3"],.95)
            c.assert_not_called();v.assert_not_called()
        with patch.object(a,"hybrid",return_value=None),patch.object(a,"continuous_estimate",return_value=.91),patch.object(a,"vector_estimate") as v:
            values,source,_=a.predict(({}, {}, {}),query(),all_models=False)
            self.assertEqual(source,"continuous")
            self.assertEqual(values["continuous"],.91)
            v.assert_not_called()
        with patch.object(a,"hybrid",return_value=None),patch.object(a,"continuous_estimate",return_value=None),patch.object(a,"vector_estimate",return_value={"goal":.89}):
            values,source,_=a.predict(({}, {}, {}),query(),all_models=False)
            self.assertEqual(source,"multidimensional")
            self.assertEqual(values["multidimensional"],.89)

    def test_calibration_never_borrows_when_not_ready(self):
        self.assertFalse(a.ready([]))
        self.assertFalse(a.ready([{"chart_key":"same"}]*100))
        self.assertTrue(a.ready([{"chart_key":str(i)} for i in range(50)]))
        self.assertIsNone(a.probability(.93,{},[],None))

    def test_metrics_on_paired_not_different_populations(self):
        rows=[{"v3":.95,"continuous":.92,"multidimensional":.94,"fallback":.95,
               "cascade":.95,"source":"v3","actual":.94,"models":{}},
              {"v3":None,"continuous":.90,"multidimensional":.91,"fallback":.90,
               "cascade":.90,"source":"continuous","actual":.89,"models":{}}]
        r=a.summarize(rows)
        self.assertEqual(r["paired"]["continuous"]["v3"]["n"],1)
        self.assertEqual(r["new_support"]["continuous"]["n"],1)
        self.assertEqual(r["cascade"]["n"],2)

class LowAccuracyTests(unittest.TestCase):
    def test_float32_boundary(self):
        self.assertEqual(low.band(f32(.8)),"exact_80")
        self.assertEqual(low.band(f32(.8001)),"above_80")
        self.assertEqual(low.band(f32(.7999)),"70_to_80")

    def test_explicit_zero_is_not_missing_xml(self):
        from types import SimpleNamespace
        base={"goal":f32(.79),"calc_version":527,"valid":True,"no_cc":True,
              "failed":False,"pb":True,"values":dict.fromkeys(SKILLS,0.)}
        one=dict(base,score_key="one",ssr_source="xml_loader_default_zero")
        two=dict(base,score_key="two",ssr_source="saved_xml")
        three=dict(base,score_key="three",ssr_source="saved_xml",values=dict.fromkeys(SKILLS,10.))
        r=low.score_inventory([one,two,three],SimpleNamespace(variants=[{"x":[three]}]))["70_to_80"]
        self.assertEqual(r["xml_default_zero"],1)
        self.assertEqual(r["explicit_zero_ssr"],1)
        self.assertEqual(r["explicit_positive_ssr"],1)
        self.assertEqual(r["selected_in_all_variants"],1)

    def test_parity_reports_rejections_and_mismatch(self):
        saved={"values":dict.fromkeys(SKILLS,10.)}
        self.assertEqual(low.parity(saved,{"status":"engine_rejected"})["status"],"unavailable")
        self.assertTrue(low.parity(saved,{"status":"computed","values":dict.fromkeys(SKILLS,10.005)})["within_tolerance"])
        self.assertFalse(low.parity(saved,{"status":"computed","values":dict.fromkeys(SKILLS,10.1)})["within_tolerance"])

    def test_existing_counterfactual_guard_still_rejects_low_goal(self):
        from scripts.native_mina_gain import counterfactual
        with self.assertRaisesRegex(ValueError,"Unsupported gain rate/goal"):
            counterfactual([],{},"test",1.,.7999,dict.fromkeys(SKILLS,1.))
