import json
from pathlib import Path
import sqlite3
from contextlib import closing
from tempfile import TemporaryDirectory
import unittest

from scripts.audit_mixed_dan import audit


class MixedAuditTests(unittest.TestCase):
    def test_side_counts_and_rejections_without_writes(self):
        with TemporaryDirectory() as temp:
            db = Path(temp)/"desktop db.sqlite"
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("CREATE TABLE plays (payload TEXT)")
                rows = [
                    dict(category="hybrid", rc=8., ln=9., rate=1.),
                    dict(category="hybrid", rc=8., ln=None, rate=1.1, dan_audit={"rejections":{"ln":"secondary LN credit requires 1.0x"}}),
                    dict(category=None, rc=None, ln=None, rate=.95, dan_audit={"rejections":{"score":"unverified Hybrid side evidence"}}),
                    dict(category="rice", rc=7., ln=None, rate=1.)
                ]
                conn.executemany("INSERT INTO plays VALUES (?)", [(json.dumps(row),) for row in rows])
            before = db.read_bytes()
            result = audit(db, 1)
            self.assertEqual(result["counts"], {"mixed_scores":3,"both":1,"rc_only":1,"inferred_from_hybrid_rejection":1,"neither":1})
            self.assertEqual(len(result["examples"]),1)
            self.assertEqual(result["rejections"]["ln: secondary LN credit requires 1.0x"],1)
            self.assertEqual(db.read_bytes(), before)
