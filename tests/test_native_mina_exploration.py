import unittest
from scripts.native_mina_exploration import factorial_summary,compare,case_summary,adaptive_reference,ranked


def entry(cid,key,gain,point,rate=1.,unknown=0.):
    v={"expected_gain":gain,"conditional_expected_gain":gain/(1-unknown),"unresolved_mass":unknown}
    return {"chart":{"chart_id":cid,"chart_key":key,"analysis_rate":rate,"msd":26.},
            "category":"new_chart","goal":.95,"pb":None,
            "models":{"logit":{"levels":{"5":dict(v,expected_gain=gain+.01),
                         "9":dict(v,expected_gain=gain+.001),"19":v},
                         "errors":{},"p10":.9,"p90":.99}},
            "point_projection":{"expected_gain":point}}


class ExplorationTests(unittest.TestCase):
    def test_factorial_scores_same_union_and_groups_chart_keys(self):
        a=entry("a","x",.3,.1,unknown=.02)
        b=entry("b","y",.1,.4)
        c=entry("c","z",.2,.2)
        f=factorial_summary([a,b],[b,c],"logit",2)
        self.assertTrue(f["passed"])
        self.assertEqual(f["overlap"],1)
        self.assertEqual(f["union_size"],3)
        self.assertEqual(f["cells"]["rating_first:point_gain"]["top10"][0]["chart_id"],"b")
        self.assertEqual(f["cells"]["rating_first:known_gain"]["top10"][0]["chart_id"],"a")
        self.assertEqual(f["rows"][0]["unresolved_mass"],.02)
        self.assertEqual(len(ranked([dict(f["rows"][0]),dict(f["rows"][0],rate=.95)],"known_gain",True)),1)

    def test_factorial_rejects_partial_or_failed_evaluation(self):
        a=entry("a","x",.3,.1)
        b=entry("b","y",.1,.4)
        del b["point_projection"]
        self.assertFalse(factorial_summary([a],[b],"logit",1)["passed"])
        self.assertFalse(factorial_summary([a],[a],"logit",2)["passed"])

    def test_non_nested_comparison_and_exact_common_scores(self):
        def r(cid,key,g):return {"chart_id":cid,"rate":1.,"chart_key":key,"target":.95,
                                 "known_gain":g,"unresolved_mass":0.,"conditional_gain":g}
        a,b,c=r("a","x",.2),r("b","y",.1),r("c","z",.3)
        x={"budget":2,"rows":[a,b],"top10_grouped":[a,b]}
        y={"budget":3,"rows":[c,a],"top10_grouped":[c,a]}
        result=compare(x,y)
        self.assertEqual((result["common"],result["new_identities"],result["dropped_identities"]),(1,1,1))
        self.assertAlmostEqual(result["best_known_gain_change"],.1)
        self.assertEqual(result["changed_common_scores"],[])
        y["rows"]=[c,dict(a,known_gain=.21)]
        self.assertEqual(compare(x,y)["changed_common_scores"],[["a",1.]])

    def test_adaptive_replay_uses_only_refined_pool(self):
        entries=[entry(str(i),str(i),.1*i,.1) for i in range(12)]
        r=adaptive_reference(entries,"logit")
        self.assertEqual(r["paired"],12)
        self.assertEqual(sum(r["adaptive_levels"].values()),12)
        self.assertLess(r["adaptive_levels"]["19"],12)
        self.assertAlmostEqual(r["fixed9"]["mean_abs_error"],.001)
        entries[0]["models"]["logit"]["errors"]["5"]="failed"
        self.assertIsNone(adaptive_reference(entries,"logit"))
