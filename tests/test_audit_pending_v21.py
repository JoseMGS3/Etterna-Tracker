import unittest

from audit_pending_v21 import select_pending


class PendingAuditSelectionTests(unittest.TestCase):
    def test_selects_targeted_pending_scores_only(self):
        baseline = {
            "schema": "replay-profile-pilot-v20",
            "scores": {
                "score-1": {"status": "pending", "reason": "unmatched replay marker"},
                "score-2": {"status": "pending",
                            "reason": "ambiguous chart source: no candidate passes clock"},
                "score-3": {"status": "simulated",
                            "reason": "unmatched replay marker"},
                "score-4": {"status": "pending", "reason": "unrelated issue"},
            },
        }
        selected = select_pending(baseline)
        self.assertEqual(set(selected), {"score-1", "score-2"})
        self.assertEqual(selected["score-1"]["matched_problem"],
                         "unmatched replay marker")
        self.assertEqual(selected["score-2"]["matched_problem"],
                         "ambiguous chart source")

    def test_selects_target_reason_from_nested_diagnostic(self):
        baseline = {
            "scores": [
                {"score_key": "score-5", "status": "pending",
                 "geometry_diagnostic": {"error": "unsupported osu object type"}},
                {"score_key": "score-6", "status": "pending",
                 "reason": "osu native row overlap or collision"},
            ]
        }
        selected = select_pending(baseline)
        self.assertEqual(set(selected), {"score-5", "score-6"})

    def test_rejects_baseline_without_scores(self):
        with self.assertRaises(ValueError):
            select_pending({"summary": {}})


if __name__ == "__main__":
    unittest.main()
