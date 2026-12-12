import unittest
import json
from pathlib import Path
import tempfile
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

    def test_retry_regenerates_actor_and_token(self):
        from scripts.native_mina_matrix import retry
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);old=root/"old";new=root/"new";old.mkdir()
            manifest={"schema":"mina527-export-v1","token":"old","destination":"Save/native-mina-old.tsv","root":str(root),
                "matrix":{"expected_engine_sha256":"h"},"cases":[{"id":"a","chart_key":"X1","rate":1.,"goal":.93,"msd":True}]}
            (old/"manifest.json").write_text(json.dumps(manifest))
            (old/"actor.lua").write_text("STALE")
            retry(old,new)
            fresh=json.loads((new/"manifest.json").read_text())
            self.assertEqual(fresh["cases"],manifest["cases"])
            self.assertEqual(fresh["matrix"],manifest["matrix"])
            self.assertEqual(fresh["retry_of"],"old")
            self.assertNotEqual(fresh["token"],"old")
            self.assertEqual(fresh["destination"],"Save/native-mina-"+fresh["token"]+".tsv")
            actor=(new/"actor.lua").read_text()
            self.assertIn('StepsType_Dance_Single',actor)
            self.assertNotIn('== "StepsType_dance_single"',actor)
            self.assertNotIn("STALE",actor)
            self.assertFalse((new/"install.json").exists())
            with self.assertRaises(FileExistsError):retry(old,new)

    def test_observed_dual_representation(self):
        from scripts.native_mina_matrix import reproduction_acceptance
        from scripts.native_mina_export import SKILLS
        v={k:1. for k in SKILLS};w=dict(v,Overall=2.)
        exact={"expected":v,"actual":v,"max_abs_error":0.}
        diff={"expected":v,"actual":w,"max_abs_error":1.}
        msds=[{"rate":rate,"full_precision":diff,"cache_precision":diff} for rate in GRID+MID]
        raw=[dict(x,cache_precision=exact) for x in msds]
        row={"chart_key":"X1","status":"compared","serialized_rows_exact":True,
             "geometry":{"absolute_times_exact":True},"ssr":[exact],"msd":msds,
             "raw_timing_msd_diagnostic":{"timing_source":"simfile","geometry":{"row_masks_equal":True},"msd":raw}}
        result=reproduction_acceptance([row],1)
        self.assertTrue(result["passed"])
        self.assertEqual(result["representations"],{"raw_cache":1})
        self.assertFalse(result["cache_origin_proven"])
        raw[0]["cache_precision"]=diff
        self.assertFalse(reproduction_acceptance([row],1)["passed"])
        raw[0]["cache_precision"]=exact
        row["geometry"]["absolute_times_exact"]=False
        self.assertFalse(reproduction_acceptance([row],1)["passed"])
