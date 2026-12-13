import json
import sqlite3
from contextlib import closing
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from tracker.incremental_store import Store,digest,changes,file_hash,stat_token,io_path,canonical_path
from tracker.incremental_index import scan,indexed_sources
from tracker.incremental import group_signatures,stable_group

KEY="X"+"a"*40

def fake_parser(p,token,isolated):
    return file_hash(p),{"native_keys":{KEY:[False]} if p.suffix==".osu" and isolated else {},
                         "format":p.suffix[1:],"difficulties":[]}

class IncrementalTests(unittest.TestCase):
    def test_presentation_namespace_does_not_invalidate_calculations(self):
        from tracker.cache_namespace import backend_namespace,script_namespace,credential_namespace,PRESENTATION_PY
        with TemporaryDirectory() as d:
            base=Path(d)/"tracker";base.mkdir()
            scripts=Path(d)/"scripts";scripts.mkdir()
            (base/"replay_judge.py").write_text("version=1")
            (base/"verified_clear_catalog.json").write_text("{}")
            (scripts/"replay-judge.mjs").write_text("v1")
            code=backend_namespace(base);js=script_namespace(scripts)
            credential=credential_namespace(base)
            for name in PRESENTATION_PY:
                (base/name).write_text("ui=1")
            (scripts/"desktop-dan-plot.mjs").write_text("plot")
            self.assertEqual(backend_namespace(base),code)
            self.assertEqual(script_namespace(scripts),js)
            self.assertEqual(credential_namespace(base),credential)
            (base/"desktop_api.py").write_text("ui=2")
            self.assertEqual(backend_namespace(base),code)
            (base/"verified_clear_catalog.json").write_text('{"version":2}')
            self.assertEqual(backend_namespace(base),code)
            self.assertNotEqual(credential_namespace(base),credential)
            (base/"replay_judge.py").write_text("version=2")
            self.assertNotEqual(backend_namespace(base),code)
            new=backend_namespace(base)
            # A new desktop-prefixed file is not automatically excluded.
            (base/"desktop_future_calculation.py").write_text("new=1")
            self.assertNotEqual(backend_namespace(base),new)
            (scripts/"replay-judge.mjs").write_text("v2")
            self.assertNotEqual(script_namespace(scripts),js)

    def test_calculation_modules_do_not_import_excluded_presentation(self):
        import ast
        from tracker.cache_namespace import PRESENTATION_PY
        base=Path(__file__).resolve().parents[1]/"tracker"
        excluded={Path(p).stem for p in PRESENTATION_PY}
        for p in base.rglob("*.py"):
            # Runtime orchestrates the UI publication, not score calculation.
            if p.relative_to(base).as_posix() in PRESENTATION_PY or p.name=="desktop_runtime.py":
                continue
            for node in ast.walk(ast.parse(p.read_text(encoding="utf-8-sig"),filename=str(p))):
                names=[]
                if isinstance(node,ast.Import):
                    names=[alias.name.split(".")[-1] for alias in node.names]
                elif isinstance(node,ast.ImportFrom):
                    names=[(node.module or "").split(".")[-1]]+[alias.name for alias in node.names]
                self.assertFalse(excluded.intersection(names),f"{p.name} imports excluded presentation: {names}")

    def test_unrelated_database_not_modified(self):
        with TemporaryDirectory() as d:
            path=Path(d)/"other.db"
            with closing(sqlite3.connect(path)) as db:
                with db:
                    db.execute("CREATE TABLE unrelated(x)")
            before=file_hash(path)
            with self.assertRaises(ValueError):
                with Store(path):pass
            self.assertEqual(file_hash(path),before)

    def test_cold_warm_changed_removed_and_alias(self):
        with TemporaryDirectory() as d:
            root=canonical_path(Path(d))/"Songs";root.mkdir()
            osu=root/"a.osu";osu.write_text("one")
            sm=root/"b.sm";sm.write_text("two")
            with Store(Path(d)/"index.db") as s,patch("tracker.incremental_index.parse_file",side_effect=fake_parser) as parse:
                a=scan(s,root,native={str(sm):{KEY}},ns="n")
                self.assertEqual(a["counts"]["files_read"],2)
                self.assertEqual(s.lookup(KEY),[osu,sm])
                b=scan(s,root,native={str(sm):{KEY}},ns="n")
                self.assertEqual(b["counts"]["metadata_hits"],2)
                self.assertEqual(parse.call_count,2)
                sm.write_text("changed contents")
                c=scan(s,root,native={str(sm):{KEY}},ns="n")
                self.assertEqual(c["counts"]["files_read"],1)
                self.assertEqual(c["counts"]["metadata_hits"],1)
                osu.unlink()
                d1=scan(s,root,native={str(sm):{KEY}},ns="n")
                self.assertTrue(d1["complete"])
                self.assertEqual(s.lookup(KEY),[sm])
                e=scan(s,root,native={},ns="parser_changed")
                self.assertEqual(e["counts"]["files_read"],1)
                self.assertEqual(s.lookup(KEY),[])
                f=scan(s,root,native={},ns="parser_changed",strict=True)
                self.assertEqual(f["counts"]["files_read"],1)

    def test_long_paths_are_indexed_and_reused(self):
        with TemporaryDirectory() as d:
            root=canonical_path(Path(d))/"Songs";root.mkdir()
            parent=root/("pack_"+"a"*90)/("song_"+"b"*90)
            p=parent/("difficulty_"+"c"*90+".osu")
            self.assertGreater(len(str(p)),260)
            io_path(parent).mkdir(parents=True)
            io_path(p).write_bytes(b"long chart")
            expected=canonical_path(p)
            try:
                with Store(Path(d)/"index.db") as s,patch("tracker.incremental_index.parse_file",side_effect=fake_parser):
                    cold=scan(s,root,ns="test")
                    self.assertTrue(cold["complete"],cold["errors"])
                    self.assertEqual(s.lookup(KEY),[expected])
                    warm=scan(s,root,ns="test")
                    self.assertTrue(warm["complete"],warm["errors"])
                    self.assertEqual(warm["counts"]["metadata_hits"],1)
                    found,audit=indexed_sources(s,[root],{file_hash(p)})
                    self.assertEqual(canonical_path(next(iter(found.values()))),expected)
            finally:
                # Explicit cleanup also works on a Win32 MAX_PATH process.
                io_path(p).unlink()
                io_path(parent).rmdir()
                io_path(parent.parent).rmdir()

    def test_quick_credential_inventory_revalidates_scope_and_source(self):
        with TemporaryDirectory() as d:
            work=Path(d);root=canonical_path(work)/"Songs";root.mkdir()
            p=root/"a.sm";p.write_text("first")
            with Store(work/"index.db") as s,patch("tracker.incremental_index.parse_file",side_effect=fake_parser):
                sha=file_hash(p)
                cold,a=indexed_sources(s,[root],{sha},quick=True)
                warm,b=indexed_sources(s,[root],{sha},quick=True)
                self.assertEqual(cold,warm)
                self.assertEqual(b["inventory_scans"][0]["counts"]["quick_scope_reused"],1)
                # A new source and an in-place modification invalidate the scope.
                p.write_text("changed source")
                q=root/"b.sm";q.write_text("new source")
                hashes={file_hash(p),file_hash(q)}
                changed,c=indexed_sources(s,[root],hashes,quick=True)
                self.assertEqual(set(changed),hashes)
                self.assertNotIn(sha,changed)
                self.assertEqual(c["inventory_scans"][0]["counts"].get("quick_scope_reused",0),0)
                strict,_=indexed_sources(s,[root],hashes,strict=True,quick=True)
                self.assertEqual(changed,strict)

    def test_cancel_does_not_remove_unseen(self):
        with TemporaryDirectory() as d:
            root=canonical_path(Path(d))/"Songs";root.mkdir()
            p=root/"a.osu";p.write_text("x")
            with Store(Path(d)/"index.db") as s,patch("tracker.incremental_index.parse_file",side_effect=fake_parser):
                scan(s,root,ns="n")
                p.unlink()
                with self.assertRaises(KeyboardInterrupt):scan(s,root,ns="n",stop=lambda:True)
                # Empty folder may finish before a per-file stop; ensure
                # cancellation is checked before starting even an empty scan.
                self.assertEqual(s.lookup(KEY),[p])
                self.assertEqual(s.db.execute("SELECT status FROM jobs ORDER BY id DESC LIMIT 1").fetchone()[0],"cancelled")

    def test_snapshot_delta_and_atomic_replace(self):
        with TemporaryDirectory() as d:
            with Store(Path(d)/"index.db") as s:
                old={"a":("a",{"x":1}),"b":("b",{}),"c":("c",{})}
                new={"a":("a",{"x":1}),"b":("new",{}),"d":("d",{})}
                s.replace_snapshot("profile",old)
                self.assertEqual(changes(s.previous("profile"),new),
                    {"added":["d"],"removed":["c"],"changed":["b"],"unchanged":["a"]})
                s.replace_snapshot("profile",new)
                self.assertEqual(s.previous("profile"),new)
                self.assertEqual(s.previous("other"),{})

    def test_group_signatures_track_rate_replay_arrival_and_source(self):
        with TemporaryDirectory() as d:
            root=canonical_path(Path(d))
            for name in ("Replays","ReplaysV2","InputData"):(root/"Save"/name).mkdir(parents=True)
            chart=root/"song.osu";chart.write_text("abc")
            play={"score_key":"S1","chart_key":KEY,"rate":1.}
            report={"scores":[play],"charts":{KEY:{"path":str(chart),"file_sha256":file_hash(chart)}}}
            _,a,_=group_signatures(report,root)
            (root/"Save/InputData/S1z").write_bytes(b"new replay")
            _,b,_=group_signatures(report,root)
            self.assertNotEqual(a,b)
            report["scores"].append(dict(play,score_key="S2",rate=1.2))
            _,c,_=group_signatures(report,root)
            self.assertNotEqual(b,c)
            chart.write_text("changed")
            with self.assertRaises(ValueError):group_signatures(report,root)

    def test_resolved_signature_paths_parity_and_revalidation(self):
        from tracker.incremental_fast import FileProof
        with TemporaryDirectory() as d:
            root=canonical_path(Path(d))
            for name in ("Replays","ReplaysV2","InputData"):(root/"Save"/name).mkdir(parents=True)
            chart=root/"song.sm";chart.write_bytes(b"chart")
            report={"scores":[{"score_key":"S1","chart_key":KEY,"rate":1.}],
                    "charts":{KEY:{"path":str(chart),"file_sha256":file_hash(chart)}}}
            expected=group_signatures(report,root)
            with Store(root/"index.db") as store:
                proof=FileProof(store,True)
                self.assertEqual(group_signatures(report,root,proof=proof),expected)
                self.assertEqual(group_signatures(report,root,proof=proof),expected)
                proof.verify(strict=True)
                (root/"Save/InputData/S1z").write_bytes(b"arrival")
                with self.assertRaisesRegex(ValueError,"file changed"):
                    group_signatures(report,root,proof=proof)

    def test_only_complete_ordinary_groups_reusable(self):
        good={"status":"simulated","simulation":{"status":"simulated"},"player_dan_credit":None}
        self.assertTrue(stable_group({"a":good}))
        for bad in ("pending","failed","simulated_ambiguous_variant","diagnostic_simulated"):
            self.assertFalse(stable_group({"a":good,"b":dict(good,status=bad)}))
        self.assertFalse(stable_group({"a":dict(good,credit_eligible=False)}))

    def test_snapshot_pipeline_uses_native_identity_across_consecutive_saves(self):
        from types import SimpleNamespace
        from tracker.incremental import run
        from tracker.profile import read_profile
        from tracker.profile_view import read_view
        from tracker.desktop_snapshot import capture
        def xml(keys):
            return ("<Stats><PlayerScores><Chart Key='Xtest'><ScoresAt Rate='1'>"+
                "".join("<Score Key='"+key+"'/>" for key in keys)+
                "</ScoresAt></Chart></PlayerScores></Stats>")
        with TemporaryDirectory() as d:
            work=Path(d);root=work/"native";root.mkdir()
            profile=root/"Etterna.xml";profile.write_text(xml(["S1"]))
            copy1=work/"copy1.xml";sha1,_=capture(profile,copy1)
            def imported(root_arg,profile_arg,*args,**kwargs):
                scores,_=read_profile(profile_arg)
                return {"scores":[s.to_dict() for s in scores],"charts":{}}
            def executed(report,*args,**kwargs):
                # Simulate Etterna saving another score while the job runs.
                profile.write_text(xml(["S1","S2"]))
                rows={p["score_key"]:{"chart_key":p["chart_key"],"rate":p["rate"],
                       "status":"ignored_non_4k","player_dan_credit":None}
                      for p in report["scores"] if p["score_key"] in kwargs["selected_keys"]}
                return {"scores":rows,"performance":{"cache_hits":{},"cache_misses":{}}}
            args=SimpleNamespace(root=root,profile=profile,profile_snapshot=copy1,
                cache=root/"cache.db",index=work/"inventory.db",state=work/"state.db",
                output=work/"first.json",engine=work/"engine",upstream=work/"upstream",
                node="node",workers=1,index_workers=1,batch_groups=256,
                discovery="legacy",source_dir=[],manifest=None,force=True,
                reuse_groups=False,reuse_scores=False,reuse_diagnostics=False,
                fast_metadata=False,no_replay_cache=False,reform_catalog=None,
                verified_references=None)
            with patch("tracker.incremental.dependencies",return_value={}), \
                 patch("tracker.incremental.import_profile",side_effect=imported), \
                 patch("tracker.incremental.execute_profile",side_effect=executed), \
                 patch("tracker.incremental.osu_lifts_disabled",return_value=False):
                first=run(args)
                self.assertEqual(first["incremental"]["profile_sha256"],sha1)
                self.assertEqual(first["incremental"]["changed_scores"]["added"],["S1"])
                self.assertEqual(set(first["scores"]),{"S1"})
                self.assertEqual(read_view(args.index,profile)["profile_sha256"],sha1)
                copy2=work/"copy2.xml";sha2,_=capture(profile,copy2)
                args.profile_snapshot=copy2;args.output=work/"second.json"
                second=run(args)
                self.assertEqual(second["incremental"]["changed_scores"]["added"],["S2"])
                self.assertEqual(second["incremental"]["changed_scores"]["unchanged"],["S1"])
                self.assertEqual(set(second["scores"]),{"S1","S2"})
                self.assertEqual(read_view(args.index,profile)["profile_sha256"],sha2)
                with Store(args.index) as store:
                    self.assertEqual(set(store.previous(str(canonical_path(profile)))),{"S1","S2"})
                    self.assertEqual(store.previous(str(copy1)),{})
                    self.assertEqual(store.previous(str(copy2)),{})
if __name__=="__main__":unittest.main()
