"""Explicit native-cache timing provider for experimental geometry audits."""
from pathlib import Path
from . import native_mina_library as lib
from .native_mina_cache_timing import cache_timing
from .native_mina_normalizer_audit import ordinal,geometry
from .native_mina_export import serialize_native,digest
from .native_mina_perf import encode
from tracker.desktop_charts import LibraryResolver,local_simfile
from tracker.incremental_store import stat_token

POLICY="native_cache_timing_candidate_v1"

def cache_token(root):
    paths=[Path(root)/p for p in ("Cache/cache.db","Cache/cache.db-wal","Cache/cache.db-journal","Save/Preferences.ini")]
    return tuple(stat_token(p) if p.exists() else None for p in paths)

def prepare(root,source,key,variant_key,*,native_raw=None):
    root=Path(root).resolve(strict=True)
    source=local_simfile(root,source)
    if source is None:raise ValueError("Native timing source unavailable")
    token=cache_token(root)
    tokens,proof,hashes=lib.source_snapshot(root,source,strict=True)
    sha=hashes[str(source)]
    index=ordinal({"variant_key":variant_key,"source_sha256":sha})
    timing=cache_timing(root,source,key,LibraryResolver(root))
    n=lib.normalize(source,index,timing_override=timing,use_lifts=False)
    def verify():
        if cache_token(root)!=token or lib.source_snapshot(root,source,strict=True)[:2]!=(tokens,proof):
            raise ValueError("Native timing or source dependencies changed")
    verify()
    exact=False
    if native_raw is not None:
        exact=geometry(native_raw,n["raw_rows"])["absolute_times_exact"] and serialize_native(native_raw)==n["rows"]
        if not exact:raise ValueError("Supplied native geometry differs")
    evidence={"policy":POLICY,"timing_source":"native_cache","source_digest":proof,
              "source_sha256":sha,"variant_key":variant_key,"rows_sha256":digest(encode(n["rows"])),
              "row_count":len(n["rows"]),"reference_geometry_exact":exact,"cache_origin_proven":False}
    return n,evidence,verify
