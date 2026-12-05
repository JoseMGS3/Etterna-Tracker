"""Optional current-profile credential audits, without changing ordinary rating."""
from functools import partial
from types import SimpleNamespace
from .dan import DanStateCache
from .incremental_index import indexed_sources
from .replay_judge import ReplayJudge,CachedReplayJudge
from . import reform_archive,verified_clears

def evaluate_credentials(a,report,store):
    reform=registry=None
    if not (a.reform_catalog or a.verified_references):return reform,registry
    roots=[a.root/"Songs",*a.source_dir]
    with DanStateCache(a.state) as state:
        if a.reform_catalog:
            opts=SimpleNamespace(root=a.root,profile=a.profile,cache=a.cache,
                catalog=a.reform_catalog,catalog_sha256=a.reform_sha256,
                source_dir=roots,upstream=a.upstream,audit_only=False,
                inventory_store=store,judge_state=state)
            reform=reform_archive.evaluate(opts,live_report=report)
        if a.verified_references:
            # No download, registry inference or implicit external access.
            refs,loaded,errors=verified_clears.index_references(a.verified_references,
                download=False,discover_practice=a.verified_practice)
            if not refs:raise ValueError("no trusted local Mania Hub references")
            with ReplayJudge(a.upstream,a.node) as worker:
                judge=CachedReplayJudge(worker,state)
                registry=verified_clears.evaluate(report,a.root,a.profile,roots,refs,judge,
                    source_provider=partial(indexed_sources,store,workers=a.index_workers))
            registry.update(reference_catalog=loaded,reference_errors=errors,catalog_complete=False)
    return reform,registry
