import json
from pathlib import Path
import tempfile
import unittest
from scripts.recover_source_manifest import recover,sha

class RecoveryTests(unittest.TestCase):
    def test_exact_hash_restored_without_touching_baseline_or_db(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);db=root/"desktop.db";db.write_bytes(b"publication")
            manifest=root/"external-osu-sources.json";original=b'{"sources":[]}\n'
            manifest.write_bytes(original.replace(b"\n",b"\r\n"))
            cfg=root/"desktop-settings.json";settings={"manifest":str(manifest),"baseline":{"manifest_sha256":sha(original)}}
            cfg.write_text(json.dumps(settings));before=cfg.read_bytes()
            self.assertEqual(recover(db)["status"],"recoverable")
            self.assertEqual(cfg.read_bytes(),before)
            out=recover(db,apply=True)
            self.assertEqual(out["status"],"recovered")
            new=json.loads(cfg.read_text())
            self.assertEqual(new["baseline"],settings["baseline"])
            self.assertEqual(Path(new["manifest"]).read_bytes(),original)
            self.assertEqual(Path(out["settings_backup"]).read_bytes(),before)
            self.assertEqual(manifest.read_bytes(),original.replace(b"\n",b"\r\n"))
            self.assertEqual(db.read_bytes(),b"publication")
            self.assertEqual(recover(db)["status"],"already_valid")
    def test_refuses_unknown_hash(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);db=root/"desktop.db";db.touch()
            cfg=root/"desktop-settings.json";cfg.write_text(json.dumps({"baseline":{"manifest_sha256":"a"*64}}))
            old=cfg.read_bytes()
            self.assertEqual(recover(db,apply=True)["status"],"not_found")
            self.assertEqual(cfg.read_bytes(),old)
