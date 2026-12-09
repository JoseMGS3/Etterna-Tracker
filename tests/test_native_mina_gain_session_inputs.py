import unittest
from unittest.mock import patch
from scripts import native_mina_desktop_gain as g

class GainSessionInputsTests(unittest.TestCase):
    def test_model_cache_exact_inputs(self):
        class DB:
            def execute(self,sql):return [("payload","chart")]
        db=DB();rows=[{"score_key":"s"}];grids={"chart":(("source",),{"grid":[1]})}
        with patch.object(g,"_MODEL_SESSION",None),patch.object(g,"personal_rows",return_value=[]) as read,patch.object(g,"build_personal_model",return_value={"native":{}}):
            self.assertFalse(g.session_model(db,grids,rows,("db",))[1])
            self.assertTrue(g.session_model(db,dict(grids),list(rows),("db",))[1])
            self.assertFalse(g.session_model(db,{"chart":(("source",),{"grid":[2]})},rows,("db",))[1])
            self.assertEqual(read.call_count,2)
