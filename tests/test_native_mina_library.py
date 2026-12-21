import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
from scripts import native_mina_library as lib
from scripts.native_mina_audit import SKILLS
from scripts.native_mina_perf import EngineCache
from scripts.native_mina_service import NativeMinaService
from scripts.native_mina_export import digest
import test_native_mina_service as fixtures

class NativeLibraryTests(unittest.TestCase):
    def test_full_grid_and_comparison(self):
        rows=[{"values":{k:20.123456+i for k in SKILLS}} for i in range(14)]
        raw=":".join(",".join([str(lib.msd_cache_value(20.123456+i))]*8) for i in range(14))
        result={"results":[{"rows":rows}],"rows_sha256":"x","row_count":10}
        payload=lib.grid_payload(result,raw)
        self.assertEqual(payload["comparison"],"exact_cache_match")
        self.assertEqual(payload["max_abs_error"],0)
        self.assertEqual(len(payload["grid"]),14)
        self.assertEqual(lib.values_at(payload,70),payload["grid"][0])
        self.assertEqual(lib.values_at(payload,200),payload["grid"][-1])
        self.assertGreater(lib.values_at(payload,75)["Overall"],payload["grid"][0]["Overall"])
        self.assertEqual(lib.grid_payload(result,None)["comparison"],"missing_reference")
        self.assertEqual(lib.grid_payload(result,raw.replace("20.12","19.12"))["comparison"],"differs_from_cache")
    def test_no_legacy_prefilter(self):
        rows={str(i):("a.sm",None,"x","","") for i in range(50)}
        c=lib.options({"engine":"native527","min_msd":999,"max_msd":1000})
        self.assertEqual(len(lib.selected(rows,c)),50)
        self.assertEqual(len(lib.selected(rows,dict(c,sample_limit=12))),12)
    def test_source_and_result_invalidation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/"a.sm";source.write_text("one")
            item=("a.sm",None,"X1","","")
            tokens,proof,_=lib.source_snapshot(root,source,strict=True)
            v={"inventory_identity":lib.identity(item),"stat_digest":tokens,"source_digest":proof}
            self.assertTrue(lib.valid_result(root,source,item,v,strict=True))
            self.assertFalse(lib.valid_result(root,source,("a.sm","changed","X1","",""),v))
            source.write_text("two")
            self.assertFalse(lib.valid_result(root,source,item,v,strict=True))
            db=root/"library.db"
            with closing(lib.open_db(db,True)) as conn:
                lib.save(conn,"a","ns",v)
                self.assertEqual(lib.load(conn,"ns"),{"a":v});self.assertEqual(lib.load(conn,"other"),{})
                with conn:conn.execute("UPDATE results SET checksum='bad'")
                with self.assertRaises(ValueError):lib.load(conn,"ns")
    def test_fifo_eviction_is_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);engine=root/"engine";engine.write_bytes(b"x")
            cmd=lambda rate:[{"command":"info"},{"command":"msd","rows":[[1,0.],[2,.1]],"rates":[rate]}]
            with patch("scripts.native_mina_perf.MAX_ENTRIES",2):
                with EngineCache(root/"cache.db",engine,create=True,transport=fixtures.fake,evict=True) as cache:
                    for r in (.7,.8,.9):cache.request(engine,cmd(r))
                    self.assertEqual(cache.summary()["entries"],2);self.assertEqual(cache.stats["evictions"],1)
                    cache.request(engine,cmd(.9));self.assertEqual(cache.stats["hits"],1)
                    cache.request(engine,cmd(.7));self.assertEqual(cache.stats["evictions"],2)
    def test_integrated_job_resume_and_query_without_fallback(self):
        import json
        import sqlite3
        from tracker.charts import Chart
        from tracker.desktop_api import SCHEMA,APP,VERSION
        from tracker.desktop_charts import LIBRARY_SCHEMA
        from tracker.desktop_runtime import atomic_json,read_json
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/"Etterna";folder=root/"Songs/Pack/Song";folder.mkdir(parents=True)
            source=folder/"a.sm";source.write_text("#OFFSET:0;#BPMS:0=180;#NOTES:dance-single::Hard:5:0,0,0,0,0:\n1000\n0100\n0010\n0001\n;")
            unsupported=folder/"b.sm";unsupported.write_text("bad simfile")
            db=base/"desktop.db";engine=base/"engine";engine.write_bytes(b"test")
            sha=digest(engine.read_bytes())
            config={"mina_engine":"native527","mina527_sha256":sha,"mina527_cache":True,"root":str(root),
                    "cpu_limit":0,"process_priority":"normal"}
            raw=":".join(",".join(["4"]*8) for _ in range(14))
            rows={"a":(str(source.relative_to(root)),raw,"X1","",""),"b":(str(unsupported.relative_to(root)),raw,"X2","","")}
            index={"X1":[Chart("X1",str(source),"","","hard",5,"A","","dance-single")],
                   "X2":[Chart("X2",str(unsupported),"","","hard",5,"B","","dance-single")]}
            with closing(sqlite3.connect(db)) as conn,conn:
                conn.executescript(SCHEMA)
                for sql in LIBRARY_SCHEMA:conn.execute(sql)
                conn.execute("PRAGMA application_id="+str(APP));conn.execute("PRAGMA user_version="+str(VERSION))
                for k in rows:
                    payload=json.dumps({"chart_id":k,"title":k,"msd":99,"msds":{s:99 for s in SKILLS}})
                    conn.execute("INSERT INTO library VALUES(?,?,?,?,?,?,?,?,?)",(k,k,k,"Pack","Stream",99,"test",rows[k][0],payload))
            def variant(entry):
                if entry.chart_key=="X2":raise NotImplementedError("fixture unsupported")
                return {"file_sha256":digest(source.read_bytes()),"chart_index":0}
            c=lib.options({"engine":"native527","min_msd":0,"max_msd":1000})
            with patch.object(lib,"config_root",return_value=(config,root,engine,sha)), \
                 patch.object(lib,"namespace",return_value="fixture"), \
                 patch.object(lib.legacy,"inventory",return_value=rows), \
                 patch.object(lib,"build_index",return_value=index), \
                 patch.object(lib,"select_variant",side_effect=variant), \
                 patch.object(lib,"NativeMinaService",side_effect=lambda *args,**kw:NativeMinaService(*args,**kw,transport=fixtures.fake)), \
                 patch("tracker.desktop_resources.UpdateResources") as resource:
                resource.return_value.metrics.return_value={};resource.return_value.warning=None
                self.assertEqual(lib.run(db,c),0)
                first=read_json(lib.legacy.status_path(db))
                self.assertEqual((first["calculated"],first["failed"],first["exact_cache_match"]),(1,1,1))
                page=lib.chart_page(db,{"rate":100})
                self.assertEqual(page["items"][0]["msd"],4)
                self.assertEqual(page["items"][1]["msd_comparison"],"unsupported")
                self.assertIsNone(page["items"][1]["msd"])
                self.assertEqual(lib.chart_page(db,{"category":"unsupported"})["total"],1)
                self.assertEqual(lib.run(db,c),0)
                self.assertEqual(read_json(lib.legacy.status_path(db))["cached"],1)
                source.write_text(source.read_text()+"\n// modified")
                stale=lib.chart_page(db,{"category":"stale"})
                self.assertEqual(stale["total"],1);self.assertIsNone(stale["items"][0]["msd"])
                atomic_json(lib.legacy.control_path(db),{"action":"pause"})
                self.assertEqual(lib.run(db,c),0)
                self.assertEqual(read_json(lib.legacy.status_path(db))["state"],"paused")
