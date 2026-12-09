"""Revalidate an existing live geometry overlay without changing its namespace.

An unchanged engine and serialized geometry preserve the prior SSR evidence.
Changed bindings require independently reproducing the captured absolute
geometry; changed bytes or identity are blocked, not silently migrated.
"""
import argparse
from collections import Counter,defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tracker.desktop_charts import LibraryResolver,local_simfile
from tracker.desktop_runtime import exclusive,update_lock
from tracker.incremental_store import file_hash
from . import native_mina_live_geometry as live
from .native_mina_live_geometry import (lib,EVIDENCE,SCENARIOS,timing_binding,
    verify_live_group,publish,reference_grid)
from .native_mina_export import load_manifest,parse_export,digest,write_new
from .native_mina_normalizer_audit import verify_reference_identity
from .native_mina_timing_provider import prepare as native_prepare
from .native_mina_service import NativeMinaService

def reuse_or_rebind(root,item,cases,exported,resolver,sha,binding,prior):
    if not live.valid_record(prior,sha,prior.get("timing_binding")) or not prior.get("timing_binding"):
        raise ValueError("Invalid prior evidence")
    if [(c["rate"],c["goal"]) for c in cases]!=list(SCENARIOS):raise ValueError("Unexpected live scenario set")
    c=cases[0];source=local_simfile(root,item[0])
    if source is None or c["inventory_identity"]!=lib.identity(item) or prior["inventory_identity"]!=lib.identity(item):
        raise ValueError("Current inventory differs")
    tokens,proof,hashes=lib.source_snapshot(root,source,strict=True)
    if (proof!=c["source_digest"] or proof!=prior["source_digest"] or hashes[str(source)]!=c["source_sha256"]
        or prior["source_sha256"]!=c["source_sha256"] or prior["variant_key"]!=c["variant_key"]
        or prior["rows_sha256"]!=c["probe_rows_sha256"] or prior["reference_grid"]!=reference_grid(item)):
        raise ValueError("Prior geometry identity or source differs")
    entries=[]
    for case in cases:
        if any(case[k]!=c[k] for k in ("chart_id","chart_key","source","source_sha256","source_digest","variant_key","inventory_identity","probe_rows_sha256")):
            raise ValueError("Mixed capture identity")
        e=exported[case["id"]]
        if "error" in e or verify_reference_identity(case,e,resolver)!=source:raise ValueError("Capture source differs")
        entries.append(e)
    if entries[0]["raw"]!=entries[1]["raw"]:raise ValueError("Capture geometry differs between scenarios")
    if live.timing_binding(root)!=binding:raise ValueError("Timing binding changed")
    if prior["timing_binding"]==binding and prior["stat_digest"]==tokens:
        return prior,"unchanged"
    _,evidence,verify=native_prepare(root,item[0],item[2],c["variant_key"],native_raw=entries[0]["raw"])
    if evidence["rows_sha256"]!=prior["rows_sha256"] or evidence["row_count"]!=prior["row_count"] or evidence["source_digest"]!=proof:
        raise ValueError("Rebound geometry differs from prior SSR evidence")
    verify()
    if live.timing_binding(root)!=binding:raise ValueError("Timing binding changed")
    return dict(prior,timing_binding=binding,stat_digest=tokens),"rebound_same_rows"

def audit(db,folder,*,admit=False,recover_if_stale=False):
    with exclusive(update_lock(db)):
        config,root,engine,sha=lib.config_root(db)
        binding=timing_binding(root);rows=lib.legacy.inventory(root);keys=Counter(i[2] for i in rows.values())
        manifest=load_manifest(folder)
        if (manifest.get("schema")!="mina527-export-v1" or manifest.get("geometry_policy")!=EVIDENCE
            or Path(manifest["root"]).resolve(strict=True)!=root or manifest["engine_sha256"]!=sha
            or manifest["namespace"]!=lib.namespace(root,sha)):raise ValueError("Live capture not bound to current engine/library")
        destination=(root/manifest["destination"]).resolve(strict=True)
        if not destination.is_relative_to((root/"Save").resolve(strict=True)):raise ValueError("Capture outside Save")
        raw=destination.read_bytes();meta={}
        exported=parse_export(raw.decode("utf-8"),manifest["token"],metadata=meta)
        if meta.get("osu_lifts") is not False or set(exported)!={c["id"] for c in manifest["cases"]}:
            raise ValueError("Live capture inventory or lifts preference differs")
        groups=defaultdict(list)
        for c in manifest["cases"]:groups[c["chart_id"]].append(c)
        if not groups or len(groups)>lib.MAX_CHARTS:raise ValueError("Invalid live geometry group count")
        overlay_path,ns=live.namespace(db,root,config,sha)
        old={}
        if overlay_path.exists():
            with closing(lib.open_db(overlay_path)) as conn:
                conn.execute("BEGIN");old=lib.load(conn,ns)
        if len(old)>lib.MAX_CHARTS:raise ValueError("Existing overlay exceeds bound")
        stale=sum(not live.valid_record(v,sha,binding) for v in old.values())
        prior_bindings=sorted({v.get("timing_binding") or "" for v in old.values()})
        if recover_if_stale:
            if not old:raise ValueError("Automatic recovery requires previously admitted records")
            if not stale:
                return {"kind":"native527_live_geometry_revalidation_v1","passed":True,"recovery":"binding_current_no_write",
                        "prior_records":len(old),"stale_records":0,"admitted":0,"production_rating_changed":False,
                        "notes":"Binding check only; normal gain source validation still required."}
            admit=True
        accepted={};out=[];resolver=LibraryResolver(root)
        with NativeMinaService(db,dict(config,mina527_cache=False),engine=engine,timeout=30) as service:
            for cid,cases in groups.items():
                entry={"chart_id":cid,"chart_key":cases[0]["chart_key"]}
                try:
                    item=rows[cid]
                    if item[2]!=entry["chart_key"] or keys[item[2]]!=1:raise ValueError("Unique current ChartKey required")
                    prior=old.get(cid)
                    if prior is not None:
                        v,method=reuse_or_rebind(root,item,cases,exported,resolver,sha,binding,prior)
                    else:
                        v=verify_live_group(service,root,item,cases,exported,resolver,sha,binding)
                        method="fresh_ssr"
                    entry["verification"]=method
                    accepted[cid]=v
                    entry.update(status="verified",comparison=v["comparison"],max_abs_error=v["max_abs_error"],rows_sha256=v["rows_sha256"])
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,NotImplementedError,sqlite3.Error) as exc:
                    entry.update(status="blocked",reason=str(exc)[:300])
                out.append(entry)
        if timing_binding(root)!=binding or file_hash(destination)!=digest(raw):raise ValueError("Native timing or capture changed during audit")
        for cid,v in accepted.items():
            item=rows[cid];source=local_simfile(root,item[0])
            if source is None or not lib.valid_result(root,source,item,v,strict=True):raise ValueError("Accepted source changed")
        if admit and set(old)-set(accepted):raise ValueError("Not all previously admitted records revalidated; refusing partial replacement")
        count=publish(db,root,config,sha,accepted) if admit and accepted else 0
    return {"kind":"native527_live_geometry_revalidation_v1","verification_counts":dict(Counter(r.get("verification","blocked") for r in out)),"passed":bool(accepted),"production_rating_changed":False,
            "prior_records":len(old),"stale_records":stale,"prior_bindings":prior_bindings,"current_binding":binding,
            "selected":len(groups),"verified":len(accepted),"blocked":len(groups)-len(accepted),
            "admitted":count,"prior_or_fresh_exact_scenarios_per_verified_chart":len(SCENARIOS),
            "verified_msd_comparisons":dict(Counter(v["comparison"] for v in accepted.values())),"rows":out}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","folder","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--admit",action="store_true")
    p.add_argument("--recover-if-stale",action="store_true",help="Opt-in preflight: rebind and publish only if all prior records survive")
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:report=audit(a.db,a.folder,admit=a.admit,recover_if_stale=a.recover_if_stale)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError,sqlite3.Error) as exc:
        report={"kind":"native527_live_geometry_revalidation_v1","passed":False,"reason":str(exc),"production_rating_changed":False}
    write_new(a.output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in report.items() if k!="rows"},indent=2))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
