import json
import unittest
from collections import Counter
from unittest.mock import patch
from scripts.native_mina_local_execution import local_bins,replay_counts,encode_counts,decode_counts,LocalRisk
from scripts.native_mina_local_accuracy import shift,selective
try:
    import numpy as np
except ImportError:
    np=None

class LocalExecutionTests(unittest.TestCase):
    @unittest.skipIf(np is None,"NumPy required for local execution")
    def test_overlapping_labels_exact_head_counts_and_rate(self):
        rows=[[3,.5],[4,.6],[8,.7],[1,1.2],[2,1.3]]
        rate=1.
        series=(np.array([0.,500.,700.,1200.,1301.]),np.array([0.,2.,8.,1.,0.]),np.array([0.,2.,8.,1.,0.]))
        intervals=[{"pattern":"Stream","bpm_bin":200,"mixed":False,"intervals":[[0.,201.]]},
                   {"pattern":"Minitrills","bpm_bin":200,"mixed":False,"intervals":[[0.,100.]]}]
        at,n=local_bins(rows,rate,series,intervals)
        self.assertEqual(sum(n.values()),6)
        self.assertEqual(len(at[500.][0]),2)
        self.assertEqual(at[500.][1][0],2)
        self.assertEqual(at[1200.][1][-1],1)
        anchors={(i,l):t for i,(m,t) in enumerate(rows) for l in range(4) if m&(1<<l)}
        heads={k:(k[0],0.,k[1],5 if k==(0,0) else 1) for k in anchors}
        misses=replay_counts(heads,anchors,at,rate,n)
        self.assertEqual(sum(misses.values()),1)
        encoded=json.loads(json.dumps(encode_counts(n,misses),allow_nan=False))
        self.assertEqual(decode_counts(encoded),{k:(v,misses[k]) for k,v in n.items()})
        with self.assertRaises(ValueError):replay_counts(dict(list(heads.items())[1:]),anchors,at,rate,n)

    def test_disjoint_risk_weight_and_unsupported_label(self):
        model=LocalRisk.__new__(LocalRisk)
        model.totals={("global",):(40,10000,.4),("pattern","Stream",200,False):(40,10000,.8)}
        k=((("Stream",200,False),("Trills",320,False)),(4,1,0,0,0))
        r=model.profile({k:(100,2)},evaluate=True)
        self.assertAlmostEqual(r["risk"]["pattern"],.015)
        self.assertAlmostEqual(r["unsupported_label_share"],.5)
        self.assertEqual(r["heads"],100)
        self.assertAlmostEqual(r["actual"],.02)
        self.assertAlmostEqual(r["brier"]["pattern"],.02*(1-.015)**2+.98*.015**2)

    def test_calibration_mass_preserved_even_at_boundary(self):
        base={"point":.94,"distribution":[(.85,.4),(1.,.6)],"probabilities":{}}
        r=shift(base,.10,1.5)
        self.assertAlmostEqual(sum(w for _,w in r["distribution"]),1.)
        self.assertTrue(all(0<=x<=1 for x,_ in r["distribution"]))
        self.assertAlmostEqual(r["point"],sum(v*w for v,w in r["distribution"]))
        self.assertEqual(r["distribution"][-1],(1.,.6))
