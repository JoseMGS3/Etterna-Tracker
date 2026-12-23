import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing

from scripts.recover_dev_dan_snapshot import recover
from tracker.desktop_api import APP, VERSION, SCHEMA
from tracker.desktop_runtime import baseline
from tracker.incremental_store import file_hash


class RecoverDevDanSnapshotTest(unittest.TestCase):
    def test_independent_snapshot_and_engine_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/"preview"
            destination = Path(tmp)/"dev"
            source.mkdir()
            engine = source/"engine.exe"
            engine.write_bytes(b"fixture")
            report = {"incremental":{"profile_sha256":"fixture","dependencies":{"engine":file_hash(engine)}}}
            report_file = source/"report.json"
            report_file.write_text(json.dumps(report), encoding="utf-8")
            profile = {"name":"test","profile_sha256":"fixture","plays":1}
            with closing(sqlite3.connect(source/"desktop-ui.db")) as db:
                db.executescript(SCHEMA)
                db.execute(f"PRAGMA application_id={APP}")
                db.execute(f"PRAGMA user_version={VERSION}")
                db.execute("INSERT INTO meta VALUES('profile',?)",(json.dumps(profile),))
                db.execute("""INSERT INTO plays(score_key,chart_key,title,rate,rc,has_rc,has_ln,status,unrated,search,payload)
                              VALUES('s','c','test',1,2,1,0,'simulated',0,'test','{}')""")
                db.commit()
            for name in ("inventory.db","state.db"):
                with closing(sqlite3.connect(source/name)) as db:
                    db.execute("CREATE TABLE x (n INTEGER)")
                    db.execute("INSERT INTO x VALUES(1)")
                    db.commit()
            config = {"schema":1,"index":str(source/"inventory.db"),"state":str(source/"state.db"),
                      "engine":str(engine),"last_report":str(report_file),"baseline":baseline(report),
                      "auto_update":True,"update_on_startup":True}
            cfg = source/"desktop-settings.json"
            cfg.write_text(json.dumps(config),encoding="utf-8")
            result = recover(source,destination)
            self.assertEqual(result["rc_credit"],1)
            new = json.loads((destination/cfg.name).read_text(encoding="utf-8"))
            self.assertEqual(new["baseline"],config["baseline"])
            self.assertFalse(new["auto_update"])
            self.assertFalse(new["update_on_startup"])
            self.assertEqual(Path(new["last_report"]).parent,destination)
            self.assertEqual(json.loads(cfg.read_text(encoding="utf-8")),config)
            with closing(sqlite3.connect(new["state"])) as db:
                db.execute("UPDATE x SET n=2")
                db.commit()
            with closing(sqlite3.connect(config["state"])) as db:
                self.assertEqual(db.execute("SELECT n FROM x").fetchone()[0],1)
            with self.assertRaisesRegex(ValueError,"new, separate"):
                recover(source,destination)
            engine.write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError,"engine differs"):
                recover(source,Path(tmp)/"other")
            self.assertFalse((Path(tmp)/"other").exists())
