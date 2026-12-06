import sqlite3
import unittest
from tracker.desktop_api import SCHEMA
from tracker.desktop_charts import LIBRARY_SCHEMA
from tracker.desktop_publish import publish,TABLES

def play(key,title="Song"):
    return (key,"X",title,None,None,None,None,"2026-01-01",1,.95,20,21,"Stream",
            None,None,None,0,0,"failed",1,title.lower(),"{}")

def chart(key):
    return (key,"X","Song",None,None,20,"song","Songs/P/S/s.sm","{}")

def model(keys,links,*,title="Song"):
    return {"plays":[play(k,title) for k in keys],
            "library":[chart(c) for c in sorted(set(links.values()))],
            "skill_scores":[("Stream",k,21) for k in keys],
            "play_charts":list(links.items()),"meta":[("profile",title)]}

class PublishTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)
        for stmt in LIBRARY_SCHEMA:self.db.execute(stmt)
    def tearDown(self):self.db.close()
    def apply(self,m):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return publish(self.db,m)
    def assert_model(self,m):
        for table in TABLES:
            self.assertEqual(set(self.db.execute("SELECT * FROM "+table)),set(m[table]),table)
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(),[])
    def test_cold_warm_changed_removed_and_relinked(self):
        initial=model(["a","b"],{"a":"old","b":"old"})
        cold=self.apply(initial)
        self.assertEqual(cold["plays"]["added"],2)
        before=self.db.total_changes
        warm=self.apply(initial)
        self.assertEqual(warm["plays"]["unchanged"],2)
        self.assertEqual(self.db.total_changes,before)
        next_model=model(["a","c"],{"a":"new","c":"new"},title="Changed")
        delta=self.apply(next_model)
        self.assertEqual(delta["plays"],{"added":1,"changed":1,"removed":1,"unchanged":0})
        self.assertEqual(delta["play_charts"]["changed"],1)
        self.assert_model(next_model)
    def test_rollback_on_invalid_link(self):
        old=model(["a"],{"a":"old"});self.apply(old)
        broken=model(["b"],{"b":"new"})
        broken["play_charts"]=[("b","missing")]
        with self.assertRaises(sqlite3.IntegrityError):self.apply(broken)
        self.assert_model(old)
    def test_duplicate_rejected_before_writes(self):
        old=model(["a"],{"a":"old"});self.apply(old)
        broken=model(["b","b"],{"b":"new"})
        with self.assertRaisesRegex(ValueError,"Duplicate"):self.apply(broken)
        self.assert_model(old)
if __name__=="__main__":unittest.main()
