import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from tracker.credential_positive import PositiveEvidence,KIND
from tracker.incremental_store import Store,file_hash
from tracker.verified_clears import Shape
from tracker.replay_judge import VERSION,UPSTREAM_REV

class PositiveEvidenceTests(unittest.TestCase):
    def test_exact_identity_and_fallback(self):
        with tempfile.TemporaryDirectory() as tmp,Store(Path(tmp)/"db") as store:
            root=Path(tmp);path=root/"song.osu";path.write_bytes(b"chart")
            shape=Shape(((0,1000,None),),8.,8.,"osu",1)
            trial={"file_sha256":file_hash(path),"rate":1.,"chart_key":"Xtest"}
            score=SimpleNamespace(to_dict=lambda:{"score_key":"S1"})
            judge=SimpleNamespace(namespace="engine")
            entry={"reference_od":8.,"side":"rc"}
            sim={"version":VERSION,"upstream_revision":UPSTREAM_REV,"status":"simulated",
                 "accuracy_mode":"stable","chart_category":"rice","rate":1.,"od":8.,
                 "counts":[0,1,0,0,0,0,0],"total_judgments":1,"accuracy_percent":100.,
                 "accuracy_v1_percent":100.,"accuracy_v2_percent":100.,"player_dan_credit":None}
            clock={"anchors":1,"unmatched_press_references":0,"global_corrected_max_abs_ms":0.}
            judge_fn=Mock(return_value=(sim,clock))
            def call(memo,sha="a",t=None):
                return memo.run(judge_fn,path,"single",shape,entry,t or trial,score,None,judge,root=root,input_sha=sha)
            cold=PositiveEvidence(store,{"cache":"a"},"code")
            self.assertEqual(call(cold),(sim,clock));self.assertEqual(cold.writes,1)
            warm=PositiveEvidence(store,{"cache":"a"},"code")
            self.assertEqual(call(warm),(sim,clock));self.assertEqual(warm.hits,1)
            judge_fn.assert_called_once()
            call(warm,"b");self.assertEqual(warm.writes,1)
            changed=PositiveEvidence(store,{"cache":"b"},"code")
            call(changed);self.assertEqual(changed.writes,1)
            call(warm,t=dict(trial,input_edge_recovery={}))
            self.assertEqual(judge_fn.call_count,4)
            self.assertEqual(warm.writes,1)
            path.write_bytes(b"modified")
            with self.assertRaisesRegex(ValueError,"source changed"):call(warm)

    def test_failed_rejudge_is_not_saved(self):
        with tempfile.TemporaryDirectory() as tmp,Store(Path(tmp)/"db") as store:
            root=Path(tmp);path=root/"song.osu";path.write_bytes(b"chart")
            memo=PositiveEvidence(store,{},"code")
            with self.assertRaisesRegex(ValueError,"bad replay"):
                memo.run(Mock(side_effect=ValueError("bad replay")),path,"single",
                         Shape(((0,1000,None),),8.,8.,"osu",1),{"reference_od":8.,"side":"rc"},
                         {"rate":1.,"file_sha256":file_hash(path)},SimpleNamespace(to_dict=lambda:{}),
                         None,SimpleNamespace(namespace="engine"),root=root,input_sha="a")
            self.assertEqual(memo.writes,0)
            self.assertEqual(store.db.execute("SELECT count(*) FROM artifacts WHERE kind=?",(KIND,)).fetchone()[0],0)
