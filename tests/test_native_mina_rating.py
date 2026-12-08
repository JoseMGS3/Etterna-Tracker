import unittest
import tempfile
import json
from pathlib import Path
from scripts.native_mina_rating import aggregate_skill,rate_key,select_chart,ratings
from scripts.native_mina_export import SKILLS,parse_export,f32

def score(id,rate,goal,overall,*,pb=True,nc=True,valid=True,version=527,failed=False):
    return {"score_key":id,"chart_key":"X1","rate":rate,"goal":goal,"calc_version":version,
            "valid":valid,"no_cc":nc,"failed":failed,"pb":pb,"values":{k:overall for k in SKILLS}}

class RatingTests(unittest.TestCase):
    def test_rate_quantization(self):
        self.assertEqual(rate_key(1.05),10500)
        self.assertEqual(rate_key(1.00001),10000)

    def test_select_top_two_and_noncc(self):
        a=score("a",1.,.95,20.);b=score("b",1.1,.96,22.);c=score("c",1.2,.94,21.)
        self.assertEqual({s["score_key"] for s in select_chart([a,b,c])},{"b","c"})
        cc=score("cc",1.,.98,25.,nc=False)
        a["pb"]=False
        self.assertEqual({s["score_key"] for s in select_chart([cc,a])},set())
        with self.assertRaises(ValueError):select_chart([cc,dict(a,pb=True)])
        with self.assertRaises(NotImplementedError):select_chart([a|{"pb":True},b|{"values":a["values"]},c|{"values":a["values"]}])

    def test_float_grid_and_overall(self):
        self.assertAlmostEqual(aggregate_skill([]),.0105,places=7)
        self.assertGreater(aggregate_skill([25.,25.]),aggregate_skill([20.]))
        r=ratings({"X1":[score("a",1.,.95,25.)]})
        self.assertAlmostEqual(r["Overall"],r["Stream"],places=5)

    def test_snapshot_protocol(self):
        v="\t".join(["1"]*8)
        q="Q\t61\t5831\t1\t0.95\t527\t1\t1\t0\t1\t"+v
        raw="MINA527\tt\nB\tok\t1\n"+q+"\nEND\t0"
        meta={};self.assertEqual(parse_export(raw,"t",metadata=meta),{})
        self.assertEqual(meta["score_rows"][0]["score_key"],"a")
        self.assertTrue(meta["score_rows"][0]["pb"])
        with self.assertRaises(ValueError):parse_export(raw.replace("B\tok\t1","B\tok\t2"),"t")

    def test_rating_only_snapshot_binding(self):
        from scripts.native_mina_rating import rating_metadata
        from scripts.native_mina_export import digest,overlay_path
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/"rating";folder.mkdir();(root/"Save").mkdir()
            base=root/"Themes/Rebirth/BGAnimations/ScreenSelectMusic decorations";base.mkdir(parents=True)
            overlay=base/"default.lua";overlay.write_text("return Def.ActorFrame {}")
            self.assertEqual(overlay_path(root,"Rebirth",rating_only=True),overlay)
            matrix={"token":"m","root":str(root)}
            snap={"schema":"mina527-export-v1","rating_only":True,"token":"r","root":str(root),"destination":"Save/r.tsv",
                  "matrix_token":"m","matrix_export_sha256":"matrix-hash","expected_profile_guid":"g","cases":[]}
            (folder/"manifest.json").write_text(json.dumps(snap))
            v="\t".join(["1"]*8)
            q="Q\t61\t5831\t1\t0.95\t527\t1\t1\t0\t1\t"+v
            data=("MINA527\tr\nP\tLiftsOnOsuHolds\t0\nA\t67\t"+v+"\nB\tok\t1\n"+q+"\nEND\t0").encode()
            (root/"Save/r.tsv").write_bytes(data)
            meta,binding=rating_metadata(folder,matrix,{"osu_lifts":False},"matrix-hash")
            self.assertEqual(binding["rating_export_sha256"],digest(data))
            self.assertEqual(meta["score_rows"][0]["score_key"],"a")
            with self.assertRaises(ValueError):rating_metadata(folder,matrix,{"osu_lifts":False},"wrong")
            with self.assertRaises(ValueError):rating_metadata(folder,matrix,{"osu_lifts":True},"matrix-hash")
            (folder/"manifest.json").write_text(json.dumps(dict(snap,expected_profile_guid="different")))
            with self.assertRaises(ValueError):rating_metadata(folder,matrix,{"osu_lifts":False},"matrix-hash")
