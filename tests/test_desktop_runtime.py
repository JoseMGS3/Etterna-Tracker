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
    def test_native_selection_defaults_and_is_not_forwarded_to_reload(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"desktop.db";c=bootstrap(db,{})
            self.assertEqual(settings(db)["mina_engine"],"legacy")
            self.assertTrue(settings(db)["mina527_cache"])
            with self.assertRaises(ValueError):normalize_changes(c,{"mina_engine":"native527"})
            for bad in ({"mina_engine":"unknown"},{"mina527_sha256":"bad"},{"mina527_cache":"false"}):
                with self.assertRaises(ValueError):normalize_changes(c,bad)
            n=normalize_changes(c,{"mina_engine":"native527","mina527_sha256":"A"*64,"mina527_cache":False})
            self.assertEqual(n["mina527_sha256"],"a"*64)
            self.assertEqual(command_for(c,Path(tmp)/"out.json"),command_for(n,Path(tmp)/"out.json"))

    def test_resource_preferences_migrate_and_validate(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"desktop.db";c=bootstrap(db,{})
            c.pop("cpu_limit");c.pop("process_priority")
            atomic_json(config_path(db),c)
            old=settings(db)
            self.assertEqual(old["cpu_limit"],0)
            self.assertEqual(old["process_priority"],"below_normal")
            new=normalize_changes(old,{"workers":1,"cpu_limit":15,"process_priority":"idle"})
            self.assertEqual(new["cpu_limit"],15)
            self.assertEqual(new["process_priority"],"idle")
            cmd=command_for(new,Path(tmp)/"output.json")
            self.assertEqual(cmd[cmd.index("--index-workers")+1],"1")
            for args in ({"cpu_limit":1},{"cpu_limit":101},{"cpu_limit":True},{"process_priority":"realtime"}):
                with self.assertRaises(ValueError):normalize_changes(old,args)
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
    def test_automatic_retries_after_dependency_restored(self):
        from unittest.mock import patch
        from tracker.desktop_runtime import Controller,status_path
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"desktop.db";profile=Path(tmp)/"Etterna.xml";profile.write_text("new")
            c=bootstrap(db,{})
            c["profile"]=str(profile);atomic_json(config_path(db),c)
            controller=Controller(db,start_thread=False)
            with patch("tracker.desktop_runtime.blockers",return_value=["Missing manifest"]) as check, \
                 patch("tracker.desktop_runtime.needs_update",return_value=True), \
                 patch.object(controller,"start",return_value={"accepted":True}) as launch:
                for _ in range(3):controller.tick()
                self.assertIsNone(controller.attempted)
                self.assertEqual(controller.monitor["state"],"blocked")
                self.assertEqual(json.loads(status_path(db).read_text())["error"],"Missing manifest")
                launch.assert_not_called()
                check.return_value=[];controller.retry_at=0
                controller.tick()
                launch.assert_called_once_with("automatic")
    def test_automatic_compare_and_startup_disabled(self):
        from unittest.mock import patch
        from tracker.desktop_runtime import Controller
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"desktop.db";profile=Path(tmp)/"Etterna.xml";profile.write_text("initial")
            c=bootstrap(db,{})
            c.update(profile=str(profile),update_on_startup=False,auto_update=True)
            atomic_json(config_path(db),c)
            controller=Controller(db,start_thread=False)
            with patch("tracker.desktop_runtime.blockers",return_value=[]), \
                 patch("tracker.desktop_runtime.needs_update",return_value=False) as compare, \
                 patch.object(controller,"start") as launch:
                for _ in range(4):controller.tick()
                compare.assert_not_called()
                profile.write_text("different length")
                for _ in range(3):controller.tick()
                compare.assert_called_once()
                self.assertEqual(controller.monitor["state"],"current")
                launch.assert_not_called()
    def test_profile_conflict_requires_actual_changed_input(self):
        from tracker.desktop_runtime import profile_conflict
        from tracker.incremental_store import file_hash
        with tempfile.TemporaryDirectory() as tmp:
            profile=Path(tmp)/"Etterna.xml";profile.write_text("old")
            sha=file_hash(profile)
            error=ValueError("Profile publication changed during preparation")
            self.assertFalse(profile_conflict(error,profile,sha))
            profile.write_text("new save")
            self.assertTrue(profile_conflict(error,profile,sha))
            self.assertFalse(profile_conflict(ValueError("Dan engine differs from validated publication"),profile,sha))
            self.assertFalse(profile_conflict(error,profile,None))
    def test_profile_conflict_rearms_same_token_after_child_exit(self):
        from unittest.mock import patch,Mock
        from tracker.desktop_runtime import Controller,status_path,PROFILE_RETRY_EXIT
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"desktop.db";profile=Path(tmp)/"Etterna.xml";profile.write_text("new save")
            c=bootstrap(db,{})
            c.update(profile=str(profile));atomic_json(config_path(db),c)
            atomic_json(status_path(db),{"state":"pending","stage":"Profile changed; waiting to retry"})
            controller=Controller(db,start_thread=False);controller.initial=False
            controller.attempted=controller.last_token=profile_token(c);controller.stable=5
            controller.child=Mock(returncode=PROFILE_RETRY_EXIT);controller.child.poll.return_value=PROFILE_RETRY_EXIT
            with patch("tracker.desktop_runtime.blockers",return_value=[]), \
                 patch("tracker.desktop_runtime.needs_update",return_value=True), \
                 patch.object(controller,"start",return_value={"accepted":True}) as launch:
                controller.tick()
                self.assertIsNone(controller.attempted)
                launch.assert_not_called()
                controller.retry_at=0
                for _ in range(3):
                    controller.tick()
                    if launch.called:break
                launch.assert_called_once_with("automatic")
                self.assertEqual(json.loads(status_path(db).read_text())["state"],"pending")
    def test_conflict_with_automatic_updates_disabled_does_not_relaunch(self):
        from unittest.mock import patch,Mock
        from tracker.desktop_runtime import Controller,status_path,PROFILE_RETRY_EXIT
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"desktop.db";profile=Path(tmp)/"Etterna.xml";profile.write_text("new save")
            c=bootstrap(db,{})
            c.update(profile=str(profile),auto_update=False);atomic_json(config_path(db),c)
            atomic_json(status_path(db),{"state":"pending","stage":"Profile changed; waiting to retry"})
            controller=Controller(db,start_thread=False);controller.initial=False
            controller.attempted=controller.last_token=profile_token(c);controller.stable=5
            controller.child=Mock(returncode=PROFILE_RETRY_EXIT);controller.child.poll.return_value=PROFILE_RETRY_EXIT
            with patch.object(controller,"start") as launch:
                controller.tick();controller.retry_at=0
                for _ in range(3):controller.tick()
                launch.assert_not_called()
                self.assertEqual(controller.monitor["state"],"disabled")
    def test_snapshot_capture_preserves_original_bytes_and_detects_change(self):
        from tracker.desktop_snapshot import capture,SnapshotChanged
        from tracker.incremental_store import file_hash
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);profile=root/"Etterna.xml";snapshot=root/"copy.xml"
            profile.write_bytes(b"<Stats/>")
            sha,token=capture(profile,snapshot)
            self.assertEqual(sha,file_hash(snapshot))
            self.assertEqual(token,profile_token({"profile":str(profile)}))
            profile.write_bytes(b"<Stats><PlayerScores/></Stats>")
            self.assertEqual(snapshot.read_bytes(),b"<Stats/>")
            with patch("tracker.desktop_snapshot.file_hash",return_value="changed"):
                with self.assertRaises(SnapshotChanged):capture(profile,root/"second.xml")

    def test_completed_snapshot_rechecks_latest_profile(self):
        from unittest.mock import patch,Mock
        from tracker.desktop_runtime import Controller
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"desktop.db";profile=Path(tmp)/"Etterna.xml";profile.write_text("new")
            c=bootstrap(db,{})
            c.update(profile=str(profile));atomic_json(config_path(db),c)
            controller=Controller(db,start_thread=False);controller.initial=False
            controller.attempted=controller.last_token=profile_token(c);controller.stable=5
            controller.child=Mock(returncode=0);controller.child.poll.return_value=0
            with patch("tracker.desktop_runtime.blockers",return_value=[]), \
                 patch("tracker.desktop_runtime.needs_update",return_value=True), \
                 patch.object(controller,"start",return_value={"accepted":True}) as launch:
                controller.tick()
                launch.assert_called_once_with("automatic")
    def test_busy_update_reports_newer_profile_queued(self):
        from unittest.mock import patch
        from tracker.desktop_runtime import Controller,status_path
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"desktop.db";profile=Path(tmp)/"Etterna.xml";profile.write_text("old")
            c=bootstrap(db,{});c.update(profile=str(profile));atomic_json(config_path(db),c)
            atomic_json(status_path(db),{"state":"running","snapshot_token":profile_token(c)})
            profile.write_text("new save")
            controller=Controller(db,start_thread=False)
            with patch.object(controller,"busy",return_value=True):
                controller.tick()
                self.assertTrue(controller.monitor["queued"])
if __name__=="__main__":unittest.main()


class InterruptedPublicationTests(unittest.TestCase):
    def test_recovery_never_writes_while_update_lock_held(self):
        from tracker.desktop_runtime import Controller,status_path,read_json
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"desktop.db";db.write_bytes(b"published bytes")
            bootstrap(db,{})
            original={"state":"running","stage":"Processing scores","done":4,"total":10}
            atomic_json(status_path(db),original)
            controller=Controller(db,start_thread=False)
            with exclusive(update_lock(db)):
                self.assertFalse(controller.recover_interrupted())
                self.assertEqual(read_json(status_path(db)),original)
            self.assertTrue(controller.recover_interrupted())
            self.assertEqual(read_json(status_path(db))["state"],"error")
            self.assertFalse(controller.recover_interrupted())
            self.assertEqual(db.read_bytes(),b"published bytes")
