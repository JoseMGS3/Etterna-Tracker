import unittest
from scripts.native_mina_audit import normalized_heads_to_rows,compare,SKILLS,verify_info,SCHEMA,REV

class NativeMinaAuditTests(unittest.TestCase):
    def test_diagnostic_rows(self):
        self.assertEqual(normalized_heads_to_rows([(2,125,400),(0,-50,None),(1,-50,100)]),[[3,0.],[4,.175]])
    def test_bad_geometry(self):
        for notes in ([],[(0,0,None),(0,0,None)],[(4,1,None)],[(0,2,1)],[(0,1.5,None)]):
            with self.assertRaises(ValueError):normalized_heads_to_rows(notes)
    def test_comparison(self):
        a={k:10. for k in SKILLS}
        self.assertTrue(compare(a,dict(a,Stream=10.01),.01)["within_tolerance"])
        self.assertFalse(compare(a,dict(a,Stream=10.011),.01)["within_tolerance"])
        with self.assertRaises(ValueError):compare(a,{"Overall":10.},.01)
    def test_configuration(self):
        info={"schema":SCHEMA,"calc_version":527,"binding_revision":REV,"experimental":True,
              "ssr_goal_cap":.965,"low_acc_cutoff":.9,"ssr_rating_cap":40,"msd_goal":.93,"grind_scaling":True}
        verify_info(info)
        with self.assertRaises(ValueError):verify_info(dict(info,calc_version=515))
        with self.assertRaises(ValueError):verify_info(dict(info,ssr_goal_cap=1.))
