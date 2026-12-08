import unittest
from types import SimpleNamespace
from scripts.native_mina_desktop_gain import reconstruct,grid_at
from scripts.native_mina_rating import selection_variants
from scripts.native_mina_perf import PreparedGain
from scripts.native_mina_gain import counterfactual
from scripts.native_mina_audit import SKILLS

def score(key,goal,rate=1.,value=20.,**changes):
    fields=dict(score_key=key,chart_key="X1",rate=rate,calc_version=527,valid=True,
                no_chord_cohesion=True,grade="Tier01",ssr_norm_percent=goal,
                stored_ssrs={k:value for k in SKILLS})
    fields.update(changes)
    return SimpleNamespace(**fields)

class DesktopGainTests(unittest.TestCase):
    def test_all_competitors_and_strict_improvement(self):
        scores,ties=reconstruct([score("a",.96),score("b",.95),score("c",.95,rate=1.1)],{"X1"})
        self.assertEqual(len(scores),3);self.assertEqual(ties,0)
        self.assertEqual({s["score_key"] for s in scores if s["pb"]},{"a","c"})
        variants=selection_variants(scores);p=PreparedGain(scores,variants)
        values={k:30. for k in SKILLS}
        old=counterfactual(scores,variants[0],"X1",1.,.95,values,prepared=p)
        self.assertEqual(old["status"],"not_pb_improvement")
        new=counterfactual(scores,variants[0],"X1",1.,.98,values,prepared=p)
        self.assertTrue(new["selected"]);self.assertGreater(new["delta"]["Overall"],0)
        self.assertEqual(set(new["delta"]),set(SKILLS))
    def test_invalid_competitor_displaces_pb(self):
        scores,_=reconstruct([score("a",.96),score("b",.97,valid=False)],{"X1"})
        self.assertEqual([s["score_key"] for s in scores if s["pb"]],["b"])
        self.assertEqual(selection_variants(scores)[0]["X1"],[])
    def test_ambiguity_and_missing_evidence(self):
        with self.assertRaises(NotImplementedError):
            reconstruct([score("a",.96),score("b",.96,value=21)],{"X1"})
        rows,ties=reconstruct([score("a",.96),score("b",.96)],{"X1"})
        self.assertEqual(ties,1)
        self.assertEqual(sum(s["pb"] for s in rows),1)
        with self.assertRaises(ValueError):reconstruct([score("a",.96,valid=None)],{"X1"})
        with self.assertRaises(ValueError):reconstruct([score("a",.96,stored_ssrs={})],{"X1"})
    def test_grid_interpolation(self):
        grid={"grid":[{k:float(i) for k in SKILLS} for i in range(14)]}
        self.assertEqual(grid_at(grid,1.05)["Overall"],3.5)
        self.assertIsNone(grid_at(grid,2.1))
