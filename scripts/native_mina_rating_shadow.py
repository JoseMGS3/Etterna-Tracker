"""6O.8.5 read-only shadow rating: compare saved reconstruction and optional live PB capture."""
import argparse
import json
from pathlib import Path
import sqlite3
import uuid
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from .native_mina_desktop_gain import prepare_baseline,installed_token,metadata
from .native_mina_export import ROOT,load_manifest,parse_export,write_new,digest,f32,lua_string
from .native_mina_rating import SKILLS,TOLERANCE,selection_variants,invariant_ratings

def compare_live(saved,live):
    def canonical(r):
        return (r["chart_key"],f32(r["rate"]),f32(r["goal"]),r["calc_version"],
                r["valid"],r["no_cc"],r["failed"],tuple(f32(r["values"][k]) for k in SKILLS))
    a={r["score_key"]:r for r in saved};b={r["score_key"]:r for r in live}
    if len(a)!=len(saved) or len(b)!=len(live):raise ValueError("Duplicate score identity")
    common=set(a)&set(b)
    changed=sorted(k for k in common if canonical(a[k])!=canonical(b[k]))
    pb=sorted(k for k in common if a[k]["pb"]!=b[k]["pb"])
    return {"saved_scores":len(a),"live_scores":len(b),"common_scores":len(common),
            "missing_in_live":len(set(a)-set(b)),"extra_in_live":len(set(b)-set(a)),
            "changed_score_fields":len(changed),"pb_identity_differences":len(pb),
            "sample_missing_in_live":sorted(set(a)-set(b))[:20],"sample_extra_in_live":sorted(set(b)-set(a))[:20],
            "sample_changed":changed[:20],"sample_pb_differences":pb[:20],
            "exact_inventory_and_pb":set(a)==set(b) and not changed and not pb}

def load_live(folder,root,profile):
    m=load_manifest(folder)
    guid=profile.get("avatar_guid")
    if not guid or m.get("schema")!="mina527-export-v1" or m.get("rating_only") is not True or m.get("cases")!=[] or m.get("expected_profile_guid")!=guid or Path(m["root"]).resolve(strict=True)!=root:
        raise ValueError("Rating-only export not bound to selected profile and installation")
    if m.get("profile_sha256") is not None and m["profile_sha256"]!=profile.get("profile_sha256"):
        raise ValueError("Published profile differs from live capture preparation")
    path=(root/m["destination"]).resolve(strict=True)
    if not path.is_relative_to((root/"Save").resolve(strict=True)):raise ValueError("Rating export outside Save")
    data=path.read_bytes();meta={}
    if parse_export(data.decode("utf-8"),m["token"],metadata=meta):raise ValueError("Unexpected chart cases")
    if meta.get("profile_guid")!=guid or meta.get("score_snapshot",{}).get("status")!="ok" or meta.get("osu_lifts") is not False or not meta.get("live_ratings"):
        raise ValueError("Live score inventory unavailable or profile mismatch")
    return meta,digest(data),path

def audit(dbpath,live_folder=None):
    with exclusive(update_lock(dbpath)):
        return audit_locked(dbpath,live_folder)


def audit_locked(dbpath,live_folder=None):
    """Caller must own the update lock; never modifies published scores."""
    with readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=lib.config_root(dbpath)
        token=installed_token(root);native=cache_metadata(root)
        scores,prepared,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token)
        result={"kind":"native527_rating_shadow_v1","passed":True,"production_rating_changed":False,
                "engine_sha256":sha,"baseline":proof,"selected_score_counts":[sum(map(len,v.values())) for v in prepared.variants],
                "live_comparison":None,"live_pb_identity_proven":False,"production_admission":False}
        if live_folder is not None:
            live,export_sha,export_path=load_live(live_folder,root,metadata(db,"profile"))
            live_rows=live["score_rows"]
            comparison=compare_live(scores,live_rows)
            variants=selection_variants(live_rows)
            reconstructed=invariant_ratings(variants)
            errors={k:reconstructed[k]-live["live_ratings"][k] for k in SKILLS}
            baseline_errors={k:prepared.before[k]-reconstructed[k] for k in SKILLS}
            exact=comparison["exact_inventory_and_pb"] and max(map(abs,errors.values()))<=TOLERANCE and all(x==0 for x in baseline_errors.values())
            result.update(live_comparison=dict(comparison,export_sha256=export_sha,live_ratings=live["live_ratings"],
                live_reconstructed=reconstructed,live_rating_errors=errors,saved_vs_live_reconstruction_errors=baseline_errors,
                tolerance=TOLERANCE,selection_variants=len(variants)),passed=exact,live_pb_identity_proven=exact)
            if file_hash(export_path)!=export_sha:raise ValueError("Live capture changed during audit")
        if installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"]:raise ValueError("Profile or inventory changed")
    return result

def prepare_live(dbpath,folder):
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=lib.config_root(dbpath)
        profile=metadata(db,"profile")
        guid=profile.get("avatar_guid")
        path=Path(profile.get("native_profile") or "").resolve(strict=True)
        if (not guid or path!=Path(config["profile"]).resolve(strict=True)
            or Path(profile["native_root"]).resolve(strict=True)!=root
            or file_hash(path)!=profile.get("profile_sha256")):
            raise ValueError("Reload the selected profile before preparing the live rating capture")
        token=uuid.uuid4().hex;destination="Save/native-mina-"+token+".tsv"
        m={"schema":"mina527-export-v1","rating_only":True,"token":token,"root":str(root),
           "destination":destination,"cases":[],"expected_profile_guid":guid,
           "profile_sha256":profile["profile_sha256"],"engine_sha256":sha}
        actor=(ROOT/"scripts/native_mina_export.lua").read_text(encoding="utf-8").replace("__CASES__","{}").replace("__DESTINATION__",lua_string(destination)).replace("__TOKEN__",lua_string(token))
        folder.mkdir(parents=True,exist_ok=False)
        write_new(folder/"manifest.json",json.dumps(m,indent=2,allow_nan=False).encode())
        write_new(folder/"actor.lua",actor.encode())
        return {"prepared":True,"folder":str(folder),"destination":destination,"profile_sha256":profile["profile_sha256"]}


def safe_audit_locked(dbpath):
    try:return audit_locked(dbpath)
    except Exception as exc:
        # Shadow diagnostics must never roll back or mislabel production
        # publication. Report the failure separately, with no fallback claim.
        return {"kind":"native527_rating_shadow_v1","passed":False,"reason":str(exc)[:1000],
                "production_rating_changed":False,"production_admission":False,"live_pb_identity_proven":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True);p.add_argument("--output",type=Path)
    p.add_argument("--prepare-live",type=Path,help="Create standalone rating-only capture folder")
    p.add_argument("--live-folder",type=Path,help="Optional existing rating-only export for exact identity comparison")
    a=p.parse_args()
    if a.prepare_live:
        if a.output or a.live_folder:p.error("--prepare-live is exclusive")
        print(json.dumps(prepare_live(a.db,a.prepare_live),indent=2));return 0
    if a.output is None:p.error("--output required")
    try:report=audit(a.db,a.live_folder)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError,sqlite3.Error) as exc:
        report={"kind":"native527_rating_shadow_v1","passed":False,"reason":str(exc),"production_rating_changed":False}
    write_new(a.output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps(report,indent=2))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
