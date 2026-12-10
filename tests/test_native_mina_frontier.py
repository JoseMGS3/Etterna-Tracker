import unittest
from scripts.native_mina_export import SKILLS
from scripts.native_mina_personal_frontier import estimate,blend,neighbors
from scripts.native_mina_probability_v2 import quantile

def candidate(overall=26.,jack=20.,key="target",rate=1.):
    v=dict.fromkeys(SKILLS,25.)
    v.update(Overall=overall,JackSpeed=jack)
    return {"chart_key":key,"msds":v,"rate":rate}

def model(n=10,actual=.94,ssr=25.):
    x=tuple(candidate()["msds"][k] for k in SKILLS)
    records=[(x,actual,str(i),str(i)) for i in range(n)]
    return {("base",26):records},{str(i):{"ssrs":dict.fromkeys(SKILLS,ssr)} for i in range(n)}

class FrontierTests(unittest.TestCase):
    def test_local_distribution_and_frontier_witness(self):
        p=candidate();m=model()
        r=estimate(m,p)
        self.assertEqual(r["keys"],10)
        self.assertAlmostEqual(r["effective_keys"],10)
        self.assertAlmostEqual(r["median"],.94)
        self.assertEqual(r["witnesses"],10)
        harder=estimate(m,candidate(overall=26.75))
        self.assertIsNotNone(harder)
        self.assertEqual(harder["witnesses"],0)
        self.assertIsNone(estimate(m,candidate(jack=24.)))

    def test_distinct_keys_and_rate_support(self):
        m=model(n=8)
        self.assertIsNone(estimate(m,candidate(key="0")))
        self.assertIsNone(estimate(m,candidate(rate=1.2)))
        m[0][("base",26)]*=3
        self.assertEqual(len(neighbors(m,candidate())),8)

    def test_proxy_pb_and_missing_evidence(self):
        m=model();baseline=dict.fromkeys(SKILLS,25.)
        r=estimate(m,candidate(),baseline)
        self.assertGreater(r["proxy"],0)
        self.assertAlmostEqual(r["proxy_observed_mass"],1.)
        self.assertEqual(estimate(m,candidate(),baseline,pb=.95)["proxy"],0.)
        m[1]["0"]={}
        self.assertAlmostEqual(estimate(m,candidate(),baseline)["proxy_observed_mass"],.9)

    def test_blend_preserves_mass_and_base(self):
        local=estimate(model(),candidate());base=[(.88,1.)]
        dist,w=blend(base,local)
        self.assertAlmostEqual(w,.5)
        self.assertAlmostEqual(sum(p for _,p in dist),1.)
        self.assertEqual(base,[(.88,1.)])
        self.assertAlmostEqual(sum(p for y,p in dist if y>=.9),.5)
        self.assertGreaterEqual(quantile(dist,.9),.94)
