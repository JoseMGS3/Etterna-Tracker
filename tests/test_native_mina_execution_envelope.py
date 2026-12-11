import math
import unittest
from unittest.mock import patch
from scripts.native_mina_execution_envelope import presence,Curves,admissible,observed_rate_choices
from scripts.native_mina_execution_envelope_audit import gain
from scripts.native_mina_leoblack_features import NAMES

class EnvelopeTests(unittest.TestCase):
    def test_absence_and_small_exposure(self):
        base=[0.]*(3*len(NAMES));small=base.copy()
        small[:3]=[.0001,math.log(201),math.log(301)]
        self.assertEqual(presence(base),base)
        self.assertLess(max(presence(small)),.01+1e-12)
        self.assertNotEqual(presence(small),base)

    def test_curve_chart_exclusion_and_support(self):
        c=Curves.__new__(Curves)
        group=("base","Stream",200,False)
        c.groups={group:{"A":(100,10,.1),"B":(100,0,0.)}}
        c.totals={group:(2,200,.1)}
        with patch("scripts.native_mina_execution_envelope.MIN_KEYS",1),patch("scripts.native_mina_execution_envelope.MIN_HEADS",100):
            self.assertAlmostEqual(c.estimate(group,None)["risk"],.05)
            self.assertEqual(c.estimate(group,"A")["risk"],0.)
            self.assertEqual(c.estimate(group,"B")["risk"],.1)
            self.assertEqual(c.risks(("Stream",200,False),(0,0),"A"),(0.,0.))
        self.assertIsNone(c.estimate(group,None))
        self.assertEqual(c.risks(("Stream",300,False),(0,0),None),(None,None))

    def test_risk_gate_keeps_unknown_separate(self):
        pred={"msd_strain":{"nearest_distance":.1,"probabilities":{"0.9":.9,"0.93":.8}}}
        limits={"distance_p95":{"msd_strain":.2},"risk_p95":[.05,.03,.5]}
        risk={"known_label_exposure":0.,"context":[0.,0.,1.]}
        self.assertTrue(admissible(pred,risk,limits,"msd_strain"))
        self.assertFalse(admissible(pred,risk,limits,"msd_strain",True))
        risk={"known_label_exposure":.4,"context":[.01,.01,.2]}
        self.assertTrue(admissible(pred,risk,limits,"msd_strain",True))

    def test_gain_preserves_unresolved_mass(self):
        # 25% improving <=80% is unresolved, not a known zero.
        dist=[(.78,.25),(.95,.75)]
        def project(service,root,grids,prepared,entry,points,cache,checks):
            self.assertEqual(len(points),1)
            self.assertAlmostEqual(points[0]["probability"],1.)
            return {"expected_gain":.04,"positive_gain_mass":1.,"negative_gain_mass":0.,
                    "scenarios":[dict(points[0],gain=.04)]}
        with patch("scripts.native_mina_execution_envelope_audit.project_points",side_effect=project):
            r=gain(None,None,None,None,{},None,dist,{},[])
        self.assertAlmostEqual(r["expected_gain"],.03)
        self.assertAlmostEqual(r["unresolved_mass"],.25)
        self.assertAlmostEqual(r["scenarios"][0]["probability"],.75)
        self.assertFalse(r["complete_domain"])
