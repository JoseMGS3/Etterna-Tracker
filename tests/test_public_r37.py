import json
import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from tracker.desktop_api import APP, VERSION, SCHEMA, dispatch
from tracker.desktop_charts import LIBRARY_SCHEMA
from tracker.desktop_health import check
from tracker.profile_view import compose
from tracker.ssr import SKILLSETS

class HealthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name)/"desktop.db"
        self.ratings = dict.fromkeys(SKILLSETS, None)
        calc = {"rc": None, "ln": None}
        self.final = compose(calc)
        with closing(sqlite3.connect(self.db)) as c, c:
            c.executescript(SCHEMA)
            for sql in LIBRARY_SCHEMA:c.execute(sql)
            c.execute(f"PRAGMA application_id={APP}")
            c.execute(f"PRAGMA user_version={VERSION}")
            profile = {"name": "PRIVATE_NAME", "native_profile": "PRIVATE_PATH",
                       "plays": 0, "library_count": 0, "metadata_coverage": 0,
                       "ratings": self.ratings, "calculated_ratings": calc, "final_ratings": self.final}
            history = {"dan": {"current": self.final,"points":[]},
                       "native":{"current":self.ratings,"points":[]}}
            for key, val in {"profile":profile, "progression":history,"clears":{},"contribution_inputs":{}}.items():
                c.execute("INSERT INTO meta VALUES (?,?)",(key,json.dumps(val)))
    def change(self,key,fn):
        with closing(sqlite3.connect(self.db)) as c, c:
            data=json.loads(c.execute("SELECT value FROM meta WHERE key=?",(key,)).fetchone()[0])
            fn(data)
            c.execute("UPDATE meta SET value=? WHERE key=?",(json.dumps(data),key))
    def test_valid_empty_profile_and_no_mutation(self):
        before=self.db.read_bytes()
        self.assertTrue(dispatch(self.db,"health",{})["ok"])
        self.assertEqual(before,self.db.read_bytes())
    def test_invalid_counts_and_dan(self):
        def corrupt(p):
            p["plays"]=7
            p["final_ratings"]["rice"]["final_raw"]=5
        self.change("profile",corrupt)
        r=check(self.db)
        self.assertFalse(r["ok"])
        errors={x["code"] for x in r["checks"] if x["status"]=="error"}
        self.assertTrue({"play_count","dan_floor","dan_current"}<=errors)
    def test_native_history_warning_not_failure(self):
        def history(p):
            p["native"]["points"]=[{"date":"2026-01-01","ratings":self.ratings,"selected":1}]
            p["native"]["terminal_matches_current"]=False
        self.change("progression",history)
        r=check(self.db)
        self.assertTrue(r["ok"])
        self.assertIn({"code":"native_terminal_matches","status":"warning"},r["checks"])
    def test_invalid_history_order(self):
        def history(p):
            p["dan"]["points"]=[{"date":d,"ratings":{},"selected":1} for d in ("2026-02-01","2026-01-01")]
        self.change("progression",history)
        self.assertFalse(check(self.db)["ok"])
    def test_missing_database_not_created(self):
        missing=self.db.with_name("missing.db")
        self.assertFalse(check(missing)["ok"])
        self.assertFalse(missing.exists())
    def test_export_anonymous(self):
        response=dispatch(self.db,"export_health",{})
        path=Path(response["path"])
        self.assertEqual(path.parent,self.db.parent/"diagnostics")
        content=path.read_text()
        self.assertNotIn("PRIVATE",content)
        self.assertEqual(json.loads(content),response["report"])
    def test_experimental_routes_still_blocked(self):
        for route in ("recommended","personal_model","library_parity"):
            with self.assertRaises(ValueError):dispatch(self.db,route,{})
if __name__=="__main__":unittest.main()
