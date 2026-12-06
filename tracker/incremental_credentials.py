"""Optional current-profile credential audits, without changing ordinary rating."""
from functools import partial
import time
from types import SimpleNamespace
from .dan import DanStateCache
from .incremental_index import indexed_sources
from .replay_judge import ReplayJudge,CachedReplayJudge
from . import reform_archive,verified_clears

class SharedSources:
    """Reuse a complete scoped source search only within one update.

    Each audit still hashes selected sources before interpreting geometry.
    A different root list or a request outside the already checked hash
    set must perform its own full lookup.
    """
    def __init__(self,provider):
        self.provider=provider
        self.roots=None;self.wanted=set();self.found={};self.audit={}
        self.hits=0;self.seconds=0.

    def __call__(self,roots,wanted):
        scope=tuple(roots);wanted=set(wanted)
        if scope==self.roots and wanted<=self.wanted:
            self.hits+=1
            found={sha:path for sha,path in self.found.items() if sha in wanted}
            return found,{"files_hashed":0,"metadata_hits":0,"errors":[],
                          "matched_source_hashes":len(found),"inventory_scans":[],
                          "shared_source_lookup":True}
        start=time.perf_counter()
        found,audit=self.provider(roots,wanted)
        self.seconds+=time.perf_counter()-start
        self.roots=scope;self.wanted=wanted;self.found=found;self.audit=audit
        return found,audit


def evaluate_credentials(a,report,store,*,timings=None):
    reform=registry=None
    if not (a.reform_catalog or a.verified_references):return reform,registry
    roots=[a.root/"Songs",*a.source_dir]
    quick=bool(getattr(a,"fast_metadata",False) and not getattr(a,"force",False))
    timings={} if timings is None else timings
    provider=partial(indexed_sources,store,workers=a.index_workers,quick=quick)
    shared=SharedSources(provider) if quick and a.reform_catalog and a.verified_references else None
    positive=None
    if quick:
        from .credential_positive import PositiveEvidence
        from .cache_namespace import credential_namespace
        positive=PositiveEvidence(store,report["incremental"]["dependencies"],credential_namespace())
    with DanStateCache(a.state) as state:
        if a.reform_catalog:
            start=time.perf_counter()
            opts=SimpleNamespace(root=a.root,profile=a.profile,cache=a.cache,
                catalog=a.reform_catalog,catalog_sha256=a.reform_sha256,
                source_dir=roots,upstream=a.upstream,audit_only=False,
                inventory_store=store,judge_state=state,index_workers=a.index_workers,
                quick_inventory=quick,cache_negative_matches=quick,source_provider=shared,positive_evidence=positive)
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
                    source_provider=shared if shared is not None else provider,
                    negative_store=store if quick else None,positive_evidence=positive)
            registry.update(reference_catalog=loaded,reference_errors=errors,catalog_complete=False)
            timings["registry_seconds"]=round(time.perf_counter()-start,6)
            timings["registry_no_match_hits"]=registry.get("negative_match_cache",{}).get("hits",0)
    if positive is not None:
        timings["credential_positive_hits"]=positive.hits
        timings["credential_positive_writes"]=positive.writes
    if shared is not None:
        timings["credential_source_seconds"]=round(shared.seconds,6)
        timings["credential_source_reuses"]=shared.hits
    return reform,registry
