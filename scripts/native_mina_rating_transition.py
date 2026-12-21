"""Compare two independently validated live rating captures after new plays."""
import argparse
import json
from pathlib import Path
from tracker.incremental_store import file_hash
from .native_mina_rating_shadow import audit,compare_live
from .native_mina_export import load_manifest,parse_export,write_new,digest
from .native_mina_audit import SKILLS

def read_capture(folder):
    manifest=load_manifest(folder)
    root=Path(manifest["root"]).resolve(strict=True)
    if manifest.get("schema")!="mina527-export-v1" or manifest.get("rating_only") is not True or manifest.get("cases")!=[]:
        raise ValueError("Expected rating-only capture")
    path=(root/manifest["destination"]).resolve(strict=True)
    if not path.is_relative_to((root/"Save").resolve(strict=True)):raise ValueError("Capture outside Save")
    raw=path.read_bytes();meta={}
    if parse_export(raw.decode("utf-8"),manifest["token"],metadata=meta):raise ValueError("Unexpected chart cases")
    if (meta.get("profile_guid")!=manifest.get("expected_profile_guid") or not meta.get("profile_guid")
        or meta.get("score_snapshot",{}).get("status")!="ok" or meta.get("osu_lifts") is not False):
        raise ValueError("Capture profile or inventory unavailable")
    return manifest,meta,path,digest(raw)

def compare_captures(old,new):
    a={s["score_key"]:s for s in old};b={s["score_key"]:s for s in new}
    if len(a)!=len(old) or len(b)!=len(new):raise ValueError("Duplicate ScoreKey")
    added=set(b)-set(a);removed=set(a)-set(b);common=set(a)&set(b)
    cmp=compare_live([a[k] for k in common],[b[k] for k in common])
    return {"new_score_keys":len(added),"removed_score_keys":len(removed),
            "common_score_fields_changed":cmp["changed_score_fields"],
            "common_pb_flags_changed":cmp["pb_identity_differences"],
            "new_eligible_scores":sum(b[k]["valid"] and not b[k]["failed"] and b[k]["no_cc"] and b[k]["calc_version"]==527 for k in added),
            "sample_new_score_keys":sorted(added)[:20]}

def run(db,previous_folder,previous_report,current_folder):
    prior=json.loads(previous_report.read_text(encoding="utf-8"))
    a,old,oldpath,oldhash=read_capture(previous_folder)
    b,new,newpath,newhash=read_capture(current_folder)
    if (a["root"]!=b["root"] or a["expected_profile_guid"]!=b["expected_profile_guid"]
        or a.get("engine_sha256")!=b.get("engine_sha256") or not a.get("engine_sha256")):
        raise ValueError("Captures use different engine, installation or profile")
    if (prior.get("kind")!="native527_rating_shadow_v1" or prior.get("passed") is not True
        or prior.get("live_pb_identity_proven") is not True
        or prior.get("engine_sha256")!=a["engine_sha256"]
        or prior.get("live_comparison",{}).get("export_sha256")!=oldhash
        or prior.get("baseline",{}).get("profile_sha256")!=a.get("profile_sha256")):
        raise ValueError("Previous live capture not bound to successful audit")
    current=audit(db,current_folder)
    if current.get("engine_sha256")!=b["engine_sha256"] or current.get("live_comparison",{}).get("export_sha256")!=newhash:
        raise ValueError("Current live capture not bound to current audit")
    if file_hash(oldpath)!=oldhash or file_hash(newpath)!=newhash:raise ValueError("Capture changed")
    change=compare_captures(old["score_rows"],new["score_rows"])
    changed_profile=prior["baseline"]["profile_sha256"]!=current["baseline"]["profile_sha256"]
    # New evidence is a gate, not a global production admission. Removed
    # keys may be uninstalled maps; report rather than treating as new plays.
    exact=current["passed"] and current["live_pb_identity_proven"] and all(x==0 for x in current["live_comparison"]["live_rating_errors"].values())
    return {"kind":"native527_rating_transition_v1","passed":bool(exact and changed_profile and change["new_eligible_scores"]>0),
            "production_rating_changed":False,"production_admission":False,"new_profile_content":changed_profile,
            "exact_current_live_rating":exact,"changes":change,
            "rating_change":{k:new["live_ratings"][k]-old["live_ratings"][k] for k in SKILLS},"current":current}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("db","previous-folder","previous-report","current-folder","output"):p.add_argument("--"+key,type=Path,required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:report=run(a.db,a.previous_folder,a.previous_report,a.current_folder)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:
        report={"kind":"native527_rating_transition_v1","passed":False,"reason":str(exc),"production_rating_changed":False,"production_admission":False}
    write_new(a.output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps(report,indent=2))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
