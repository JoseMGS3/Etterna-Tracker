import unittest
from scripts.native_mina_matrix import GRID,MID,GOALS,matrix_cases,msd_cache_value,msd_interpolate,f32
from scripts.native_mina_export import parse_export
from scripts.native_mina_normalizer import POLICY

class MatrixTests(unittest.TestCase):
    def test_matrix_inventory(self):
        c={"id":"a","chart_key":"X1","source":"a.sm","source_sha256":"h","variant_key":"v"}
        old={"id":"a","status":"compared","geometry":{"absolute_times_exact":True},"serialized_rows_exact":True,"live_vs_offline":{"max_abs_error":0}}
        baseline={"token":"t","timing_source":"emulated_cache","policy":POLICY,"osu_lifts":False,"candidate_acceptance":{"passed":True},"rows":[old]}
        result=matrix_cases({"token":"t","cases":[c]},baseline,{"sm":1})
        self.assertEqual(len(result),14*7+2)
        self.assertEqual(sum(x["msd"] for x in result),16)
        self.assertEqual(len({x["id"] for x in result}),len(result))
        with self.assertRaises(ValueError):matrix_cases({"token":"wrong","cases":[c]},baseline,{"sm":1})

    def test_cache_truncation_and_interpolation(self):
        self.assertEqual(msd_cache_value(25.1234),f32(25.12))
        self.assertEqual(msd_cache_value(9.1234),f32(9.123))
        grid={r:{"Overall":float(i)} for i,r in enumerate(GRID)}
        # Full vector required for interpolation.
        from scripts.native_mina_export import SKILLS
        grid={r:{k:float(i) for k in SKILLS} for i,r in enumerate(GRID)}
        self.assertEqual(msd_interpolate(1.,grid)["Overall"],3.)
        self.assertEqual(msd_interpolate(1.05,grid)["Overall"],3.5)

    def test_export_msd_rating(self):
        v="\t".join(["1"]*8)
        raw="MINA527\tt\nP\tLiftsOnOsuHolds\t0\nA\t67\t"+v+"\nC\ta\tX1\t612e736d\nR\t0\t1\t0\nM\t"+v+"\nS\t"+v+"\nEND\t1"
        meta={};x=parse_export(raw,"t",metadata=meta)
        self.assertEqual(meta["profile_guid"],"g")
        self.assertEqual(x["a"]["live_msd"],x["a"]["live_ssr"])
        with self.assertRaises(ValueError):parse_export(raw.replace("S\t"+v,"M\t"+v+"\nS\t"+v),"t")
