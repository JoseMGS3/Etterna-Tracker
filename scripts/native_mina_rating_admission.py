"""Explicit per-publication rating display admission, never a score write.

The live capture is re-audited when selected; a stale, missing or failed
admission falls back to saved Etterna rating. No global runtime enablement.
"""
import argparse
import json
import re
from pathlib import Path
from tracker.desktop_api import readonly
from tracker.desktop_runtime import exclusive,update_lock,atomic_json
from tracker.incremental_store import file_hash
from .native_mina_desktop_gain import metadata
from .native_mina_rating_shadow import audit_locked
from .native_mina_export import load_manifest
from .native_mina_audit import SKILLS

def exact_live(report):
    cmp=report.get("live_comparison") or {}
    errors=cmp.get("live_rating_errors") or {};baseline=cmp.get("saved_vs_live_reconstruction_errors") or {}
    return (report.get("passed") is True and report.get("live_pb_identity_proven") is True
        and cmp.get("exact_inventory_and_pb") is True and set(errors)==set(SKILLS)
        and set(baseline)==set(SKILLS) and all(x==0 for x in (*errors.values(),*baseline.values())))

def admission_path(db,profile_sha):
    if not isinstance(profile_sha,str) or not re.fullmatch("[0-9a-f]{64}",profile_sha):raise ValueError("Invalid publication identity")
    p=Path(db).resolve().parent/("native527-rating-admission-"+profile_sha+".json")
    if p.is_symlink() or (p.exists() and (not p.is_file() or p.stat().st_nlink!=1)):
        raise ValueError("Invalid admission path")
    return p

def capture_identity(folder):
    folder=Path(folder).resolve(strict=True)
    p=folder/"manifest.json"
    before=file_hash(p);m=load_manifest(folder)
    if file_hash(p)!=before or not m.get("profile_sha256") or not m.get("engine_sha256"):raise ValueError("Capture not bound to profile and engine")
    return folder,m,before

def admit_locked(db,folder,*,publish=False):
    folder,m,before=capture_identity(folder)
    report=audit_locked(db,folder)
    if (not exact_live(report) or report["baseline"]["profile_sha256"]!=m["profile_sha256"]
        or report["engine_sha256"]!=m["engine_sha256"] or file_hash(folder/"manifest.json")!=before):
        raise ValueError("Exact live rating and PB identity required")
    record={"kind":"native527_rating_display_admission_v1","profile_sha256":m["profile_sha256"],
            "engine_sha256":m["engine_sha256"],"capture_folder":str(folder),"capture_manifest_sha256":before,
            "export_sha256":report["live_comparison"]["export_sha256"],
            "ratings":report["baseline"]["reconstructed"],"production_rating_changed":False}
    p=admission_path(db,m["profile_sha256"])
    if publish:atomic_json(p,record)
    return dict(report,display_admission=publish,admission_path=str(p),admission=record)

def verified_locked(db):
    with readonly(db,check=True) as con:
        profile=metadata(con,"profile")
    p=admission_path(db,profile["profile_sha256"])
    before=file_hash(p);record=json.loads(p.read_text(encoding="utf-8"))
    if record.get("kind")!="native527_rating_display_admission_v1" or record.get("profile_sha256")!=profile["profile_sha256"]:
        raise ValueError("No matching rating display admission")
    report=admit_locked(db,Path(record["capture_folder"]))
    if report["admission"]!=record or file_hash(p)!=before:raise ValueError("Rating admission or live evidence changed")
    return dict(report,display_admission=True,verified_display=True)

def safe_verified_locked(db):
    try:return verified_locked(db)
    except Exception as exc:
        return {"passed":False,"display_admission":False,"verified_display":False,
                "production_rating_changed":False,"production_admission":False,
                "live_pb_identity_proven":False,"reason":str(exc)[:500]}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--db",type=Path,required=True)
    p.add_argument("--live-folder",type=Path,required=True);p.add_argument("--admit",action="store_true")
    a=p.parse_args()
    try:
        with exclusive(update_lock(a.db)):report=admit_locked(a.db,a.live_folder,publish=a.admit)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:
        report={"passed":False,"reason":str(exc),"production_rating_changed":False,"display_admission":False}
    print(json.dumps(report,indent=2,allow_nan=False))
    return 0 if report["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
