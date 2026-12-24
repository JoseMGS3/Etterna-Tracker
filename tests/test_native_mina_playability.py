import unittest
from scripts.native_mina_export import SKILLS
from scripts.native_mina_playability import assess,diverse,training,rate_band

def candidate(msd=26.,jack=20.,ck="target",rate=1.):
    x=dict.fromkeys(SKILLS,25.)
    x.update(Overall=msd,JackSpeed=jack)
    return {"msds":x,"chart_key":ck,"analysis_rate":rate,"rate":rate}

def pool(actual=.95,n=10):
    x=tuple(candidate()["msds"][k] for k in SKILLS)
    return {("base",26):[(x,actual,str(i),str(i)) for i in range(n)]}

class PlayabilityTests(unittest.TestCase):
    def test_supported_and_harder_secondary_axis(self):
        p=candidate()
        self.assertTrue(assess(pool(),p,"comfort")["admitted"])
        d=assess(pool(),candidate(jack=23.),"balanced")
        self.assertFalse(d["admitted"])
        self.assertEqual(d["reason"],"no_successful_full_vector_witnesses")
        self.assertFalse(assess(pool(),candidate(msd=29.),"balanced")["admitted"])

    def test_low_accuracy_and_insufficient_independent_maps(self):
        self.assertFalse(assess(pool(.88),candidate(),"challenge")["admitted"])
        self.assertFalse(assess(pool(n=7),candidate(),"balanced")["admitted"])
        self.assertFalse(assess(pool(n=8),candidate(ck="0"),"balanced")["admitted"])
        self.assertFalse(assess(pool(),candidate(rate=1.2),"balanced")["admitted"])
        p=pool();p[("base",26)]*=3
        self.assertEqual(assess(p,candidate(),"balanced")["keys"],10)

    def test_weighted_share_and_policy(self):
        p=pool(.91)
        self.assertTrue(assess(p,candidate(),"balanced")["admitted"])
        self.assertFalse(assess(p,candidate(),"comfort")["admitted"])
        self.assertFalse(assess(p,{"msds":{},"rate":1.},"balanced")["admitted"])

    def test_diversity_prefers_new_keys_and_other_skillsets(self):
        def row(k,skill,rate,r):return {"chart":{"chart_key":k,"dominant":skill,"analysis_rate":rate},"rank":r}
        a=[row("a","Stream",1.,0),row("a","Stream",1.05,1),row("b","Stream",1.,2),row("c","Technical",1.,9)]
        self.assertEqual([e["chart"]["chart_key"] for e in diverse(a,3,lambda e:e["rank"])],["a","c","b"])
        self.assertEqual(len(diverse(a,4,lambda e:e["rank"])),4)
        self.assertEqual(diverse(a,0,lambda e:e["rank"]),[])

    def test_nominal_rate_band(self):
        from scripts.native_mina_export import f32
        self.assertEqual(rate_band(f32(.95)),rate_band(.95))
        self.assertEqual(rate_band(f32(1.05)),rate_band(1.05))
        self.assertEqual(rate_band(.9),"slow")
        self.assertEqual(rate_band(1.1),"fast")

class RoutingTests(unittest.TestCase):
    def test_opt_in_filters_and_default_routing(self):
        from tracker.desktop_api import dispatch
        a={"tab":"ssr_gain","mode":"native","pool":"Overall","gain_model":"expected"}
        for options in ({}, {"expected_accuracy":"continuous"}, {"expected_playability":"balanced"}):
            with self.assertRaisesRegex(ValueError, "Unavailable in the public edition"):
                dispatch("db", "recommended", dict(a, **options))
