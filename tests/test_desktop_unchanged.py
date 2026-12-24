import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from tracker import desktop_unchanged as q
from tracker.incremental_fast import deferred_group,read_deferred

class UnchangedTests(unittest.TestCase):
    def test_tree_changes(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); root=p/"Songs"
            self.assertIsNone(q.tree(root,q.CHART_EXTENSIONS))
            root.mkdir()
            a=root/"a.ssc";a.write_bytes(b"one")
            first=q.tree(root,q.CHART_EXTENSIONS)
            self.assertEqual(first,q.tree(root,q.CHART_EXTENSIONS))
            a.write_bytes(b"different")
            second=q.tree(root,q.CHART_EXTENSIONS);self.assertNotEqual(first,second)
            sub=root/"pack";sub.mkdir();(sub/"b.osu").write_bytes(b"x")
            self.assertNotEqual(second,q.tree(root,q.CHART_EXTENSIONS))
            a.unlink();self.assertNotEqual(second,q.tree(root,q.CHART_EXTENSIONS))
            replay=p/"InputData";replay.mkdir()
            first=q.tree(replay);(replay/"Skeyz").write_bytes(b"replay")
            self.assertNotEqual(first,q.tree(replay))
    def test_links_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"a").mkdir()
            try:(root/"alias").symlink_to(root/"a",target_is_directory=True)
            except OSError:self.skipTest("Symlinks unavailable")
            with self.assertRaises(ValueError):q.tree(root,q.CHART_EXTENSIONS)
    def test_seal_checks_exact_artifacts_and_expiry(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"desktop.db";db.write_bytes(b"db")
            report=Path(d)/"report.json";report.write_bytes(b"report")
            pub={"profile_sha256":"p","published_at":"date","plays":3}
            c={"last_report":str(report)}
            with patch.object(q,"native_scope_complete",return_value=True),patch.object(q.time,"time",return_value=100):
                seal=q.create_seal(db,c,"same",pub,3,deferred_expiry=200)
            self.assertTrue(q.eligible_seal(seal,"same",pub,c,db,now=199))
            self.assertFalse(q.eligible_seal(seal,"same",pub,c,db,now=200))
            self.assertFalse(q.eligible_seal(seal,"different",pub,c,db,now=101))
            self.assertFalse(q.eligible_seal(seal,"same",dict(pub,plays=4),c,db,now=101))
            report.write_bytes(b"changed")
            self.assertFalse(q.eligible_seal(seal,"same",pub,c,db,now=101))
    def test_custom_sources_fallback(self):
        self.assertTrue(q.supported({"fast_metadata":True}))
        self.assertFalse(q.supported({"fast_metadata":False}))
        for key in ("manifest","source_dirs","reform_catalog","verified_references","verified_practice"):
            self.assertFalse(q.supported({"fast_metadata":True,key:True}))

class DeferredTests(unittest.TestCase):
    def test_missing_chart_requires_complete_discovery_and_expires(self):
        plays=[{"score_key":"s","chart_key":"x","chart_status":"missing_chart","replay_paths":{}}]
        row={"status":"unavailable_chart","reason":"chart unavailable","credit_eligible":False,
             "recorded_inventory_failure":"InputData unavailable"}
        rows={"s":row}
        report={"charts":{},"discovery_audit":{"policy":"incremental_osu_candidates_v1","scans":[{"complete":True}],"errors":[]}}
        self.assertTrue(deferred_group(rows,plays,report))
        self.assertFalse(deferred_group(rows,plays,dict(report,charts={"x":{"path":"new"}})))
        self.assertFalse(deferred_group(rows,plays,dict(report,discovery_audit={"errors":[]})))
        self.assertFalse(deferred_group(rows,plays,dict(report,external_source_audit={"errors":["bad"]})))
        self.assertFalse(deferred_group({"s":dict(row,credit_eligible=True)},plays,report))
        saved={"schema":1,"created":100,"rows":rows}
        self.assertEqual(read_deferred(saved,plays,report,999),rows)
        self.assertIsNone(read_deferred(saved,plays,report,1000))
        self.assertIsNone(read_deferred(saved,plays,report,99))
        self.assertIsNone(read_deferred(dict(saved,rows={"s":None}),plays,report,101))
    def test_pending_diagnosis_is_not_reusable_without_recorded_evidence(self):
        plays=[{"score_key":"s","chart_key":"x"}]
        report={"charts":{},"discovery_audit":{"policy":"incremental_osu_candidates_v1","scans":[],"errors":[]}}
        row={"status":"pending","reason":"unsupported input sequence","r41_failure":"incomplete recorded attempt"}
        self.assertFalse(deferred_group({"s":row},plays,report))
        row["recorded_diagnostic"]={"policy":"recorded_inventory_only","credit_eligible":False,
            "physical_input_simulated":False,"full_attempt":False,"fixed_taps":{"tap_judgments":10}}
        self.assertTrue(deferred_group({"s":row},plays,report))
        self.assertFalse(deferred_group({"s":dict(row,recorded_diagnostic_unavailable="error")},plays,report))

    def test_runtime_noop_preserves_artifacts_and_bypasses_backend(self):
        from tracker import desktop_runtime as r
        from tracker.incremental_store import file_hash
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);db=root/"desktop.db";db.write_bytes(b"desktop")
            report=root/"report.json";report.write_bytes(b"report")
            profile=root/"Etterna.xml";profile.write_bytes(b"profile")
            index=root/"index.db";index.touch()
            state=root/"state.db";state.touch()
            pub={"profile_sha256":file_hash(profile),"published_at":"date","plays":1}
            c={"profile":str(profile),"index":str(index),"state":str(state),
               "last_report":str(report),"fast_metadata":True}
            with patch.object(q,"native_scope_complete",return_value=True):
                seal=q.create_seal(db,c,"same",pub,1)
            r.atomic_json(q.seal_path(db),seal)
            with patch.object(r,"settings",return_value=c),patch.object(r,"blockers",return_value=[]), \
                 patch.object(r,"experimental_enabled",return_value=True),patch.object(r,"published",return_value=pub), \
                 patch.object(q,"input_fingerprint",return_value="same"), \
                 patch.object(r.subprocess,"Popen",side_effect=AssertionError("backend must not run")):
                self.assertEqual(r.perform(db,"manual"),0)
            status=r.read_json(r.status_path(db))
            self.assertEqual(status["fast_path"],"unchanged_inputs")
            self.assertEqual(status["timings"]["scores_to_evaluate"],0)
            self.assertEqual(db.read_bytes(),b"desktop")
            self.assertEqual(report.read_bytes(),b"report")
            self.assertEqual(r.read_json(q.seal_path(db)),seal)
