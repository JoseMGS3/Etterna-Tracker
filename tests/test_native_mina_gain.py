import unittest
from scripts.native_mina_gain import counterfactual,check_matrix
from scripts.native_mina_rating import select_all
from scripts.native_mina_export import SKILLS
from scripts.native_mina_normalizer import POLICY

def row(id,rate,goal,value):
    return {"score_key":id,"chart_key":"X1","rate":rate,"goal":goal,"calc_version":527,
            "valid":True,"no_cc":True,"failed":False,"pb":True,"values":{k:value for k in SKILLS}}

class GainTests(unittest.TestCase):
    def test_replaces_pb_without_mutating_snapshot(self):
        scores=[row("a",1.,.94,20.),row("b",1.1,.94,25.)]
        selected=select_all(scores)
        result=counterfactual(scores,selected,"X1",1.,.98,{k:30. for k in SKILLS})
        self.assertEqual(result["status"],"projected")
        self.assertTrue(result["selected"])
        self.assertGreater(result["delta"]["Overall"],0)
        self.assertTrue(scores[0]["pb"])
        self.assertEqual(counterfactual(scores,selected,"X1",1.,.9,{k:30. for k in SKILLS})["status"],"not_pb_improvement")

    def test_new_rate_and_low_ssr_not_selected(self):
        scores=[row("a",1.,.94,20.),row("b",1.1,.94,25.)]
        r=counterfactual(scores,select_all(scores),"X1",1.2,.96,{k:10. for k in SKILLS})
        self.assertFalse(r["selected"]);self.assertEqual(r["delta"]["Overall"],0.)

    def test_matrix_gate(self):
        m={"token":"t","cases":[{"chart_key":"X1"}]}
        r={"kind":"native_mina_6o4_matrix","token":"t","manifest_sha256":"m","engine_sha256":"e","export_sha256":"x",
           "policy":POLICY,"passed":True,"ssr_exact":1,"ssr_attempted":1,
           "rows":[{"chart_key":"X1","status":"compared","serialized_rows_exact":True,
                    "geometry":{"absolute_times_exact":True},"msd_representation":"cache"}]}
        self.assertIn("X1",check_matrix(r,m,"m","e","x"))
        with self.assertRaises(ValueError):check_matrix(r,m,"m","changed","x")
        with self.assertRaises(ValueError):check_matrix(dict(r,passed=False),m,"m","e","x")
        with self.assertRaises(ValueError):check_matrix(r,m,"m","e","different-export")

    def test_counterfactual_checks_all_baseline_variants(self):
        from scripts.native_mina_rating import selection_variants
        a=row("a",1.,.94,30.);b=row("b",1.1,.94,20.);c=row("c",1.2,.94,20.)
        c["values"]["Stream"]=19.
        variants=selection_variants([a,b,c])
        result=counterfactual([a,b,c],variants[0],"X1",1.3,.98,{k:40. for k in SKILLS},variants=variants)
        self.assertTrue(result["selected"])
        self.assertEqual(result["status"],"projected")
