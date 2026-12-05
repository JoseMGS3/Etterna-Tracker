import json
import tempfile
import unittest
from pathlib import Path
from tracker.desktop_runtime import (bootstrap,settings,normalize_changes,exclusive,is_busy,
    update_lock,command_for,baseline,profile_token,atomic_json,config_path,blockers)

class RuntimeTests(unittest.TestCase):
    def test_settings_persistence_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"desktop.db";c=bootstrap(db,{})
            self.assertEqual(c["cache_mib"],250)
            new=normalize_changes(c,{"auto_update":False,"cache_mib":500,"minimize_to_tray":True})
            atomic_json(config_path(db),new)
            self.assertEqual(bootstrap(db,{"root":"ignored"}),new)
            self.assertFalse(settings(db)["auto_update"])
            for args in ({"baseline":{}},{"workers":0},{"cache_mib":1},{"root":"relative"},{"auto_update":"false"}):
                with self.assertRaises(ValueError):normalize_changes(new,args)
    def test_lock_and_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"desktop.db";c=bootstrap(db,{})
            self.assertFalse(is_busy(db))
            with exclusive(update_lock(db)):
                self.assertTrue(is_busy(db))
            self.assertFalse(is_busy(db))
            c.update(reform_catalog=str(Path(tmp)/"catalog.zip"),reform_sha256="a"*64,verified_references=str(Path(tmp)/"refs"))
            cmd=command_for(c,Path(tmp)/"out.json")
            self.assertIn("--reuse-scores",cmd);self.assertIn("--reform-catalog",cmd);self.assertIn("--verified-references",cmd)
            self.assertNotIn("--download",cmd)
    def test_preserve_credentials_and_stable_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);db=root/"desktop.db";p=root/"Etterna.xml";p.write_text("one")
            c=bootstrap(db,{})
            c["profile"]=str(p);old=profile_token(c);p.write_text("longer")
            self.assertNotEqual(old,profile_token(c))
            c["baseline"]=baseline({"reform_audit":{"source_catalog_sha256":"a"*64},"mania_hub_audit":{"reference_catalog":[{"beatmap_id":1,"reference_sha256":"b"*64}]}})
            self.assertTrue(c["baseline"]["registry_required"])
            self.assertIn("Missing reform catalog",blockers(c,db))
            self.assertIn("Missing verified references",blockers(c,db))
    def test_failed_update_retains_published_data(self):
        from unittest.mock import patch
        from tracker.desktop_runtime import perform,status_path
        db=None
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"desktop.db";db.write_bytes(b"old publication")
            bootstrap(db,{})
            with patch("tracker.desktop_runtime.blockers",return_value=["Missing trusted reference"]):
                self.assertEqual(perform(db,"manual"),1)
            self.assertEqual(db.read_bytes(),b"old publication")
            status=json.loads(status_path(db).read_text())
            self.assertEqual(status["state"],"error")
            self.assertIn("Missing trusted reference",status["error"])
if __name__=="__main__":unittest.main()
