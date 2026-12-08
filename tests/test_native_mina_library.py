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
