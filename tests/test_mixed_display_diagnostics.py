import json
from pathlib import Path
import sqlite3
from contextlib import closing
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tracker.desktop_presentation import mixed_rejection,score_chart_difficulty
from scripts.audit_missing_dan import audit
from scripts.audit_mixed_dan import audit as mixed_audit

class MixedDisplayTests(TestCase):
    def test_missing_published_od_uses_chart_reference_not_null(self):
        with TemporaryDirectory() as t:
            root=Path(t);engine=root/"engine";engine.touch()
            chart={"file_sha256":"a"*64,"chart_index":2}
            play={"variant_key":"V1:"+"a"*64+":2","chart_key":"X","rate":1.,"od":None,"rc":None,"ln":None}
            rc={"family":"rice","raw_dan":6.4,"label":"6","display_name":"6++"}
            ln={"family":"ln","raw_dan":6.2,"label":"6","display_name":"6+"}
            verdict={"reference_od":7.,"rate_verdicts":{"1":{"category":"hybrid","rice":rc,"ln":ln}}}
            with patch("tracker.charts.build_index",return_value={"X":[object()]}),patch("tracker.charts.normalize",return_value=chart),patch("tracker.dan.DanEngine"),patch("tracker.dan.classify_one",return_value=verdict) as classify:
                result=score_chart_difficulty(root,play,{"root":str(root),"engine":str(engine)})
            self.assertEqual(result["od_source"],"current_chart_reference_od")
            self.assertEqual(result["rc"],rc);self.assertEqual(result["ln"],ln)
            self.assertIsNone(play["rc"]);self.assertFalse(result["production_rating_changed"])
            classify.assert_called_once()
    def test_variant_required_and_engine_pin_respected(self):
        with TemporaryDirectory() as t:
            root=Path(t);engine=root/"engine";engine.touch()
            with self.assertRaisesRegex(ValueError,"variant unavailable"):
                score_chart_difficulty(root,{},{"root":str(root),"engine":str(engine)})
            with self.assertRaisesRegex(ValueError,"engine differs"):
                score_chart_difficulty(root,{"variant_key":"x"},{"root":str(root),"engine":str(engine),"baseline":{"engine_sha256":"a"*64}})
    def test_old_rejected_mixed_is_identified_and_audit_distinguishes_credit(self):
        reason={"ln":"verified LN section analysis unavailable"}
        self.assertTrue(mixed_rejection(reason))
        self.assertFalse(mixed_rejection({"rc":"below_bar"}))
        with TemporaryDirectory() as t:
            db=Path(t)/"d.sqlite"
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("CREATE TABLE plays(payload TEXT)")
                rows=[{"category":None,"title":"Mixed","rc":None,"ln":None,"dan_audit":{"rejections":reason},"status":"simulated","side_judgments":{}},
                      {"category":"hybrid","rc":None,"ln":None,"side_judgments":{"rc":[0,10,0,0,0,0,0]}},
                      {"category":"rice","rc":5,"side_judgments":{"rc":[0,10,0,0,0,0,0]}}]
                conn.executemany("INSERT INTO plays VALUES(?)",[(json.dumps(r),) for r in rows])
            before=db.read_bytes()
            self.assertEqual(mixed_audit(db)["counts"]["mixed_scores"],2)
            result=audit(db)
            self.assertEqual(result["counts"],{"total":3,"without_published_simulation":1,"published_simulation":2,"simulated_without_credit":1})
            self.assertEqual(db.read_bytes(),before)
