import unittest
from pathlib import Path
from unittest.mock import patch
from scripts import native_mina_geometry_revalidate as r

class RevalidationTests(unittest.TestCase):
    def test_rebind_only_identical_rows(self):
        source=Path("a.sm");item=("a.sm","msd","X",None,None)
        case={"chart_id":"c","chart_key":"X","source":"a.sm","source_sha256":"sha","source_digest":"proof","variant_key":"v","inventory_identity":"i","probe_rows_sha256":"rows"}
        cases=[dict(case,id=str(i),rate=rate,goal=goal) for i,(rate,goal) in enumerate(r.SCENARIOS)]
        exported={str(i):{"raw":[1]} for i in range(2)}
        prior={"timing_binding":"old","stat_digest":"oldstat","inventory_identity":"i","source_digest":"proof","source_sha256":"sha","variant_key":"v","rows_sha256":"rows","row_count":1,"reference_grid":[]}
        with patch.object(r.live,"valid_record",return_value=True),patch.object(r,"local_simfile",return_value=source),patch.object(r.lib,"identity",return_value="i"),patch.object(r.lib,"source_snapshot",return_value=("stat","proof",{str(source):"sha"})),patch.object(r,"reference_grid",return_value=[]),patch.object(r,"verify_reference_identity",return_value=source),patch.object(r.live,"timing_binding",return_value="new"),patch.object(r,"native_prepare",return_value=({},{"rows_sha256":"rows","row_count":1,"source_digest":"proof"},lambda:None)) as prepare:
            v,method=r.reuse_or_rebind(Path("."),item,cases,exported,None,"engine","new",prior)
            self.assertEqual(method,"rebound_same_rows")
            self.assertEqual(v["timing_binding"],"new")
            self.assertEqual(prior["timing_binding"],"old")
            self.assertEqual(r.reuse_or_rebind(Path("."),item,cases,exported,None,"engine","new",v)[1],"unchanged")
            prepare.assert_called_once()
            prepare.return_value=({},{"rows_sha256":"different","row_count":1,"source_digest":"proof"},lambda:None)
            with self.assertRaises(ValueError):r.reuse_or_rebind(Path("."),item,cases,exported,None,"engine","new",prior)
