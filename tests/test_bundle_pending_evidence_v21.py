import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path

from bundle_pending_evidence_v21 import safe_add


class PendingEvidenceBundleTests(unittest.TestCase):
    def test_safe_add_copies_only_requested_file_and_records_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "chart.osu"
            source.write_text("[HitObjects]\n", encoding="utf-8")
            archive_path = root / "evidence.zip"
            manifest = {"files": [], "missing_files": []}
            with zipfile.ZipFile(archive_path, "w") as archive:
                safe_add(archive, manifest, source, "charts/key/chart.osu",
                         kind="chart_source", score_keys=["score"], chart_key="key")
            with zipfile.ZipFile(archive_path) as archive:
                self.assertEqual(archive.read("charts/key/chart.osu"), b"[HitObjects]\n")
            self.assertEqual(len(manifest["files"]), 1)
            self.assertEqual(manifest["files"][0]["sha256"],
                             hashlib.sha256(source.read_bytes()).hexdigest())

    def test_safe_add_records_missing_file_without_failing(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = {"files": [], "missing_files": []}
            with zipfile.ZipFile(Path(tmp) / "evidence.zip", "w") as archive:
                safe_add(archive, manifest, Path(tmp) / "missing.osu",
                         "charts/key/missing.osu", kind="chart_source",
                         score_keys=["score"], chart_key="key")
            self.assertEqual(manifest["files"], [])
            self.assertEqual(len(manifest["missing_files"]), 1)


if __name__ == "__main__":
    unittest.main()
