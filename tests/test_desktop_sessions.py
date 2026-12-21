import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tracker.desktop_runtime import Controller, atomic_json, exclusive
from tracker import desktop_sessions as api
from scripts import native_mina_r33 as flow, native_mina_generalization_r32b as b
from scripts import native_mina_session_r32 as native, native_mina_export as export
from scripts import native_mina_generalization_r32 as a
from tracker.incremental_store import file_hash


class SessionTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict("os.environ", {"ETTERNA_TRACKER_EXPERIMENTAL": "1"})
        env.start()
        self.addCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.db = self.root / "tracker.db"
        self.db.touch()
        self.controller = Controller(self.db, start_thread=False)
        self.profile = self.root / "Save/LocalProfiles/0001/Etterna.xml"
        self.profile.parent.mkdir(parents=True)
        self.profile.write_text("snapshot")
        self.call("warmup")

    def call(self, op, **kw):
        data = dict(op=op, revision=api.state(self.db)["revision"], **kw)
        return self.controller.dispatch("r33_session", data)

    def test_whitelist_and_double_click(self):
        with self.assertRaises(ValueError):
            self.call("capture", folder="other")
        with self.assertRaises(ValueError):
            self.controller.dispatch("r33_session", dict(op="cancel",revision=0))
        with self.assertRaises(ValueError):
            self.call("finish")
        with exclusive(api.lock(self.db)):
            self.assertTrue(self.controller.busy())
            with self.assertRaises(ValueError):
                self.call("cancel")
        self.call("cancel")
        self.assertEqual(api.state(self.db)["phase"],"idle")

    def test_warmup_capture_and_restore_original_theme(self):
        overlay=self.root/"Themes/Rebirth/BGAnimations/ScreenSelectMusic decorations.lua"
        overlay.parent.mkdir(parents=True)
        overlay.write_bytes(b"return Def.ActorFrame {}")
        original=overlay.read_bytes()
        (self.root/"Save/Preferences.ini").write_text("Theme=Rebirth")
        (self.root/"mina-live-geometry").mkdir()
        (self.root/"mina-live-geometry/manifest.json").touch()

        def prepare(db, cap):
            cap.mkdir()
            atomic_json(cap/"manifest.json",dict(profile_path=str(self.profile),
                root=str(self.root),destination="Save/out.tsv",rating_only=True,profile_sha256=file_hash(self.profile)))
            (cap/"actor.lua").write_text("return Def.ActorFrame {}")

        with patch.object(flow,"DATA",self.root), patch.object(flow,"inputs",return_value={}), \
                patch.object(flow,"ensure_closed"), patch.object(flow.subprocess,"run"), \
                patch.object(flow.Job,"config",return_value=(self.root,self.profile)), \
                patch("scripts.native_mina_live_rating_probe.prepare",prepare):
            self.job().capture()
            self.assertNotEqual(overlay.read_bytes(),original)
            self.assertEqual(api.state(self.db)["phase"],"capture")
            self.job().execute("restore")
            self.assertEqual(overlay.read_bytes(),original)
            self.assertEqual(api.state(self.db)["phase"],"warmup")

    def job(self):
        return flow.Job(self.db,api.state(self.db))

    @contextmanager
    def active(self):
        job = self.job()
        work=job.run/("a"*32)/("b"*32)
        folder=work/"session"
        folder.mkdir(parents=True)
        report=work/"families-0.json"
        report.write_text("{}")
        (work/"search.json").write_text("{}")
        pin=file_hash(report)
        m=dict(kind=b.KIND,r32a_sha256=pin,profile_path=str(self.profile),
            frozen_at="2020-01-01T00:00:00",rating=dict(profile_sha256=file_hash(self.profile),live=dict(Overall=26.)),
            prior_score_hashes={},report_sha256=file_hash(work/"search.json"),
            entries=[dict(index=i,queue=dict(title=f"Song {i}",family=str(i),chart_key=str(i),rate=1),
                          library_metadata={}) for i in (1,2,3,4)])
        a.r30.dump(folder/"frozen.json",m)
        h=file_hash(folder/"frozen.json")
        (folder/"frozen.sha256").write_text(h)
        job.stage("test",phase="capture",work=work.name,original=work.parent.name,profile=str(self.profile),
                  pin=pin,family_report=report.name,manifest_hash=h)
        new=[]
        with patch.object(flow.Job,"config",return_value=(self.root,self.profile)), \
                patch.object(flow,"ensure_closed"),patch.object(native,"R32A_SHA",pin), \
                patch.object(b,"R32A_SHA",pin),patch.object(native,"inventory",return_value=new):
            yield folder,new

    def score(self):
        return SimpleNamespace(score_key="score",chart_key="1",rate=1.,date_time=native.r30.now().split(".")[0],
            grade="Tier10",wife_score=.9,ssr_norm_percent=.96,calc_version=527,valid=True,
            no_chord_cohesion=True,stored_ssrs={},modifiers="")

    def test_changed_profile_never_starts(self):
        with self.active() as (folder,_):
            self.profile.write_text("more warmup")
            with self.assertRaisesRegex(ValueError,"Profile changed"):
                self.job().start()
            self.assertFalse((folder/"session-start.json").exists())

    def test_drafts_missing_scores_and_closed_evidence(self):
        with self.active() as (folder,new):
            self.job().start()
            for i,result in enumerate(("played","not_started","failed","abandoned"),1):
                self.call("mark",index=i,result=result)
            self.call("mark",index=2,result="pending")
            self.call("mark",index=2,result="not_started")
            with self.assertRaisesRegex(ValueError,"Faltan resultados"):
                self.job().review(True)
            self.assertFalse((folder/"session-end.json").exists())
            self.assertFalse(list(folder.glob("note-*.json")))
            new.append(self.score())
            self.job().review(False)
            with self.assertRaises(ValueError):
                self.call("mark",index=1,result="not_started")
            self.job().review(True)
            self.assertEqual(api.state(self.db)["phase"],"closed")
            self.assertEqual(len(list(folder.glob("note-*.json"))),3)
            self.job().check_end()
            with self.assertRaises(ValueError):
                self.call("mark",index=2,result="played")

    def test_duplicate_cannot_be_hidden_as_skip(self):
        with self.active() as (folder,new):
            self.job().start()
            self.call("mark",index=1,result="not_started")
            new.extend([self.score(),self.score()])
            with self.assertRaises(ValueError):
                self.job().review(True)
            self.assertEqual(self.job().s["items"][0]["result"],"conflict")
            self.assertFalse((folder/"session-end.json").exists())

    def test_race_and_invalid_indices(self):
        with self.active():
            self.job().start()
            for index in (0,True,5,-1,"1"):
                with self.assertRaises(ValueError):
                    self.call("mark",index=index,result="played")
            with self.assertRaises(ValueError):
                self.call("mark",index=1,result="completed")
            self.call("mark",index=1,result="not_started")
            with self.assertRaises(ValueError):
                flow.main(self.db,"finish",0)

    def test_revalidate_retry_freezes_only_after_fresh_rating(self):
        job=self.job()
        cap=job.run/("d"*32)
        cap.mkdir()
        profile_sha=file_hash(self.profile)
        job.stage("capture", phase="capture", source=profile_sha, cap=cap.name,
                  manifest="fresh",profile=str(self.profile))
        rating=dict(profile_sha256=profile_sha,capture_manifest_sha256="fresh",live={"Overall":26.})
        prior={"rating":rating,"passed":True}
        def calculate(args,**kwargs):
            if not kwargs:
                return prior
            self.assertEqual(kwargs["reuse"],prior)
            return {"passed":True},dict(kind=b.KIND,r32a_sha256=b.R32A_SHA,
                profile_path=str(self.profile),frozen_at="2020-01-01T00:00:00",rating=rating,
                prior_score_hashes={},entries=[dict(index=1,queue=dict(title="test",rate=1.,family="1"),library_metadata={})])
        calls=[ValueError("Historical cohort unavailable: 439 missing; recover geometry first")]
        def run(*args,**kwargs):
            if calls:raise calls.pop()
            result=calculate(*args,**kwargs)
            if kwargs:native.R32A_SHA=b.R32A_SHA  # Simulate the worker's fresh session import.
            return result
        with patch.object(flow.Job,"config",return_value=(self.root,self.profile)), \
                patch.object(flow.Job,"verify_capture",return_value=cap), patch.object(flow,"inputs",return_value={}), \
                patch("scripts.native_mina_geometry_revalidate.audit",return_value={"passed":True}) as recovery, \
                patch.object(a,"run",side_effect=run), patch.object(native,"inventory",return_value=[]), \
                patch.object(native,"R32A_SHA",native.R32A_SHA), patch.object(b,"R32A_SHA",b.R32A_SHA):
            job.freeze()
            self.assertEqual(recovery.call_count,2)
            self.assertEqual(self.job().s["phase"],"active")
            self.assertTrue((job.session()[1]/"session-start.json").exists())

    def test_no_notes_on_profile_change(self):
        with self.active() as (folder,new):
            self.job().start()
            for index in range(1,5):self.call("mark",index=index,result="not_started")
            with patch.object(flow,"file_hash",side_effect=[file_hash(folder.parent/"families-0.json"),
                              file_hash(folder.parent/"search.json"),"one","two"]):
                with self.assertRaisesRegex(ValueError,"guardando"):
                    self.job().review(True)
            self.assertFalse(list(folder.glob("note-*.json")))
            self.assertFalse((folder/"session-end.json").exists())
