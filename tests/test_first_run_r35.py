import gzip
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from tracker import desktop_runtime as rt, desktop_setup as setup
from tracker.incremental_store import Store
from tracker.dan import DanStateCache


class FirstRun(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name).resolve()
        self.db=self.home/"data"/"desktop-ui.db"
        self.root=self.home/"Games"/"Etterna 0.74 ü"
        self.base=self.root/"Save/LocalProfiles"
        self.xml=self.base/"00000087"/"Etterna.xml"
        self.xml.parent.mkdir(parents=True)
        (self.root/"Songs").mkdir()
        self.xml.write_bytes(b"<Stats><GeneralData><DisplayName>Player A</DisplayName></GeneralData></Stats>")
        for m in (patch.object(Path,"home",return_value=self.home),
                  patch.dict(os.environ,{"ETTERNA_ROOT":str(self.root)})):
            m.start()
            self.addCleanup(m.stop)

    def test_profile_list_and_gzip(self):
        p=self.base/"00000001"/"Etterna.xml.gz"
        p.parent.mkdir()
        p.write_bytes(gzip.compress(self.xml.read_bytes().replace(b"A<",b"B<")))
        r=setup.discover(str(self.root))
        self.assertEqual(len(r["profiles"]),2)
        self.assertEqual(set(r["names"].values()),{"Player A","Player B"})
        self.assertFalse(r["cache"])
        self.assertFalse(rt.bootstrap(self.db,{"root":str(self.root)})["profile"])

    def test_executable_and_cache(self):
        exe=self.root/"Program"/"Etterna.exe"
        exe.parent.mkdir()
        exe.touch()
        (self.root/"Cache").mkdir()
        (self.root/"Cache/cache.db").touch()
        r=setup.discover('"'+str(exe)+'"')
        self.assertEqual(r["root"],str(self.root))
        self.assertTrue(r["cache"])
        self.assertEqual(r["roots"].count(str(self.root)),1)
        self.assertFalse(setup.discover(str(self.home/"wrong"))["root"])

    def test_first_launch_waits_for_confirmation(self):
        rt.bootstrap(self.db,{"root":str(self.root),"profile":str(self.xml)})
        ctrl=rt.Controller(self.db,start_thread=False,first_run=True)
        with patch.object(ctrl,"start") as start:
            for _ in range(5):ctrl.tick()
            start.assert_not_called()
        self.assertEqual(ctrl.monitor["state"],"setup")

    def test_default_and_confirmed_resources(self):
        c=rt.bootstrap(self.db,{"root":str(self.root),"profile":str(self.xml)})
        self.assertEqual((c["workers"],c["cpu_limit"],c["process_priority"]),(2,0,"normal"))
        ctrl=rt.Controller(self.db,start_thread=False,first_run=True)
        with patch.object(rt,"blockers",return_value=[]):
            saved=ctrl.dispatch("save",{"workers":3,"cpu_limit":25,"process_priority":"below_normal"})
        self.assertTrue(saved["saved"])
        c=rt.settings(self.db)
        self.assertEqual((c["workers"],c["cpu_limit"],c["process_priority"]),(3,25,"below_normal"))
        with patch.object(ctrl,"start") as start:
            for _ in range(5):ctrl.tick()
            start.assert_not_called()
        ui=(Path(__file__).resolve().parents[1]/"frontend/src/first-run.tsx").read_text(encoding="utf-8")
        self.assertIn("pickEtternaFolder()",ui)
        self.assertIn("saveSettings({root:result.root,profile,workers,cpu_limit:cpuLimit,process_priority:priority})",ui)
        self.assertLess(ui.index("await saveSettings("),ui.index("await updateProfile()"))

    def test_new_databases_and_restart(self):
        c=rt.bootstrap(self.db,{})
        c["root"]=str(self.root)
        setup.prepare_storage(c,self.db)
        with Store(c["index"]) as store:
            self.assertEqual(store.db.execute("select count(*) from snapshots").fetchone()[0],0)
        with DanStateCache(c["state"]) as cache:cache.put("dan","key",{"n":9})
        setup.prepare_storage(c,self.db)
        with DanStateCache(c["state"]) as cache:self.assertEqual(cache.get("dan","key"),{"n":9})
        self.assertFalse(self.db.exists())

    def test_foreign_db(self):
        c=rt.bootstrap(self.db,{})
        c["root"]=str(self.root)
        conn=sqlite3.connect(c["state"])
        conn.execute("create table other(x)")
        conn.close()
        with self.assertRaises(ValueError):setup.prepare_storage(c,self.db)

    def test_protected_storage(self):
        c=rt.bootstrap(self.db,{})
        c.update(root=str(self.root),index=str(self.root/"unsafe.db"))
        with self.assertRaises(ValueError):setup.prepare_storage(c,self.db)
        self.assertFalse((self.root/"unsafe.db").exists())

    def test_partial_header(self):
        self.xml.write_text("<Stats><GeneralData>")
        self.assertEqual(setup.label(self.xml),"")
