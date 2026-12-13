import unittest
from scripts.native_mina_reconciled_baseline import compare_inventory,FIELDS
from scripts.native_mina_temporal_model import ARMS,fit,predict,fatigue
from scripts.native_mina_pattern_features import analyze
from scripts.native_mina_export import SKILLS
try:
    import numpy
except ImportError:
    numpy=None

class ReconciledInventoryTests(unittest.TestCase):
    def test_exact_identity_and_all_fields(self):
        a=dict.fromkeys(FIELDS,0);a["score_key"]="a"
        compare_inventory([a],[dict(a)])
        for changed in ([dict(a,goal=.9)],[dict(a,pb=True)],[],[a,a],[dict(a,score_key="b")]):
            with self.assertRaises(ValueError):compare_inventory([a],changed)

@unittest.skipIf(numpy is None,"NumPy research dependency unavailable")
class TemporalTests(unittest.TestCase):
    def test_feature_and_neighbor_ablation(self):
        rows=[[1<<(i%4),i*.075] for i in range(180)]
        f,series,_=analyze(rows,1.);f["fatigue"]=fatigue(rows,1.,series)
        self.assertGreater(f["fatigue"]["longest_uninterrupted_seconds"],13.)
        self.assertEqual(f["fatigue"]["gap_count"],0)
        self.assertGreater(f["fatigue"]["burden_peak_15"],0)
        self.assertGreaterEqual(f["fatigue"]["burden_peak_15"],f["fatigue"]["burden_end_15"])
        history=[];features={}
        for i in range(40):
            p={"score_key":str(i),"chart_key":str(i),"library_id":str(i),"rate":1.,
               "date_time":"2026-01-%02dT00:00:00"%(1+i//2),"wife":.95,"modifiers":"",
               "msds":{k:25+i*.01 for k in SKILLS}}
            history.append(p);features[p["score_key"]]=f
        model=fit(history,features)
        p=dict(history[0],score_key="new",chart_key="new")
        pred=predict(model,p,f)
        self.assertEqual(set(pred),set(ARMS))
        for v in pred.values():
            self.assertAlmostEqual(v["point"],.95)
            self.assertAlmostEqual(v["probabilities"]["0.9"],1.)
            self.assertEqual(v["probabilities"]["0.965"],0.)
            self.assertLessEqual(v["effective_keys"],24.0000001)
