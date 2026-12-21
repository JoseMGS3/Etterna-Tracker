"""R34 desktop release checks. No real installation or score writes."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tracker import desktop_api as api, desktop_runtime as rt


class PublicDesktop(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()/"Test ü space"
        self.db=self.base/"data"/"desktop-ui.db"
        self.game=self.base/"Games"/"Etterna"
        (self.game/"Songs").mkdir(parents=True)
        self.local=self.game/"Save"/"LocalProfiles"
        self.local.mkdir(parents=True)
        for context in (patch.object(Path,"home",return_value=self.base),
                        patch.dict(os.environ,{"ETTERNA_ROOT":str(self.game)},clear=True)):
            context.start()
            self.addCleanup(context.stop)

    def test_clean_and_restart(self):
        p=self.local/"00000071"/"Etterna.xml.gz"
        p.parent.mkdir()
        p.touch()
        c=rt.bootstrap(self.db,{})
        self.assertEqual(Path(c["root"]),self.game)
        self.assertEqual(Path(c["profile"]),p)
        self.assertFalse(c["seed_report"])
        self.assertEqual(c["baseline"],{})
        for key in ("index","state"):
            self.assertEqual(Path(c[key]).parent,self.db.parent)
        self.assertEqual(rt.bootstrap(self.db,{"profile":"other"}),c)
        self.assertFalse(self.db.exists())

    def test_multiple_profiles_require_selection(self):
        for name in ("00000002","00000005"):
            (self.local/name).mkdir()
            (self.local/name/"Etterna.xml").touch()
        self.assertFalse(rt.bootstrap(self.db,{})["profile"])

    def test_empty_profile_list(self):
        self.assertFalse(rt.bootstrap(self.db,{})["profile"])

    def test_read_commands_rejected_before_opening_db(self):
        for action in ("recommended","personal_model","library_parity","library_preview","library_charts"):
            with self.assertRaisesRegex(ValueError,"public edition"):
                api.dispatch(self.db,action,{"engine":"native527","msd_engine":"native527"})

    def test_runtime_boundaries(self):
        controller=rt.Controller(self.db,start_thread=False)
        for action in ("r33_session","native_mina_probe","native_rating_shadow","native_rating_verified","save"):
            with self.assertRaisesRegex(ValueError,"public edition"):
                controller.dispatch(action,{"mina_engine":"native527"})
        self.assertFalse(rt.config_path(self.db).exists())

    def test_no_personal_defaults(self):
        root=Path(__file__).resolve().parents[1]
        for name in ("scripts/desktop_dev.py","tracker/desktop_runtime.py","frontend/src-tauri/src/main.rs"):
            source=(root/name).read_text(encoding="utf-8")
            for token in ("Desktop/a/Etterna","00000002","pruebasgpt","mh-audit-"):
                self.assertNotIn(token,source)
        main=(root/"frontend/src/main.tsx").read_text(encoding="utf-8")
        self.assertIn("experimental&&mode!==",main)
        self.assertIn("{experimental&&<><label>Rating source",main)
        self.assertIn('runtime?.experimental&&screen==="recommended"',main)
        self.assertIn('runtime?.experimental&&screen==="sessions"',main)
        self.assertIn('runtime?.experimental&&<><button',main)
        rust=(root/"frontend/src-tauri/src/main.rs").read_text(encoding="utf-8")
        allowed=next(x for x in rust.splitlines() if "let allowed=if runtime" in x)
        for token in ("recommended","personal_model","r33_session","native_mina","native_rating","library_parity"):
            self.assertNotIn(token,allowed)

    def test_opt_in_denied_for_packaged_runtime(self):
        with patch.dict(os.environ,{"ETTERNA_TRACKER_EXPERIMENTAL":"1"}):
            self.assertTrue(rt.experimental_enabled())
            with patch.object(rt,"bundle_root",return_value=self.base):
                self.assertFalse(rt.experimental_enabled())
                with self.assertRaisesRegex(ValueError,"public edition"):
                    rt.Controller(self.db,start_thread=False).dispatch("r33_session",{})

    def test_session_opt_in_dispatch(self):
        controller=rt.Controller(self.db,start_thread=False)
        with patch.dict(os.environ,{"ETTERNA_TRACKER_EXPERIMENTAL":"1"}), patch("tracker.desktop_sessions.dispatch",return_value={"phase":"idle"}) as dispatch:
            self.assertEqual(controller.dispatch("r33_session",{}),{"phase":"idle"})
            dispatch.assert_called_once_with(controller,{})
