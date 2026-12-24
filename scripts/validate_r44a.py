"""Read-only native scope diagnosis, then at most two R44A updates."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from scripts.benchmark_r43 import compare, fingerprint, run_update
from tracker.desktop_runtime import atomic_json, settings
from tracker.desktop_unchanged import native_scope_audit, supported, input_fingerprint, ScopeUnavailable
from tracker.incremental_store import file_hash


def validate(db, output, *, scope_only=False):
    result={"schema":"r44a1-validation-v1","scope_only":scope_only,
            "passed":False,"tests":[]}
    def save():
        atomic_json(output,result)

    def stop(reason):
        result["reason"]=reason;save();return result

    try:
        c=settings(db)
        result["environment"]=fingerprint(db)
        if not supported(c):
            return stop("unsupported_configuration")
        audit=native_scope_audit(c)
        result["scope"]={k:v for k,v in audit.items() if k!="fingerprint"}
        if not audit["complete"]:
            return stop("unsupported_native_scope")
        # Exercise the exact proof (including linked folders, native cache,
        # replay inventory and executable dependencies) before doing work.
        profile_sha=file_hash(Path(c["profile"]))
        input_fingerprint(c,profile_sha)
        result["proof_available"]=True;save()
        if scope_only:
            result["scope_passed"]=True
            return stop("scope_checked_only")

        for ident,name,force in (("T02","Create fresh seal",True),("T03","Reuse unchanged publication",False)):
            print(name,flush=True)
            before,after,metrics=run_update(db,no_unchanged=force)
            comparison=compare(ident,before,after)
            row={"id":ident,**metrics,**comparison}
            result["tests"].append(row);save()
            if (not row["scenario_valid"] or row["regression"] is not False
                    or not row["snapshot_matches_live"]
                    or before[0].get("profile_sha256")!=profile_sha):
                return stop("publication_changed")
            if force and not row["timings"].get("unchanged_seal_written"):
                return stop("seal_not_written")
            if not force and (row["fast_path"]!="unchanged_inputs"
                    or row["timings"].get("scores_to_evaluate")!=0
                    or row["timings"].get("backend_seconds")!=0
                    or row["timings"].get("desktop_seconds")!=0
                    or row["timings"].get("scores_reused")!=row["delta"].get("unchanged")
                    or row["timings"].get("scores_reused")!=result["tests"][0]["delta"].get("unchanged")):
                return stop("unchanged_path_not_used")

        result["passed"]=True
        return stop("verified")
    except ScopeUnavailable as e:
        result["scope"]=e.audit
        return stop("unsupported_native_scope")
    except (OSError,RuntimeError,ValueError,TypeError,KeyError,sqlite3.Error,subprocess.SubprocessError) as e:
        # Error may contain private local paths; console only.
        print("Validation stopped:",e,file=sys.stderr)
        result["error_type"]=type(e).__name__
        return stop("proof_or_update_failed")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--scope-only",action="store_true",help="Diagnose without updating the database")
    a=p.parse_args()
    data=Path(os.environ.get("LOCALAPPDATA") or Path.home()/".local"/"share")/"Etterna-Tracker"
    db=(data/"dev-r40-recovered"/"desktop-ui.db").resolve()
    if not db.is_file() or os.environ.get("ETTERNA_TRACKER_BUNDLE"):
        p.error("Recovered dev database required")
    os.environ["ETTERNA_TRACKER_EXPERIMENTAL"]="1"
    out=db.parent/("r44a1-validation-"+datetime.now().strftime("%Y%m%d-%H%M%S-%f")+".json")
    result=validate(db,out,scope_only=a.scope_only)
    print(json.dumps({k:result.get(k) for k in ("passed","scope","reason")},indent=2))
    print("Report:",out)
    return 0 if result["passed"] or result.get("scope_passed") else 1


if __name__=="__main__":
    raise SystemExit(main())
