import os
import tempfile
import unittest
from contextlib import closing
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
    def test_directory_entry_stamp_is_not_the_paired_lstat(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve()
            child=root/"pack";child.mkdir()
            (child/"chart.sm").write_bytes(b"chart")
            expected=q.tree(root)
            real_scandir=os.scandir
            st=child.lstat()
            stale=SimpleNamespace(**{name:getattr(st,name) for name in
                ("st_mode","st_size","st_mtime_ns","st_ctime_ns","st_dev","st_ino")})
            stale.st_mtime_ns-=100
            entry=SimpleNamespace(name=child.name,path=str(child),stat=lambda **_:stale)
            cm=MagicMock()
            cm.__enter__.return_value=iter([entry])
            with patch.object(q.os,"scandir",side_effect=lambda p:
                    cm if Path(p)==q.io_path(root) else real_scandir(p)):
                self.assertEqual(q.tree(root),expected)

    def test_real_directory_change_still_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve()
            original=Path.lstat
            calls=0
            def changed(p):
                nonlocal calls
                if q.io_path(root)==p:
                    calls+=1
                    if calls==2:
                        (root/"new.sm").write_bytes(b"new")
                        stamp=original(p).st_mtime_ns
                        os.utime(p,ns=(stamp,stamp-10_000_000_000))
                return original(p)
            with patch.object(Path,"lstat",changed):
                with self.assertRaisesRegex(ValueError,"Source directory changed"):
                    q.tree(root)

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
        for key in ("reform_required","registry_required","verified_practice","manifest_sha256","needs_seed"):
            self.assertFalse(q.supported({"fast_metadata":True,"baseline":{key:True}}))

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
                 patch.object(r,"published",return_value=pub), \
                 patch.object(q,"input_fingerprint",return_value="same"), \
                 patch.object(r.subprocess,"Popen",side_effect=AssertionError("backend must not run")):
                self.assertEqual(r.perform(db,"manual"),0)
            status=r.read_json(r.status_path(db))
            self.assertEqual(status["fast_path"],"unchanged_inputs")
            self.assertEqual(status["timings"]["scores_to_evaluate"],0)
            self.assertEqual(db.read_bytes(),b"desktop")
            self.assertEqual(report.read_bytes(),b"report")
            self.assertEqual(r.read_json(q.seal_path(db)),seal)


class PublicUpdateTests(unittest.TestCase):
    def test_deferred_flag_without_experimental_mode(self):
        from tracker import desktop_runtime as r
        c={k:k for k in ("root","profile","index","state","engine","upstream")}
        c.update(fast_metadata=True,workers=2,verified_practice=False,source_dirs=[])
        with patch.dict(os.environ,{},clear=True):
            self.assertIn("--reuse-deferred",r.command_for(c,"out"))
            self.assertNotIn("--reuse-deferred",r.command_for(c,"out",full=True))
            self.assertNotIn("--reuse-deferred",r.command_for(dict(c,manifest="custom.json"),"out"))
            self.assertNotIn("--reuse-deferred",r.command_for(dict(c,fast_metadata=False),"out"))
        with patch.object(r,"bundle_root",return_value=Path("runtime")),patch.object(r,"node_binary",return_value="runtime/node/node.exe"):
            cmd=r.command_for(c,"out")
            self.assertEqual(cmd[cmd.index("--node")+1],"runtime/node/node.exe")
            self.assertIn("--reuse-deferred",cmd)

class NativeScopeTests(unittest.TestCase):
    @staticmethod
    def setup_cache(root):
        import sqlite3
        (root/"Songs").mkdir()
        (root/"Cache").mkdir()
        db=root/"Cache/cache.db"
        with closing(sqlite3.connect(db)) as con, con:
            con.executescript("""
              CREATE TABLE songs(ID INTEGER PRIMARY KEY,TITLE TEXT,ARTIST TEXT,CREDIT TEXT);
              CREATE TABLE steps(CHARTKEY TEXT,STEPFILENAME TEXT,CHARTNAME TEXT,DESCRIPTION TEXT,
                  DIFFICULTY INTEGER,METER INTEGER,STEPSTYPE TEXT,CREDIT TEXT,MSD TEXT,SONGID INTEGER);
              INSERT INTO songs VALUES(1,'Chart','Artist','Charter');
            """)
        return db

    @staticmethod
    def insert(db,key,path,name="chart"):
        import sqlite3
        with closing(sqlite3.connect(db)) as con, con:
            if isinstance(name,bytes):
                con.execute("""INSERT INTO steps VALUES(?,?,CAST(? AS TEXT),'',1,1,'dance-single','','',1)""",
                            (key,path,name))
            else:
                con.execute("""INSERT INTO steps VALUES(?,?,?,'',1,1,'dance-single','','',1)""",
                            (key,path,name))

    def test_index_errors_and_extra_extensions_covered_without_repair(self):
        from tracker.charts import build_index,resolve_chart
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp).resolve()
            db=self.setup_cache(root)
            self.insert(db,"X1","Songs/extra.dwi",b"\xff")
            self.insert(db,"X2","Songs/other.unknown")
            self.insert(db,"X3","")
            # Damaged chart key is discarded by build_index but still
            # represented by the desktop library reader.
            import sqlite3
            with closing(sqlite3.connect(db)) as con, con:
                con.execute("""INSERT INTO steps VALUES(CAST(? AS TEXT),?,'','',1,1,'dance-single','','',1)""",
                            (b"X\xff","Songs/ui-only.sm"))
            index=build_index(root)
            self.assertEqual(resolve_chart(index,"X1")[0],"unresolved")
            self.assertEqual(resolve_chart(index,"X3")[0],"unresolved")
            result=q.native_scope_audit({"root":str(root)})
            self.assertTrue(result["complete"],result)
            self.assertEqual(result["counts"]["index_rows"],3)
            self.assertEqual(result["counts"]["library_rows"],4)
            self.assertEqual(result["counts"]["unresolved_index_rows"],2)
            self.assertEqual(result["counts"]["songs_paths"],3)
            before=q.tree(root/"Songs")
            (root/"Songs"/"extra.dwi").write_text("new")
            self.assertNotEqual(before,q.tree(root/"Songs"))

    def test_external_named_file_and_absent_ancestor_are_bound(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp).resolve()
            db=self.setup_cache(root)
            path=root/"older"/"folder"/"chart.sm"
            self.insert(db,"X",str(path))
            first=q.native_scope_audit({"root":str(root)})
            self.assertTrue(first["complete"],first)
            self.assertEqual(first["counts"]["explicit_local_absent"],1)
            path.parent.mkdir(parents=True);path.write_text("first")
            second=q.native_scope_audit({"root":str(root)})
            self.assertTrue(second["complete"],second)
            self.assertEqual(second["counts"]["explicit_local_present"],1)
            self.assertNotEqual(first["fingerprint"],second["fingerprint"])
            path.write_text("second changed")
            third=q.native_scope_audit({"root":str(root)})
            self.assertNotEqual(second["fingerprint"],third["fingerprint"])
            path.unlink()
            fourth=q.native_scope_audit({"root":str(root)})
            self.assertEqual(fourth["counts"]["explicit_local_absent"],1)
            self.assertNotEqual(third["fingerprint"],fourth["fingerprint"])

    def test_linked_external_ancestor_and_traversal_block(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp).resolve()
            db=self.setup_cache(root)
            (root/"other").mkdir();(root/"other"/"a.sm").write_text("chart")
            try:(root/"linked").symlink_to(root/"other",target_is_directory=True)
            except OSError:self.skipTest("Symlinks unavailable")
            self.insert(db,"X",str(root/"linked"/"a.sm"))
            result=q.native_scope_audit({"root":str(root)})
            self.assertFalse(result["complete"])
            self.assertIn("unverified_external_reference",result["blockers"])
            self.insert(db,"Y","Songs/../other/a.sm")
            result=q.native_scope_audit({"root":str(root)})
            self.assertIn("ambiguous_path",result["blockers"])

    def test_fingerprint_covers_unusual_extension_and_extra_paths(self):
        from tracker.incremental_store import file_hash
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp).resolve()
            db=self.setup_cache(root)
            profile=root/"profile.xml";profile.write_text("profile")
            inside=root/"Songs"/"source.dwi";inside.write_text("a")
            outside=root/"older.ssc";outside.write_text("b")
            self.insert(db,"X1",str(inside))
            self.insert(db,"X2",str(outside))
            c={"root":str(root),"profile":str(profile),"engine":"unused","upstream":"unused"}
            sha=file_hash(profile)
            deps={"cache":file_hash(db),"cache_wal":None}
            with patch("tracker.incremental.dependencies",return_value=deps) as dependencies, \
                 patch("tracker.incremental_index.namespace",return_value="ns"), \
                 patch("tracker.bundled_runtime.node_binary",return_value="bundled/node.exe"):
                q.input_fingerprint(c,sha)
                self.assertEqual(dependencies.call_args.args[0].node,"bundled/node.exe")
                first=q.input_fingerprint(c,sha)
                self.assertEqual(first,q.input_fingerprint(c,sha))
                inside.write_text("changed")
                second=q.input_fingerprint(c,sha)
                self.assertNotEqual(first,second)
                outside.write_text("changed again")
                third=q.input_fingerprint(c,sha)
                self.assertNotEqual(second,third)
                with patch("tracker.incremental.dependencies",return_value={"cache":"stale","cache_wal":None}):
                    with self.assertRaisesRegex(ValueError,"Native cache changed"):
                        q.input_fingerprint(c,sha)
