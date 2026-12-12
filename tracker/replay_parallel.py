"""Spawn-safe profile parallelism, one independent engine pair per shard."""
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import nullcontext, ExitStack
from multiprocessing.util import Finalize
import multiprocessing
import os
import sys
import time

from .dan import DanEngine, CachedDanEngine, DanStateCache
from .replay_judge import ReplayJudge, CachedReplayJudge


def worker_count(value):
    if value == "auto":
        return max(1, min(4, (os.cpu_count() or 1) // 2))
    try:
        count = int(value)
    except (ValueError, TypeError):
        raise ValueError("--workers must be an integer from 1 to 32 or auto") from None
    if not 1 <= count <= 32:
        raise ValueError("--workers must be an integer from 1 to 32 or auto")
    return count


def partition_report(report, workers, selected_keys=None):
    """Keep every chart and all its played rates together, balance note work."""
    groups = defaultdict(list)
    for play in report["scores"]:
        groups[play["chart_key"]].append(play)
    groups = {ck: plays for ck, plays in groups.items()
              if not selected_keys or any(p["score_key"] in selected_keys for p in plays)}
    if not groups:
        return []
    shards = [{"scores": [], "charts": {}, "replay_candidates": {}, "chart_issues": {}} for _ in range(min(workers, len(groups)))]
    costs = [0] * len(shards)
    charts = report["charts"]
    def cost(ck):
        chart = charts.get(ck) or {}
        return max(1, len(chart.get("notes") or ())) * len(groups[ck])
    for ck in sorted(groups, key=lambda key: (-cost(key), key)):
        idx = min(range(len(shards)), key=lambda i: (costs[i], i))
        shards[idx]["scores"].extend(groups[ck])
        if ck in charts:
            shards[idx]["charts"][ck] = charts[ck]
        for field in ("replay_candidates", "chart_issues"):
            if ck in report.get(field, {}):
                shards[idx][field][ck] = report[field][ck]
        costs[idx] += cost(ck)
    return shards


class _Worker:
    """Own one engine pair and one database connection for a replay session."""
    def __init__(self,engine,upstream,node,state_path,replay_cache):
        self.stack=ExitStack()
        try:
            self.state=self.stack.enter_context(DanStateCache(state_path)) if state_path else None
            native=self.stack.enter_context(DanEngine(engine))
            raw=self.stack.enter_context(ReplayJudge(upstream,node))
            self.worker=CachedDanEngine(native,self.state) if self.state else native
            self.judge=CachedReplayJudge(raw,self.state) if self.state and replay_cache else raw
        except BaseException:
            self.stack.close()
            raise

    def close(self):
        self.stack.close()

    def run(self,report,root,limit,reference_only,selected_keys,full):
        from .replay_rice_pilot import pilot
        before=self.state.summary() if self.state else {"hits":{},"misses":{}}
        result=pilot(report,root,self.worker,self.judge,limit=limit,
                     reference_only=reference_only,selected_keys=selected_keys,full=full)
        after=self.state.summary() if self.state else {"hits":{},"misses":{}}
        stats={k:{n:v-before[k].get(n,0) for n,v in values.items()} for k,values in after.items()}
        return result["scores"],stats

_PROCESS_WORKER=None

def _init_worker(engine,upstream,node,state_path,replay_cache):
    global _PROCESS_WORKER
    _PROCESS_WORKER=_Worker(engine,upstream,node,state_path,replay_cache)
    # multiprocessing finalizers run on normal pool shutdown (including Windows).
    Finalize(None,_PROCESS_WORKER.close,exitpriority=10)

def _persistent_shard(report,root,limit,reference_only,selected_keys,full):
    if _PROCESS_WORKER is None:raise RuntimeError("Replay worker not initialized")
    return _PROCESS_WORKER.run(report,root,limit,reference_only,selected_keys,full)

def _run_shard(report,root,engine,upstream,node,state_path,
               limit,reference_only,selected_keys,full,replay_cache):
    worker=_Worker(engine,upstream,node,state_path,replay_cache)
    try:return worker.run(report,root,limit,reference_only,selected_keys,full)
    finally:worker.close()

class ReplaySession:
    """Lazily start a single pool per update, preserving chunk checkpoints."""
    def __init__(self,engine,upstream,node,state_path,*,workers,replay_cache=True):
        self.args=(engine,upstream,node,state_path,replay_cache)
        self.workers=workers
        self.pool=None;self.local=None;self.batches=0
    def __enter__(self):return self
    def __exit__(self,*exc):
        try:
            if self.pool is not None:self.pool.shutdown(wait=True,cancel_futures=True)
        finally:
            if self.local is not None:self.local.close()
    def run(self,shards,root,limit,reference_only,selected_keys,full):
        self.batches+=1
        args=(root,limit,reference_only,selected_keys,full)
        if self.workers==1:
            if self.local is None:self.local=_Worker(*self.args)
            for shard in shards:yield self.local.run(shard,*args)
        elif shards:
            if self.pool is None:
                self.pool=ProcessPoolExecutor(max_workers=self.workers,
                    mp_context=multiprocessing.get_context("spawn"),
                    initializer=_init_worker,initargs=self.args)
            tasks=[self.pool.submit(_persistent_shard,shard,*args) for shard in shards]
            for task in as_completed(tasks):yield task.result()

def execute_profile(report, root, engine, upstream, node, state_path, *,
                    workers=1, limit=0, reference_only=False,
                    selected_keys=None, full=False, replay_cache=True, session=None):
    """Parallel full run with deterministic original score ordering.

    Nonzero successful-score limits must use the original serial order.
    Each worker owns its SQLite connection (WAL, short transactions, 60s
    busy timeout) and its own persistent Rust/Node subprocesses.
    """
    from .replay_rice_pilot import summarize_results
    from .replay_geometry import osu_lifts_disabled
    started = time.perf_counter()
    selected_keys = selected_keys or set()
    workers = 1 if limit else workers
    args = (root, engine, upstream, node, state_path, limit,
            reference_only, selected_keys, full, replay_cache)
    results, hits, misses = {}, defaultdict(int), defaultdict(int)

    def merge(item):
        scores, stats = item
        if results.keys() & scores.keys():
            raise ValueError("duplicate score keys across replay workers")
        results.update(scores)
        for key, value in stats["hits"].items():
            hits[key] += value
        for key, value in stats["misses"].items():
            misses[key] += value

    if session is not None:
        if session.workers!=workers or session.args!=(engine,upstream,node,state_path,replay_cache):
            raise ValueError("Replay session configuration differs")
        shards=[report] if workers==1 else partition_report(report,workers,selected_keys)
        actual=len(shards)
        for item in session.run(shards,root,limit,reference_only,selected_keys,full):merge(item)
    elif workers == 1:
        actual = 1
        merge(_run_shard(report, *args))
    else:
        shards = partition_report(report, workers, selected_keys)
        actual = len(shards)
        if actual == 1:
            merge(_run_shard(shards[0], *args))
        elif actual:
            # Explicit spawn works on Windows and prevents inherited DB/pipe state.
            with ProcessPoolExecutor(max_workers=actual,
                                     mp_context=multiprocessing.get_context("spawn")) as pool:
                tasks = [pool.submit(_run_shard, shard, *args) for shard in shards]
                for future in as_completed(tasks):
                    merge(future.result())
                    print(f"Replay workers: {len(results)} scores processed", file=sys.stderr)

    # Preserve the serial pilot's original order and summary semantics.
    ordered = {p["score_key"]: results[p["score_key"]] for p in report["scores"]
               if not selected_keys or p["score_key"] in selected_keys}
    result = summarize_results(ordered, full=full,
                               lifts_disabled=osu_lifts_disabled(root) if full else False)
    result["performance"] = {
        "workers": actual, "replay_cache_enabled": bool(state_path and replay_cache),
        "cache_hits": dict(hits), "cache_misses": dict(misses),
        "pilot_seconds": round(time.perf_counter() - started, 3),
    }
    return result
