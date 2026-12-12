"""Explicit, independent legacy SM candidate admission; never edit main grids."""
from contextlib import closing
from pathlib import Path
from . import native_mina_library as lib
from .native_mina_perf import encode
from .native_mina_export import digest
from tracker.incremental_store import file_hash

EVIDENCE="legacy_sm_metadata_recovery_v1"

def path_namespace(db,root,config,sha):
    ns=digest(encode([lib.namespace(root,sha),EVIDENCE,file_hash(Path(__file__)),
                      file_hash(Path(__file__).with_name("native_mina_legacy_sm.py")),
                      file_hash(Path(__file__).with_name("native_mina_legacy_sm_recovery.py"))]))
    path=lib.db_path(db,root,config).with_name("legacy-sm-"+ns+".sqlite3")
    for p in (path,*[Path(str(path)+s) for s in ("-wal","-shm","-journal")]):
        if p.is_symlink() or (p.exists() and (not p.is_file() or p.stat().st_nlink!=1)):
            raise ValueError("Invalid legacy SM candidate database path")
    return path,ns

def load(db,root,config,sha):
    path,ns=path_namespace(db,root,config,sha)
    if not path.exists():return {}
    with closing(lib.open_db(path)) as conn:
        conn.execute("BEGIN")
        values=lib.load(conn,ns)
    if len(values)>lib.MAX_CHARTS or any(v.get("source_evidence")!=EVIDENCE or
        v.get("engine_sha256")!=sha or v.get("comparison")!="exact_cache_match" or
        v.get("timing")!=lib.TIMING for v in values.values()):
        raise ValueError("Invalid legacy SM candidate record")
    return values

def publish(db,root,config,sha,values):
    path,ns=path_namespace(db,root,config,sha)
    # Transactional replacement of this isolated namespace only. No main DB writes.
    with closing(lib.open_db(path,True)) as conn:
        records=[]
        for cid,v in values.items():
            raw=encode(v)
            if v.get("comparison")!="exact_cache_match" or len(raw)>lib.MAX_RECORD_BYTES:
                raise ValueError("Invalid legacy admission payload")
            records.append((cid,ns,raw,digest(raw)))
        with conn:
            conn.execute("DELETE FROM results")
            conn.executemany("INSERT INTO results VALUES(?,?,?,?)",records)
    return len(records)
