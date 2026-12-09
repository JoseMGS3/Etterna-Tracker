import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from scripts import native_mina_gain_scan as scan
from scripts.native_mina_accuracy_backtest import split,metrics

class SessionScanTests(unittest.TestCase):
    def test_stat_digest_equivalence_and_invalidation(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(scan,"_SESSION",None):
            root=Path(tmp);p=root/"a.sm";p.write_bytes(b"old")
            s=scan.SourceScan(root,True)
            self.assertEqual(s.token(p),scan.lib.source_snapshot(root,p,strict=False)[0])
            s.finish();s=scan.SourceScan(root,True);s.token(p)
            self.assertEqual(s.hits,1)
            p.write_bytes(b"changed")
            self.assertEqual(s.token(p),scan.lib.source_snapshot(root,p,strict=False)[0])
            self.assertEqual(s.hits,1)
            p.unlink()
            with self.assertRaises(OSError):s.token(p)

    def test_temporal_and_chart_disjoint_split(self):
        rows=[{"date_time":"2026-01-%02dT00:00:00"%i,"chart_key":str(i%8),"score_key":str(i),
               "rate":1.,"wife":.95} for i in range(1,21)]
        with patch("scripts.native_mina_accuracy_backtest.clean_model_score",return_value=True):
            train,test,cutoff=split(rows)
        self.assertFalse({p["chart_key"] for p in train}&{p["chart_key"] for p in test})
        self.assertTrue(all(p["date_time"][:10]<cutoff.isoformat()[:10] for p in train))
        self.assertAlmostEqual(metrics([(.9,.8)],2)["mae_pp"],10.)
