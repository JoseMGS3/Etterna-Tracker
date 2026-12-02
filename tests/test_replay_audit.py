import gzip
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from tracker.__main__ import replay_paths
from tracker.replay_audit import parse_input, parse_replay, audit_score

SCORE = SimpleNamespace(chart_key="Xchart", score_key="Sscore", rate=1.2)
INPUT = ("Xchart Sscore 1.200000 0.01 -0.02 nomods 123 3\n"
         "0 1 1.000000 48 0.005000 1 0\n"
         "0 0 1.500000 96 -0.003000 2 0\n"
         "H 96 0\nM 144 1\nX 2 192 1 0\n")


class ReplayAuditTests(unittest.TestCase):
    def test_input_v3_header_and_events(self):
        result = parse_input(INPUT, SCORE)
        self.assertEqual(result["format"], "input_v3")
        self.assertTrue(result["header_verified"])
        self.assertEqual(result["counts"], {"presses": 1, "releases": 1,
                                           "hold_drops": 1, "mines": 1, "misses": 1})
        self.assertEqual(result["columns"], [0])

    def test_reject_bad_header_or_events(self):
        for text in (INPUT.replace("Xchart", "Xother"),
                     INPUT.replace("Sscore", "Sother"),
                     INPUT.replace("1.200000", "1.300000"),
                     INPUT.replace("123 3", "123 2"),
                     INPUT.replace("1.000000", "nan"),
                     INPUT.replace("0 1 1.000000", "0 2 1.000000"),
                     INPUT.replace("H 96 0", "H 96")):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_input(text, SCORE)

    def test_legacy_replay_formats(self):
        self.assertEqual(parse_replay("48 0.005\n96 -0.002\n", False)["format"], "replay_v1")
        result = parse_replay("48 0.005 0\n96 -0.002 1 2\nH 144 1\n", True)
        self.assertEqual(result["format"], "replay_v2")
        self.assertEqual(result["counts"], {"judged_events": 2, "hold_drops": 1})
        self.assertFalse(result["header_verified"])
        self.assertEqual(parse_replay("48 0.005\n", True)["format"], "replay_v1")
        with self.assertRaises(ValueError):
            parse_replay("48 0.005\n96 -0.002 1\n", True)

    def test_compressed_discovery_preference_and_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "Save" / "InputData"
            folder.mkdir(parents=True)
            path = folder / (SCORE.score_key + "z")
            path.write_bytes(gzip.compress(INPUT.encode()))
            replay = root / "Save" / "ReplaysV2"
            replay.mkdir()
            (replay / SCORE.score_key).write_text("48 0.005 0\n")
            self.assertIn("InputDataCompressed", replay_paths(root, SCORE.score_key))
            self.assertEqual(replay_paths(root, "../escape"), {})
            result = audit_score(root, SCORE)
            self.assertEqual(result["preferred_source"], "InputDataCompressed")
            self.assertIsNone(result["player_dan_credit"])
            path.write_bytes(b"broken gzip")
            result = audit_score(root, SCORE)
            self.assertEqual(result["evidence"]["InputDataCompressed"]["status"], "unresolved")
            self.assertEqual(result["preferred_source"], "ReplaysV2")
            path.unlink()
            (replay / SCORE.score_key).unlink()
            self.assertEqual(audit_score(root, SCORE)["status"], "missing")


if __name__ == "__main__":
    unittest.main()
