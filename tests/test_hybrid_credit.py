import unittest
from copy import deepcopy
from tracker.hybrid_credit import hybrid_targets,evaluate_hybrid_sides
from tracker.theoretical_credit import UPSTREAM_REVISION


def half(family,raw,label):
    return {"family":family,"raw_dan":raw,"label":label,"boundary":None}


def fixture(*,hold=.40,effective=.38,rate=1.,od=8.5,sections=None,played_primary="ln"):
    rice=half("rice",8.02,"8")
    ln=half("ln",9.1,"9")
    base={"upstream_revision":UPSTREAM_REVISION,"rate":1.,"od":od,
          "category":"hybrid","hybrid":True,"primary":ln,"rice":rice,"ln":ln,
          "tile_base":{"policy":"upstream_lean_base_v1","classification":{
              "keyCount":4,"lnRatio":hold,"lnEffectiveRatio":effective,
              **({"lnSections":sections} if sections is not None else {})}}}
    row=base if rate==1 else dict(base,rate=rate,primary=ln if played_primary=="ln" else rice)
    return {"reference_od":od,"rate_verdicts":{"1":base}},row


def sides(v,r):
    p,t,rejected=hybrid_targets(v,r)
    return p,{a["side"]:a for a in t},rejected


class HybridCreditTests(unittest.TestCase):
    def test_primary_identity_at_1x_not_largest_raw_dan(self):
        v,r=fixture()
        p,t,rejected=sides(v,r)
        self.assertEqual(p,"rc")
        self.assertEqual(t["rc"]["raw_dan"],8.02)
        self.assertNotIn("ln",t)
        self.assertIn("ln",rejected)
        v,r=fixture(hold=.50,effective=.45)
        p,t,rejected=sides(v,r)
        self.assertEqual(p,"ln")
        self.assertEqual(t["rc"]["role"],"secondary")
        self.assertEqual(t["ln"]["raw_dan"],9.1)

    def test_secondary_ln_uses_sections_and_exact_gates(self):
        section={"version":1,"noteShare":.30,"rawDan":8.52,"label":"9"}
        v,r=fixture(sections=section)
        p,t,rejected=sides(v,r)
        self.assertEqual(p,"rc")
        self.assertEqual(t["ln"]["difficulty_source"],"ln_sections")
        self.assertEqual(t["ln"]["raw_dan"],8.52)
        for bad in (dict(section,version=2),dict(section,noteShare=.2999),
                    dict(section,rawDan=8.51)):
            v,r=fixture(sections=bad)
            self.assertNotIn("ln",sides(v,r)[1])
        v,r=fixture(hold=.3499,sections=section)
        self.assertNotIn("ln",sides(v,r)[1])

    def test_secondary_rate_and_od_constraints(self):
        for rate in (1.5,.75):
            v,r=fixture(rate=rate,hold=.5,effective=.45)
            self.assertIn("rc",sides(v,r)[1])
        for rate in (.9,1.25,3.):
            v,r=fixture(rate=rate,hold=.5,effective=.45)
            self.assertNotIn("rc",sides(v,r)[1])
        v,r=fixture(rate=1.5,played_primary="rice",
                    sections={"version":1,"noteShare":.8,"rawDan":12.,"label":"12"})
        self.assertNotIn("ln",sides(v,r)[1])
        v,r=fixture(hold=.5,effective=.45,od=6.)
        p,t,rejected=sides(v,r)
        self.assertNotIn("ln",t)
        self.assertIn("rc",t)
        self.assertEqual(rejected["ln"],"reference OD below side floor")

    def test_two_independent_judges_and_separate_credit(self):
        v,r=fixture(hold=.5,effective=.45)
        common={"status":"simulated","upstream_revision":UPSTREAM_REVISION,
                "player_dan_credit":None,"rate":1.,"od":8.5}
        ln=dict(common,chart_category="hybrid",accuracy_mode="stable-scorev2",
                total_judgments=150,accuracy_v2_percent=97.,accuracy_v1_percent=94.)
        rice=dict(common,chart_category="rice",accuracy_mode="stable",
                  total_judgments=100,accuracy_v1_percent=100.,accuracy_v2_percent=98.)
        class Judge:
            calls=[]
            def judge(self,request):
                self.calls.append(request["chart_category"])
                return rice
            def rice_tiles(self,base,played,*,hybrid_rice_side=False):
                assert hybrid_rice_side
                return {"primary_tile":"tech","secondary_tiles":["speed"],"jack_damping":False}
        request={"chart_category":"hybrid","rate":1.,"od":8.5}
        judge=Judge()
        result=evaluate_hybrid_sides(v,r,request,ln,judge,exclusion_reason="Left")
        self.assertEqual(judge.calls,["rice"])
        self.assertEqual(result["primary_side"],"ln")
        self.assertEqual(result["sides"]["ln"]["simulation"]["total_judgments"],150)
        self.assertEqual(result["sides"]["rc"]["simulation"]["total_judgments"],100)
        self.assertAlmostEqual(result["sides"]["ln"]["credit_formula"]["theoretical_dan_credit"],9.1)
        self.assertAlmostEqual(result["sides"]["rc"]["credit_formula"]["theoretical_dan_credit"],9.52)
        self.assertEqual(result["sides"]["rc"]["rice_tile_evidence"]["secondary_tiles"],[])
        for item in [result,*result["sides"].values()]:
            self.assertIsNone(item["player_dan_credit"])
            self.assertFalse(item["credit_eligible"])
        self.assertEqual(request["chart_category"],"hybrid")
        with self.assertRaises(ValueError):
            evaluate_hybrid_sides(v,r,dict(request,partial_note_indices=[0]),ln,judge)

    def test_missing_base_analysis_does_not_guess_side(self):
        v,r=fixture()
        r["tile_base"]=None
        with self.assertRaises(ValueError):
            hybrid_targets(v,r)


class HybridSectionAuditTests(unittest.TestCase):
    def test_missing_sections_are_not_rated_from_whole_chart(self):
        v,r=fixture()
        v["ln_window_audit"]={"kept_notes":99}
        self.assertIn("upstream primary",sides(v,r)[2]["ln"])
        r["primary"]=r["rice"]
        self.assertIn("100 required",sides(v,r)[2]["ln"])
        v["ln_window_audit"]["kept_notes"]=100
        self.assertIn("no upstream LN table rating",sides(v,r)[2]["ln"])
        self.assertNotIn("ln",sides(v,r)[1])
        self.assertIn("rc",sides(v,r)[1])

    def test_invalid_section_proof_never_credits(self):
        for fields in ({"version":True},{"noteShare":1.01},{"noteShare":float("nan")},{"label":" "}):
            section={"version":1,"noteShare":.5,"rawDan":9.,"label":"9"}
            section.update(fields)
            self.assertNotIn("ln",sides(*fixture(sections=section))[1])

    def test_insufficient_section_share_explained_even_without_rating(self):
        v,r=fixture()
        r["primary"]=r["rice"]
        v["ln_window_audit"]={"kept_notes":154,"total_notes":719,"note_share":.2142}
        self.assertEqual(sides(v,r)[2]["ln"],"LN section note share below 30 percent")
        self.assertNotIn("ln",sides(v,r)[1])
