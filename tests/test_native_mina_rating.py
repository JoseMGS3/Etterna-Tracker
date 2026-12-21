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
        tied=[a|{"pb":True},b|{"values":a["values"]},c|{"values":a["values"]}]
        diag=[]
        self.assertEqual(len(select_chart(tied,diagnostics=diag)),2)
        self.assertTrue(diag[0]["equivalent"])
        with self.assertRaises(NotImplementedError):select_chart(tied,strict_identity=True)
        tied[2]=dict(tied[2],values=dict(tied[2]["values"],Stream=21.))
        with self.assertRaises(NotImplementedError):select_chart(tied)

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
            self.assertEqual(overlay_path(root,"Rebirth",rating_only=True),overlay.resolve(strict=True))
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

    def test_failed_matrix_profile_does_not_bind_rating(self):
        from scripts.native_mina_rating import verify_matrix_profile
        failed={"profile_guid":"inactive","score_snapshot":{"status":"unavailable","reason":"PB total=0"}}
        self.assertEqual(verify_matrix_profile(failed,"published"),"unavailable_or_absent")
        self.assertEqual(verify_matrix_profile({},"published"),"unavailable_or_absent")
        successful={"profile_guid":"published","score_snapshot":{"status":"ok","count":2}}
        self.assertEqual(verify_matrix_profile(successful,"published"),"verified")
        with self.assertRaises(ValueError):verify_matrix_profile(successful,"different")
        with self.assertRaises(ValueError):verify_matrix_profile({"score_snapshot":{"status":"ok"}},"published")
        with self.assertRaises(ValueError):verify_matrix_profile(failed,None)

    def test_prepare_rating_reuses_matrix_with_failed_profile_capture(self):
        from unittest.mock import patch,MagicMock
        from scripts.native_mina_rating import prepare_rating,rating_metadata
        from scripts.native_mina_export import digest
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);matrix=root/"matrix";matrix.mkdir();(root/"Save").mkdir()
            manifest={"schema":"mina527-export-v1","token":"m","root":str(root),
                      "destination":"Save/m.tsv","matrix":{},"cases":[{"id":"a"}]}
            (matrix/"manifest.json").write_text(json.dumps(manifest))
            v="\t".join(["1"]*8)
            raw=("MINA527\tm\nP\tLiftsOnOsuHolds\t0\nA\t696e616374697665\t"+v+
                 "\nB\tunavailable\t504220746f74616c3d30\nE\ta\t6572726f72\nEND\t1").encode()
            (root/"Save/m.tsv").write_bytes(raw)
            db=MagicMock()
            db.execute.return_value.fetchone.return_value=(json.dumps({"native_root":str(root),"avatar_guid":"published"}),)
            with patch("tracker.desktop_api.readonly") as readonly:
                readonly.return_value.__enter__.return_value=db
                folder=root/"rating";prepare_rating(folder,matrix,root/"desktop.db")
            snap=json.loads((folder/"manifest.json").read_text())
            self.assertEqual(snap["expected_profile_guid"],"published")
            self.assertEqual(snap["matrix_export_sha256"],digest(raw))
            self.assertEqual(snap["matrix_profile_binding"],"unavailable_or_absent")
            self.assertEqual(snap["cases"],[])
            self.assertIn("local cases = {}",(folder/"actor.lua").read_text())
            self.assertEqual((root/"Save/m.tsv").read_bytes(),raw)

    def test_cutoff_contribution_not_just_overall(self):
        from scripts.native_mina_rating import select_all
        a=score("a",1.,.95,30.)
        b=score("b",1.1,.95,20.)
        c=score("c",1.2,.95,20.)
        d=dict(c,values=dict(c["values"],Stream=19.))
        diagnostics=[]
        with self.assertRaises(NotImplementedError):select_all([a,b,d],diagnostics=diagnostics)
        self.assertEqual(diagnostics[0]["kind"],"top-two Overall SSR cutoff")
        self.assertFalse(diagnostics[0]["equivalent"])
        self.assertEqual(diagnostics[-1]["kind"],"blocked_chart")
        self.assertEqual(len(select_all([a,b,c])["X1"]),2)
        self.assertEqual(ratings(select_all([a,b,c])),ratings(select_all([c,a,b])))

    def test_global_rating_invariance_without_expected(self):
        from scripts.native_mina_rating import selection_variants,invariant_ratings
        a=score("a",1.,.95,30.)
        b=score("b",1.1,.95,20.)
        c=score("c",1.2,.95,20.)
        c["values"]["Stream"]=19.
        variants=selection_variants([a,b,c])
        self.assertEqual(len(variants),2)
        self.assertEqual(invariant_ratings(variants),ratings(variants[0]))
        c["values"]["Stream"]=80.
        with self.assertRaises(NotImplementedError):invariant_ratings(selection_variants([a,b,c]))
