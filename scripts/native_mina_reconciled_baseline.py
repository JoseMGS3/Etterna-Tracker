"""Explicit research baseline from an unchanged, fully matching live capture.
No saved-profile edits, default activation or tolerance changes.
"""
import json
from pathlib import Path
from tracker.desktop_api import cache_metadata,native_summary
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from .native_mina_desktop_gain import metadata,read_baseline_scores,reconstruct,validate_published_inventory,installed_token,BASELINE_TOLERANCE
from .native_mina_export import load_manifest,parse_export,digest,SKILLS
from .native_mina_rating import selection_variants
from .native_mina_prepared_rating import PreparedGain

FIELDS=("chart_key","rate","goal","calc_version","valid","no_cc","failed","pb","values")

def compare_inventory(saved,live):
    a={r["score_key"]:r for r in saved};b={r["score_key"]:r for r in live}
    if len(a)!=len(saved) or len(b)!=len(live) or a.keys()!=b.keys():
        raise ValueError("Live and saved score inventories differ")
    if any(any(a[k][f]!=b[k][f] for f in FIELDS) for k in a):
        raise ValueError("Live and saved score fields differ")

def reconcile(db,root,config,sha,folder,*,native=None,inventory_token=None):
    folder=Path(folder).resolve(strict=True);m=load_manifest(folder)
    if (m.get("kind")!="native527_live_rating_probe_v1" or m.get("schema")!="mina527-export-v1"
        or m.get("rating_only") is not True or m.get("cases")!=[] or Path(m["root"]).resolve()!=root or m["engine_sha256"]!=sha):
        raise ValueError("Wrong live rating capture")
    p=metadata(db,"profile");path=Path(p["native_profile"]).resolve(strict=True);h=file_hash(path)
    if (path!=Path(config["profile"]).resolve(strict=True) or path!=Path(m["profile_path"]).resolve(strict=True)
        or not path.is_relative_to((root/"Save/LocalProfiles").resolve()) or h!=p["profile_sha256"]
        or h!=m["profile_sha256"] or p["avatar_guid"]!=m["expected_profile_guid"]):
        raise ValueError("Live capture no longer binds to current published profile")
    token=installed_token(root) if inventory_token is None else inventory_token
    if installed_token(root)!=token:raise ValueError("Native inventory changed")
    data=(folder/"saved_rows.json").read_bytes()
    if digest(data)!=m["saved_inventory_sha256"]:raise ValueError("Capture inventory changed")
    xml,recovery=read_baseline_scores(path);installed=set(cache_metadata(root) if native is None else native)
    excluded=validate_published_inventory(db,xml,installed,p,config)
    rows,ties=reconstruct(xml,installed)
    if rows!=json.loads(data):raise ValueError("Current reconstruction differs from frozen capture inventory")
    rawpath=(root/m["destination"]).resolve(strict=True)
    if not rawpath.is_relative_to((root/"Save").resolve()) or rawpath.name!="native-mina-"+m["token"]+".tsv":
        raise ValueError("Unexpected capture destination")
    raw=rawpath.read_bytes();meta={}
    if parse_export(raw.decode("utf-8"),m["token"],metadata=meta):raise ValueError("Unexpected chart cases")
    if (meta.get("score_snapshot",{}).get("status")!="ok" or meta.get("profile_guid")!=p["avatar_guid"]
        or meta.get("osu_lifts") is not False):raise ValueError("Invalid live score evidence")
    live=meta["score_rows"];compare_inventory(rows,live)
    variants=selection_variants(rows);lv=selection_variants(live)
    prepared=PreparedGain(rows,variants);lp=PreparedGain(live,lv)
    expected=meta["live_ratings"];saved=native_summary(path)["ratings"]
    if saved!=p["ratings"] or saved!=m["saved_ratings"]:raise ValueError("Saved rating changed")
    if set(expected)!=set(SKILLS) or prepared.before!=expected or lp.before!=expected:
        raise ValueError("Exact live rating parity required")
    proof={"source":"explicit_live_capture_exact_inventory","profile_sha256":h,"saved":saved,
           "reconstructed":prepared.before,"live":expected,"errors":{k:prepared.before[k]-saved[k] for k in SKILLS},
           "live_errors":{k:prepared.before[k]-expected[k] for k in SKILLS},
           "max_abs_error":max(abs(prepared.before[k]-saved[k]) for k in SKILLS),
           "tolerance":BASELINE_TOLERANCE,"live_pb_identity_proven":True,
           "scores":len(rows),"saved_scores":len(xml),"excluded_not_installed":len(xml)-len(rows),
           "published_non4k_exclusions":excluded,"selection_variants":len(variants),"equivalent_pb_ties":ties,
           "profile_recovery_warnings":recovery,"capture_sha256":digest(raw),"capture_inventory_sha256":digest(data),
           "capture_manifest_sha256":file_hash(folder/"manifest.json"),"rating_default_changed":False}
    def verify():
        if (file_hash(path)!=h or installed_token(root)!=token or file_hash(rawpath)!=proof["capture_sha256"]
            or file_hash(folder/"saved_rows.json")!=proof["capture_inventory_sha256"]
            or file_hash(folder/"manifest.json")!=proof["capture_manifest_sha256"]):
            raise ValueError("Live baseline evidence changed")
    verify()
    return rows,prepared,proof,path,token,verify
