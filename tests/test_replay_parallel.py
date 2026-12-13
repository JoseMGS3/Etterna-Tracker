import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from tracker.replay_parallel import worker_count, partition_report, execute_profile, ReplaySession
from tracker.dan import DanStateCache
from tracker.replay_judge import ReplayJudge, CachedReplayJudge


class ReplayParallelTests(unittest.TestCase):
    def test_serial_session_reuses_worker_and_closes(self):
        from unittest.mock import Mock
        with patch("tracker.replay_parallel._Worker") as factory:
            worker=factory.return_value
            worker.run.return_value=({"a":{}},{"hits":{},"misses":{}})
            with ReplaySession("engine","upstream","node",None,workers=1) as session:
                self.assertEqual(list(session.run([{}],"root",0,False,{"a"},True))[0][0],{"a":{}})
                list(session.run([{}],"root",0,False,{"a"},True))
                self.assertEqual(session.batches,2)
                factory.assert_called_once()
                worker.close.assert_not_called()
            worker.close.assert_called_once()

    def test_worker_count(self):
        with patch("tracker.replay_parallel.os.cpu_count", return_value=16):
            self.assertEqual(worker_count("auto"), 4)
        with patch("tracker.replay_parallel.os.cpu_count", return_value=1):
            self.assertEqual(worker_count("auto"), 1)
        self.assertEqual(worker_count("4"), 4)
        for value in ("0", "-1", "33", "bad"):
            with self.assertRaises(ValueError):
                worker_count(value)

    def test_partition_keeps_all_chart_rates_even_with_selection(self):
        report = {"scores": [
            {"score_key": "s1", "chart_key": "a", "rate": 1},
            {"score_key": "s2", "chart_key": "b", "rate": 1},
            {"score_key": "s3", "chart_key": "a", "rate": 1.2},
            {"score_key": "s4", "chart_key": "c", "rate": 1}],
            "charts": {"a": {"notes": [(0, 0, None)]}, "b": {"notes": []}}}
        shards = partition_report(report, 2, {"s3", "s4"})
        self.assertEqual(len(shards), 2)
        self.assertEqual({p["score_key"] for shard in shards for p in shard["scores"]},
                         {"s1", "s3", "s4"})
        self.assertEqual(sum(any(p["chart_key"] == "a" for p in shard["scores"])
                             for shard in shards), 1)

    @unittest.skipUnless(os.environ.get("ETTERNA_REPLAY_REFERENCE"),
                         "pinned upstream checkout not configured")
    def test_spawn_and_serial_have_identical_results(self):
        # Invalid scores need no Rust calculation; use an idle executable.
        # This still exercises actual spawned Node workers and SQLite WAL.
        report = {"scores": [
            {"score_key": "s1", "chart_key": "a", "rate": 1, "modifiers": "Left"},
            {"score_key": "s2", "chart_key": "b", "rate": 1, "modifiers": "Right"},
            {"score_key": "s3", "chart_key": "a", "rate": 1, "modifiers": "NoHolds"}],
            "charts": {}}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "state.sqlite3"
            with DanStateCache(path) as state:
                state.db.execute("PRAGMA journal_mode=WAL")
            args = (report, root, Path(sys.executable),
                    Path(os.environ["ETTERNA_REPLAY_REFERENCE"]).resolve(), "node", path)
            serial = execute_profile(*args, workers=1, full=True)
            parallel = execute_profile(*args, workers=2, full=True)
            self.assertEqual(parallel.pop("performance")["workers"], 2)
            serial.pop("performance")
            self.assertEqual(serial, parallel)
            self.assertEqual(list(serial["scores"]), list(parallel["scores"]))
            with ReplaySession(*args[2:],workers=2) as session:
                first=execute_profile(*args,workers=2,full=True,session=session,selected_keys={"s1","s3"})
                second=execute_profile(*args,workers=2,full=True,session=session,selected_keys={"s2"})
                self.assertEqual(session.batches,2)
                self.assertEqual(first["scores"]|second["scores"],serial["scores"])

    @unittest.skipUnless(os.environ.get("ETTERNA_REPLAY_REFERENCE"),
                         "pinned upstream checkout not configured")
    def test_real_cache_hit_and_changed_request(self):
        from tracker.replay_events import decode_input_timeline
        from tracker.replay_judge import prepare_request
        from types import SimpleNamespace
        timeline = decode_input_timeline(
            "Xchart Sscore 1 0 0 nomods 123 3\n"
            "0 1 1 48 0 1 0\n0 0 1.02 48 .02 1 0\n",
            SimpleNamespace(chart_key="Xchart", score_key="Sscore", rate=1))
        request = prepare_request(timeline, [(0, 1000, None)], 8,
            {"anchors": 1, "unmatched_press_references": 0,
             "global_corrected_max_abs_ms": 0}, chart_category="rice")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cache.sqlite3"
            upstream = os.environ["ETTERNA_REPLAY_REFERENCE"]
            with DanStateCache(path) as state, ReplayJudge(upstream) as worker:
                cached = CachedReplayJudge(worker, state)
                expected = cached.judge(request)
                self.assertEqual(state.misses["replay"], 1)
            with DanStateCache(path) as state, ReplayJudge(upstream) as worker:
                cached = CachedReplayJudge(worker, state)
                with patch.object(worker, "judge", side_effect=AssertionError("unexpected recompute")):
                    self.assertEqual(cached.judge(request), expected)
                self.assertEqual(state.hits["replay"], 1)
                cached.judge(dict(request, od=9))
                self.assertEqual(state.misses["replay"], 1)
