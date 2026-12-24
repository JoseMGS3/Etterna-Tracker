import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.validate_r44a import validate

class ValidateR44ATests(unittest.TestCase):
    def run_validation(self,scope,updates=None,scope_only=False):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"desktop.db";report=Path(tmp)/"validation.json"
            with patch("scripts.validate_r44a.settings",return_value={"fast_metadata":True,"profile":"profile"}), \
                 patch("scripts.validate_r44a.fingerprint",return_value={"version":"abc"}), \
                 patch("scripts.validate_r44a.native_scope_audit",return_value=scope), \
                 patch("scripts.validate_r44a.input_fingerprint",return_value="test"), \
                 patch("scripts.validate_r44a.file_hash",return_value="profile-hash"), \
                 patch("scripts.validate_r44a.run_update",side_effect=updates or AssertionError("Unexpected update")) as run:
                result=validate(db,report,scope_only=scope_only)
                self.assertTrue(report.is_file())
                return result,run.call_count

    def test_blockers_are_read_only(self):
        result,calls=self.run_validation({"complete":False,"blockers":{"ambiguous_path":1},"fingerprint":"private"})
        self.assertEqual(calls,0)
        self.assertEqual(result["reason"],"unsupported_native_scope")
        self.assertNotIn("fingerprint",result["scope"])

    def test_two_updates_require_actual_shortcut(self):
        # 2 evaluated scores, 1 published play. These counts need not coincide.
        before=({"profile_sha256":"profile-hash","published_at":"old","plays":1,
                 "ratings":{},"calculated_ratings":{},"final_ratings":{}},
                {"x":{"chart_key":"x","rate":1.0}})
        after=(dict(before[0],published_at="fresh"),before[1])
        first={"timings":{"unchanged_seal_written":True},"fast_path":"full",
               "delta":{"unchanged":2},"snapshot_matches_live":True}
        second={"timings":{"scores_to_evaluate":0,"scores_reused":2,
                           "backend_seconds":0,"desktop_seconds":0},
                "delta":{"unchanged":2},"fast_path":"unchanged_inputs","snapshot_matches_live":True}
        result,calls=self.run_validation({"complete":True},[(before,after,first),(after,after,second)])
        self.assertTrue(result["passed"],result)
        self.assertEqual(calls,2)
        result,calls=self.run_validation({"complete":True},[(before,after,first),
                                      (after,after,dict(second,fast_path="full"))])
        self.assertFalse(result["passed"]);self.assertEqual(result["reason"],"unchanged_path_not_used")
        self.assertEqual(calls,2)
        result,calls=self.run_validation({"complete":True},[(before,after,dict(first,timings={}))])
        self.assertFalse(result["passed"]);self.assertEqual(result["reason"],"seal_not_written")
        self.assertEqual(calls,1)

    def test_scope_only(self):
        result,calls=self.run_validation({"complete":True},scope_only=True)
        self.assertTrue(result["scope_passed"])
        self.assertFalse(result["passed"])
        self.assertEqual(calls,0)
