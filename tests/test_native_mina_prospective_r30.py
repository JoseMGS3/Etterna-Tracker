import tempfile
import sqlite3
import json
import unittest
from pathlib import Path
from scripts.native_mina_prospective_r30 import journal,dump,pareto_comparison,second,library_index
from tracker.incremental_store import file_hash

class ProspectiveTests(unittest.TestCase):
    def test_library_index_unpacks_cache_contract(self):
        with sqlite3.connect(":memory:") as db:
            db.execute("CREATE TABLE library(chart_id TEXT,payload TEXT,source TEXT,search TEXT)")
            db.execute("CREATE TABLE play_charts(chart_id TEXT)")
            charts=[{"chart_id":str(i),"title":"chart "+str(i)} for i in range(5)]
            db.executemany("INSERT INTO library VALUES(?,?,?,?)",
                [(c["chart_id"],json.dumps(c),"Songs/test.sm",c["title"]) for c in charts])
            expected={c["chart_id"]:c for c in charts}
            self.assertEqual(library_index(db),expected)
            self.assertEqual(library_index(db),expected)  # cache-hit path

    def test_journal_rejects_retry_and_modified_chain(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);m={"frozen_at":"2026-12-11T13:00:00","entries":[{},{}]}
            h="a"*64
            def event(n,index,action,previous,status=None):
                e={"index":index,"action":action,"previous_sha256":previous,"manifest_sha256":h,
                   "time":"2026-12-11T13:01:00"}
                if status:e.update(status=status,difficulty="unknown",note="")
                path=p/f"event-{n:03d}.json";dump(path,e);return file_hash(path)
            a=event(1,1,"start",h)
            self.assertIsNotNone(journal(p,m,h)[2])
            b=event(2,1,"finish",a,"abandoned")
            self.assertEqual(journal(p,m,h)[3],1)
            c=event(3,2,"skip",b,"not_started")
            self.assertEqual(journal(p,m,h)[3],2)
            event(4,1,"start",c)
            with self.assertRaises(ValueError):journal(p,m,h)

    def test_journal_rejects_unstarted_finish(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);h="b"*64
            dump(p/"event-001.json",{"index":1,"action":"finish","status":"completed","difficulty":"comfortable",
                    "previous_sha256":h,"manifest_sha256":h,"time":"2026-12-11T13:00:01"})
            with self.assertRaises(ValueError):
                journal(p,{"frozen_at":"2026-12-11T13:00:00","entries":[{}]},h)

    def test_timestamp_resolution(self):
        self.assertEqual(second("2026-12-11T13:00:00.987654").isoformat(),"2026-12-11T13:00:00")

    def test_pareto_only_changes_risk_objective(self):
        def row(key,add,local):
            return {"chart_key":key,"rate":1.,"admitted":True,"gain":{"expected_gain":.01},
                    "models":{"supported":{"robust_p90":.9,"error_radius":.02}},
                    "risk":{"unsupported_label_share":0.,"risk":{"local_strain":local}},"additive":{"risk":add}}
        r=pareto_comparison({"search":{"cohorts":{"library":{"rows":[row("a",.01,.02),row("b",.02,.01)]}}}})
        self.assertEqual((r["additive"],r["local_strain"],r["common"]),(1,1,0))
        self.assertTrue(r["original_queue_unchanged"])
