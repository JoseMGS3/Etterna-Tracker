"""Optional current-profile credential audits, without changing ordinary rating."""
from functools import partial
import time
from types import SimpleNamespace
from .dan import DanStateCache
from .incremental_index import indexed_sources
from .replay_judge import ReplayJudge,CachedReplayJudge
from . import reform_archive,verified_clears

def evaluate_credentials(a,report,store,*,timings=None):
    reform=registry=None
    if not (a.reform_catalog or a.verified_references):return reform,registry
    roots=[a.root/"Songs",*a.source_dir]
    quick=bool(getattr(a,"fast_metadata",False) and not getattr(a,"force",False))
    timings={} if timings is None else timings
    with DanStateCache(a.state) as state:
        if a.reform_catalog:
            start=time.perf_counter()
            opts=SimpleNamespace(root=a.root,profile=a.profile,cache=a.cache,
                catalog=a.reform_catalog,catalog_sha256=a.reform_sha256,
                source_dir=roots,upstream=a.upstream,audit_only=False,
                inventory_store=store,judge_state=state,index_workers=a.index_workers,
                quick_inventory=quick,cache_negative_matches=quick)
            reform=reform_archive.evaluate(opts,live_report=report)
            timings["reform_seconds"]=round(time.perf_counter()-start,6)
            timings["reform_no_match_hits"]=reform.get("negative_match_cache",{}).get("hits",0)
        if a.verified_references:
            start=time.perf_counter()
            # No download, registry inference or implicit external access.
            refs,loaded,errors=verified_clears.index_references(a.verified_references,
                download=False,discover_practice=a.verified_practice)
            if not refs:raise ValueError("no trusted local Mania Hub references")
            with ReplayJudge(a.upstream,a.node) as worker:
                judge=CachedReplayJudge(worker,state)
                registry=verified_clears.evaluate(report,a.root,a.profile,roots,refs,judge,
                    source_provider=partial(indexed_sources,store,workers=a.index_workers,quick=quick),
                    negative_store=store if quick else None)
            registry.update(reference_catalog=loaded,reference_errors=errors,catalog_complete=False)
            timings["registry_seconds"]=round(time.perf_counter()-start,6)
            timings["registry_no_match_hits"]=registry.get("negative_match_cache",{}).get("hits",0)
    return reform,registry
