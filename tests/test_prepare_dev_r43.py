from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.prepare_dev_r43 import prepare
from tracker.desktop_api import APP, VERSION, SCHEMA
from tracker.desktop_runtime import baseline, config_path
from tracker.incremental_store import file_hash


class PrepareDev(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve()
        (self.repo/"reference-mania-hub").mkdir()
        self.folder = self.repo/"dev-r40-recovered"
        self.folder.mkdir()
        self.db = self.folder/"desktop-ui.db"
        self.src = self.repo/"old.exe"
        self.src.write_bytes(b"verified")
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executescript(SCHEMA)
            db.execute(f"PRAGMA application_id={APP}")
            db.execute(f"PRAGMA user_version={VERSION}")
            db.execute("INSERT INTO meta VALUES('profile',?)",(json.dumps({"profile_sha256":"abc"}),))
            db.execute("""INSERT INTO plays(score_key,chart_key,title,rate,rc,has_rc,has_ln,status,unrated,search,payload)
                          VALUES('s','c','test',1,2,1,0,'simulated',0,'test','{}')""")
        report = {"incremental":{"profile_sha256":"abc","dependencies":{
            "engine":file_hash(self.src),"upstream":"tree"}}}
        path = self.folder/"report.json"
        path.write_text(json.dumps(report))
        self.config = config_path(self.db)
        self.raw = json.dumps(dict(engine=str(self.src), baseline=baseline(report),
                                   last_report=str(path), custom=True)).encode()
        self.config.write_bytes(self.raw)
        for name, value in [("reference_tree","tree"),("reference_bytes",b"file"),
                            ("blockers",[]),("bundle_root",None)]:
            m = patch("scripts.prepare_dev_r43."+name,return_value=value)
            self.addCleanup(m.stop)
            m.start()
        worker = patch("scripts.prepare_dev_r43.DanEngine")
        self.addCleanup(worker.stop)
        self.worker = worker.start().return_value.__enter__.return_value
        self.worker.estimate.return_value = {"tile_base":{"policy":"upstream_lean_base_v1",
            "length_seconds":95,"classification":{"keyCount":4,"patterns":[],"clusters":[],
                                                 "jackDemand":{"detected":False}}}}

    def test_migrate_then_remove_old_worker(self):
        before = file_hash(self.db)
        stale = self.repo/"dan-engine/target/release/etterna-dan-engine.exe"
        stale.parent.mkdir(parents=True)
        stale.write_bytes(b"old")
        result = prepare(self.folder,self.repo)
        self.assertEqual(result["rc_credit"],1)
        self.assertEqual(Path(result["backup"]).read_bytes(),self.raw)
        self.assertTrue(json.loads(self.config.read_bytes())["custom"])
        self.assertEqual(stale.read_bytes(),b"old")
        self.src.unlink()
        self.assertIsNone(prepare(self.folder,self.repo)["backup"])
        self.assertEqual(file_hash(self.db),before)
        Path(result["engine"]).write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError,"Pinned"):
            prepare(self.folder,self.repo)

    def test_mismatch_and_missing_tiles(self):
        self.worker.estimate.return_value = {}
        with self.assertRaisesRegex(ValueError,"tile evidence"):
            prepare(self.folder,self.repo)
        with patch("scripts.prepare_dev_r43.reference_tree",return_value="other"):
            with self.assertRaisesRegex(ValueError,"tree differs"):
                prepare(self.folder,self.repo)
        self.assertEqual(self.config.read_bytes(),self.raw)

    def test_refuse_wrong_source_or_workspace(self):
        self.src.write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError,"matches"):
            prepare(self.folder,self.repo)
        with self.assertRaisesRegex(ValueError,"development workspace"):
            prepare(self.repo,self.repo)
        self.assertEqual(self.config.read_bytes(),self.raw)
