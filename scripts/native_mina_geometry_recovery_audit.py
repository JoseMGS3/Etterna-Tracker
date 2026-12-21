"""Exercise actual stale-binding recovery against an isolated overlay copy.

Only the copied overlay is intentionally invalidated. Source files, engine,
production overlay and profile remain untouched. Real capture revalidation
runs against current installed geometry, not a mocked normalizer.
"""
import argparse
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
from tracker.desktop_runtime import exclusive,update_lock
from tracker.incremental_store import file_hash
from . import native_mina_live_geometry as live
from . import native_mina_geometry_revalidate as recovery
from . import native_mina_library as lib
from .native_mina_export import digest,write_new

def read(path,ns):
    with closing(lib.open_db(path)) as db:
        db.execute("BEGIN");return lib.load(db,ns)

def seed(path,ns,records):
    with closing(lib.open_db(path,True)) as db:
        with db:
            db.execute("DELETE FROM results")
            for cid,v in records.items():
                raw=lib.encode(v);db.execute("INSERT INTO results VALUES(?,?,?,?)",(cid,ns,raw,digest(raw)))

def audit(dbpath,folder):
    tick=perf_counter()
    with exclusive(update_lock(dbpath)):
        config,root,engine,sha=lib.config_root(dbpath)
        path,ns=live.namespace(dbpath,root,config,sha)
        original=read(path,ns);binding=live.timing_binding(root)
        if not original or any(not live.valid_record(v,sha,binding) for v in original.values()):
            raise ValueError("Audit requires an existing current live geometry overlay")
        before=file_hash(dbpath);engine_hash=file_hash(engine);profile=Path(config["profile"]);profile_hash=file_hash(profile)
        overlay_hash=file_hash(path)
    fake=digest(("isolated-stale:"+binding).encode())
    stale={cid:dict(v,timing_binding=fake) for cid,v in original.items()}
    with TemporaryDirectory(prefix="mina527-recovery-audit-") as tmp:
        copy=Path(tmp)/"overlay.sqlite3"
        seed(copy,ns,original)
        def isolated(db,r,c,s):
            if Path(db).resolve()!=Path(dbpath).resolve() or r!=root or s!=sha:raise ValueError("Unexpected isolation target")
            return copy,ns
        with patch.object(live,"namespace",side_effect=isolated):
            current=recovery.audit(dbpath,folder,recover_if_stale=True)
            if current.get("recovery")!="binding_current_no_write" or read(copy,ns)!=original:raise ValueError("Current binding no-write control failed")
            broken={cid:dict(v) for cid,v in stale.items()}
            cid=sorted(broken)[0];broken[cid]["rows_sha256"]=digest(b"intentionally-invalid-isolated-rows")
            seed(copy,ns,broken)
            if live.load(dbpath,root,config,sha):raise ValueError("Stale overlay admitted before recovery")
            failure=None;t=perf_counter()
            try:recovery.audit(dbpath,folder,recover_if_stale=True)
            except ValueError as exc:
                if "Not all previously admitted records revalidated" not in str(exc):raise
                failure=str(exc)
            negative_seconds=perf_counter()-t
            if failure is None or read(copy,ns)!=broken:raise ValueError("Partial replacement was not rejected atomically")
            seed(copy,ns,stale)
            if live.load(dbpath,root,config,sha):raise ValueError("Stale overlay admitted")
            t=perf_counter()
            positive=recovery.audit(dbpath,folder,recover_if_stale=True)
            positive_seconds=perf_counter()-t
            after=read(copy,ns)
            if (positive.get("stale_records")!=len(original) or positive.get("admitted")!=len(original)
                or positive.get("verification_counts",{}).get("rebound_same_rows")!=len(original)
                or set(after)!=set(original) or live.load(dbpath,root,config,sha)!=after):
                raise ValueError("Incomplete stale recovery")
            for cid,v in after.items():
                if v!=dict(original[cid],timing_binding=binding,stat_digest=v["stat_digest"]):
                    raise ValueError("Recovered evidence differs beyond permitted binding/stat fields")
    with exclusive(update_lock(dbpath)):
        if (live.namespace(dbpath,root,config,sha)!=(path,ns) or read(path,ns)!=original or live.timing_binding(root)!=binding
            or file_hash(dbpath)!=before or file_hash(engine)!=engine_hash or file_hash(profile)!=profile_hash or file_hash(path)!=overlay_hash):
            raise ValueError("Original evidence changed during isolated audit")
    return {"kind":"native527_isolated_geometry_recovery_v1","passed":True,"original_records":len(original),
            "current_no_write":True,"stale_records_excluded":len(original),"partial_recovery_rejected":True,
            "negative_reason":failure,"negative_seconds":negative_seconds,"positive_seconds":positive_seconds,
            "rebound_same_rows":len(after),"original_overlay_unchanged":True,"profile_sha256":profile_hash,
            "engine_sha256":sha,"namespace":ns,"elapsed_seconds":perf_counter()-tick,
            "recovery":{k:v for k,v in positive.items() if k!="rows"},
            "notes":"Intentional stale binding and one corrupt rows identity in temporary overlay only. Real captured geometry re-normalized against current installed source. Not proof for arbitrary timing changes or engine/namespace migration."}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","folder","output"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a.db,a.folder)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:r={"kind":"native527_isolated_geometry_recovery_v1","passed":False,"reason":str(exc)}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print(json.dumps(r,indent=2))
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
