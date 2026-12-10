"""R24-A: isolated rating-only capture, independent of a passing saved baseline.

Capture existing saved inventory BEFORE restarting Etterna. Compare live PB
identities, eligibility, SSR vectors and reconstructed rating after load.
Never use a matching subset or a changed saved rating to authorize gain.
"""
import argparse
import json
from pathlib import Path
import uuid
from tracker.desktop_api import readonly,cache_metadata,native_summary
from tracker.desktop_runtime import exclusive,update_lock
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from .native_mina_desktop_gain import metadata,read_baseline_scores,reconstruct,validate_published_inventory,installed_token
from .native_mina_export import ROOT,SKILLS,digest,write_new,lua_string,load_manifest,parse_export,install,restore
from .native_mina_rating import selection_variants
from .native_mina_prepared_rating import PreparedGain

def dump(path,obj):
    write_new(path,json.dumps(obj,indent=2,allow_nan=False).encode())

def prepare(dbpath,folder):
    before=file_hash(dbpath)
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=lib.config_root(dbpath);inv=installed_token(root)
        p=metadata(db,"profile");path=Path(p["native_profile"]).resolve(strict=True)
        if path!=Path(config["profile"]).resolve(strict=True) or not path.is_relative_to((root/"Save/LocalProfiles").resolve()):
            raise ValueError("Profile identity differs")
        h=file_hash(path)
        if h!=p["profile_sha256"]:raise ValueError("Reload first")
        xml,_=read_baseline_scores(path);native=set(cache_metadata(root))
        validate_published_inventory(db,xml,native,p,config)
        rows,_=reconstruct(xml,native);saved=native_summary(path)["ratings"]
        if saved!=p["ratings"]:raise ValueError("Published rating differs")
        if file_hash(path)!=h or installed_token(root)!=inv or file_hash(dbpath)!=before:raise ValueError("Evidence changed")
    token=uuid.uuid4().hex;destination="Save/native-mina-"+token+".tsv"
    data=json.dumps(rows,allow_nan=False,separators=(",",":")).encode()
    m={"schema":"mina527-export-v1","rating_only":True,"token":token,"root":str(root),
       "destination":destination,"cases":[],"profile_path":str(path),"profile_sha256":h,
       "expected_profile_guid":p["avatar_guid"],"saved_ratings":saved,"engine_sha256":sha,
       "saved_inventory_sha256":digest(data),"kind":"native527_live_rating_probe_v1"}
    actor=(ROOT/"scripts/native_mina_export.lua").read_text(encoding="utf-8").replace("__CASES__","{}").replace("__DESTINATION__",lua_string(destination)).replace("__TOKEN__",lua_string(token))
    folder.mkdir(parents=True,exist_ok=False)
    write_new(folder/"saved_rows.json",data);dump(folder/"manifest.json",m);write_new(folder/"actor.lua",actor.encode())
    print("Prepared read-only rating capture:",root)
    prefs=(root/"Save/Preferences.ini").read_text(encoding="utf-8-sig",errors="replace")
    print("Theme preference:",[l.strip() for l in prefs.splitlines() if l.strip().startswith("Theme=")])
    print("Install with native_mina_export install --folder ... --theme <exact theme folder>")

def rating(rows):
    diag=[]
    try:
        variants=selection_variants(rows,diagnostics=diag)
        p=PreparedGain(rows,variants)
        return {"rating":p.before,"variants":len(variants),"selected_union":sorted({s["score_key"] for v in variants for g in v.values() for s in g}),"selection_diagnostics":diag}
    except (ValueError,NotImplementedError,KeyError,ArithmeticError) as e:return {"error":str(e),"selection_diagnostics":diag}

def audit(folder):
    m=load_manifest(folder)
    if m.get("kind")!="native527_live_rating_probe_v1":raise ValueError("Wrong capture manifest")
    data=(folder/"saved_rows.json").read_bytes()
    if digest(data)!=m["saved_inventory_sha256"]:raise ValueError("Saved inventory changed")
    old=json.loads(data);path=Path(m["profile_path"])
    export=Path(m["root"])/m["destination"];raw=export.read_bytes();meta={}
    if parse_export(raw.decode("utf-8"),m["token"],metadata=meta):raise ValueError("Unexpected chart cases")
    if meta.get("score_snapshot",{}).get("status")!="ok":raise ValueError(str(meta.get("score_snapshot")))
    if meta.get("profile_guid")!=m["expected_profile_guid"] or meta.get("osu_lifts") is not False:raise ValueError("Live profile or lift setting differs")
    live=meta["score_rows"];a={s["score_key"]:s for s in old};b={s["score_key"]:s for s in live}
    shared=a.keys()&b.keys();fields=("chart_key","rate","goal","calc_version","valid","no_cc","failed","pb","values")
    changed=[{"score_key":k,"fields":[f for f in fields if a[k][f]!=b[k][f]],"saved":a[k],"live":b[k]} for k in sorted(shared) if any(a[k][f]!=b[k][f] for f in fields)]
    saved_result=rating(old);live_result=rating(live);after_hash=file_hash(path);after_saved=native_summary(path)["ratings"]
    if file_hash(path)!=after_hash or file_hash(export)!=digest(raw):raise ValueError("Capture changed during audit")
    def delta(result,expected):
        return {k:result["rating"][k]-expected[k] for k in SKILLS} if "rating" in result else None
    return {"kind":m["kind"],"passed":True,"production_rating_changed":False,
        "saved_profile_sha256_before":m["profile_sha256"],"saved_profile_sha256_after":after_hash,
        "export_sha256":digest(raw),"saved_before":m["saved_ratings"],"saved_after":after_saved,"live_rating":meta["live_ratings"],
        "saved_reconstruction":saved_result,"live_reconstruction":live_result,
        "saved_reconstruction_error":delta(saved_result,m["saved_ratings"]),
        "live_reconstruction_error":delta(live_result,meta["live_ratings"]),
        "live_minus_saved_before":{k:meta["live_ratings"][k]-m["saved_ratings"][k] for k in SKILLS},
        "common_scores":len(shared),"saved_only":sorted(a.keys()-b.keys()),"live_only":sorted(b.keys()-a.keys()),
        "changed_common":changed,"notes":"Captured after restarting Etterna; not evidence of the original in-memory state before restart. Existing exporter covers charts reached through loaded overall PBs. A passing capture is diagnostic only, not a gain authorization."}

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="cmd",required=True)
    a=sub.add_parser("prepare");a.add_argument("--db",type=Path,required=True);a.add_argument("--folder",type=Path,required=True)
    a=sub.add_parser("audit");a.add_argument("--folder",type=Path,required=True);a.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.cmd=="prepare":prepare(a.db,a.folder);return 0
    try:r=audit(a.folder)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as e:r={"kind":"native527_live_rating_probe_v1","passed":False,"reason":str(e)}
    dump(a.output,r);print("Live rating probe:",r["passed"]);return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
