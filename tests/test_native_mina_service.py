import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts.native_mina_service import NativeMinaService,status,probe,cache_path,commands_for,clear_cache
from scripts.native_mina_audit import DEFAULT_ENGINE,SCHEMA,REV,SKILLS
from scripts.native_mina_export import digest,f32
from scripts.native_mina_normalizer import normalize

def fake(engine,commands,timeout=180):
    out=[]
    for c in commands:
        m=c["command"]
        if m=="info":
            out.append({"schema":SCHEMA,"calc_version":527,"binding_revision":REV,"experimental":True,
                        "ssr_goal_cap":.965,"low_acc_cutoff":.9,"ssr_rating_cap":40,"msd_goal":.93,"grind_scaling":True});continue
        v={k:float(len(c["rows"])) for k in SKILLS}
        a={"schema":SCHEMA,"calc_version":527,"mode":m}
        if m=="msd":a["rows"]=[{"rate":f32(r),"values":v} for r in c["rates"]]
        else:
            a["rate"]=f32(c["rate"]);a["rows"]=[{"goal":f32(g),"effective_goal":min(f32(g),f32(.965)),"values":v,"grind_scaler":1.} for g in c["goals"]]
        out.append(a)
    return out

class NativeServiceTests(unittest.TestCase):
    def setup_files(self,tmp):
        root=Path(tmp);engine=root/"test-engine";engine.write_bytes(b"test binary")
        db=root/"desktop.db";db.write_bytes(b"untouched publication")
        return db,engine,{"mina_engine":"native527","mina527_sha256":digest(engine.read_bytes()),"mina527_cache":True}
    def test_opt_in_pin_cache_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            db,engine,c=self.setup_files(tmp)
            s=status(db,c,engine=engine);self.assertTrue(s["trusted"])
            self.assertFalse(cache_path(db,c).exists())
            with self.assertRaises(ValueError):probe(db,dict(c,mina_engine="legacy"),engine=engine,transport=fake)
            with self.assertRaises(ValueError):probe(db,dict(c,mina527_sha256="0"*64),engine=engine,transport=fake)
            self.assertFalse(cache_path(db,c).exists())
            a=probe(db,c,engine=engine,transport=fake);b=probe(db,c,engine=engine,transport=fake)
            self.assertEqual(a["results"],b["results"]);self.assertEqual(a["cache"]["misses"],2)
            self.assertEqual(b["cache"]["hits"],2);self.assertEqual(b["cache"]["misses"],0)
            direct=probe(db,dict(c,mina527_cache=False),engine=engine,transport=fake)
            self.assertEqual(direct["results"],a["results"]);self.assertIsNone(direct["cache"])
            self.assertFalse(a["production_enabled"]);self.assertEqual(db.read_bytes(),b"untouched publication")
            engine.write_bytes(b"changed")
            with self.assertRaises(ValueError):probe(db,c,engine=engine,transport=fake)
    def test_explicit_clear_only_native_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            db,engine,c=self.setup_files(tmp)
            probe(db,c,engine=engine,transport=fake)
            self.assertEqual(clear_cache(db,c)["entries_removed"],2)
            self.assertEqual(probe(db,c,engine=engine,transport=fake)["cache"]["misses"],2)
            self.assertEqual(db.read_bytes(),b"untouched publication")
            import sqlite3
            path=cache_path(db,c);path.unlink()
            from contextlib import closing
            with closing(sqlite3.connect(path)) as con:
                con.execute("CREATE TABLE unrelated(x)");con.commit()
            with self.assertRaises(ValueError):clear_cache(db,c)
            self.assertTrue(path.exists())

    def test_input_and_geometry_rejection(self):
        for rows,specs in [([[16,0]],[{"command":"msd","rates":[1.]}]),
            ([[1,1],[2,0]],[{"command":"msd","rates":[1.]}]),([[1,0]],[{"command":"ssr","rate":2.1,"goals":[.93]}]),
            ([[1,0]],[{"command":"info"}]),([[1,0]],[{"command":"msd","rates":[True]}])]:
            with self.assertRaises(ValueError):commands_for(rows,specs)
        with tempfile.TemporaryDirectory() as tmp:
            db,engine,c=self.setup_files(tmp);root=Path(tmp)/"Etterna";folder=root/"Songs/Pack/Song";folder.mkdir(parents=True)
            source=folder/"a.sm";source.write_text("#OFFSET:0;#BPMS:0=180;#NOTES:dance-single::Hard:5:0,0,0,0,0:\n1000\n0100\n0010\n0001\n;")
            variant="V1:"+digest(source.read_bytes())+":0";spec=[{"command":"msd","rates":[1.]}]
            norm=normalize(source,0,emulate_cache=True)
            with NativeMinaService(db,c,engine=engine,transport=fake) as s:
                a=s.calculate_chart(root,str(source),variant,spec,timing="emulated_cache")
                b=s.calculate_chart(root,str(source),variant,spec,timing="emulated_cache",native_raw=norm["raw_rows"])
                self.assertEqual(a["source_evidence"],"candidate_only");self.assertEqual(b["source_evidence"],"matches_supplied_reference_rows")
                self.assertEqual(a["results"],b["results"]);self.assertEqual(b["cache"]["hits"],1)
                with self.assertRaises(ValueError):s.calculate_chart(root,str(source),variant,spec,timing="unknown")
                with self.assertRaises(ValueError):s.calculate_chart(root,str(source),variant,spec,timing="emulated_cache",native_raw=[[0,15,0.]])
                source.write_text(source.read_text()+"\n// changed")
                with self.assertRaises(ValueError):s.calculate_chart(root,str(source),variant,spec,timing="emulated_cache")
    def test_real_engine_probe(self):
        if not DEFAULT_ENGINE.is_file():self.skipTest("Build native release engine")
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"desktop.db";c={"mina_engine":"native527","mina527_cache":True,"mina527_sha256":digest(DEFAULT_ENGINE.read_bytes())}
            a=probe(db,c);b=probe(db,c)
            self.assertTrue(a["passed"]);self.assertEqual(a["results"],b["results"])
            self.assertEqual(b["cache"]["hits"],2)
