"""Independent live-verified native geometry overlay. Explicit opt-in only."""
import argparse
from collections import Counter,defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import uuid
from tracker.desktop_charts import LibraryResolver,local_simfile
from tracker.desktop_runtime import exclusive,update_lock
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from .native_mina_audit import ROOT,SKILLS,numbers
from .native_mina_export import digest, f32, load_manifest, lua_string, parse_export, write_new
from .native_mina_normalizer_audit import verify_reference_identity
from .native_mina_timing_provider import prepare as native_prepare,cache_token
from .native_mina_service import NativeMinaService
from .native_mina_perf import encode

EVIDENCE="live_verified_native_cache_geometry_v1"
SCENARIOS=((.95,.93),(1.05,.965))

def timing_binding(root):
    return digest(encode(cache_token(root)))

def namespace(db,root,config,sha):
    base=Path(__file__).resolve().parent
    ns=digest(encode([lib.namespace(root,sha),EVIDENCE,[(n,file_hash(base/n)) for n in (
        "native_mina_live_geometry.py","native_mina_timing_provider.py","native_mina_cache_timing.py",
        "native_mina_export.py","native_mina_export.lua","native_mina_normalizer_audit.py")]]))
    path=lib.db_path(db,root,config).with_name("live-geometry-"+ns+".sqlite3")
    for p in (path,*[Path(str(path)+s) for s in ("-wal","-shm","-journal")]):
        if p.is_symlink() or (p.exists() and (not p.is_file() or p.stat().st_nlink!=1)):
            raise ValueError("Invalid native geometry overlay path")
    return path,ns

def valid_record(v,sha,binding):
    return (v.get("source_evidence")==EVIDENCE and v.get("engine_sha256")==sha
        and v.get("timing")=="native_cache" and v.get("timing_binding")==binding
        and v.get("reference_geometry_exact") is True and v.get("live_ssr_scenarios_exact")==len(SCENARIOS)
        and v.get("comparison") in ("exact_cache_match","differs_from_cache")
        and len(v.get("reference_grid",[]))==len(lib.GRID)
        and len(v.get("grid",[]))==len(lib.GRID))

def load(db,root,config,sha):
    path,ns=namespace(db,root,config,sha)
    if not path.exists():return {}
    binding=timing_binding(root)
    with closing(lib.open_db(path)) as conn:
        conn.execute("BEGIN");values=lib.load(conn,ns)
    if len(values)>lib.MAX_CHARTS:raise ValueError("Native geometry record bound exceeded")
    # Stale cache dependencies exclude candidates; never fall back silently
    # to a geometry from this overlay with an invalid timing binding.
    current={cid:v for cid,v in values.items() if valid_record(v,sha,binding)}
    if timing_binding(root)!=binding:raise ValueError("Native timing binding changed during load")
    return current

def publish(db,root,config,sha,values):
    path,ns=namespace(db,root,config,sha)
    binding=timing_binding(root);records=[]
    for cid,v in values.items():
        if not valid_record(v,sha,binding):raise ValueError("Invalid native geometry admission")
        raw=encode(v)
        if len(raw)>lib.MAX_RECORD_BYTES:raise ValueError("Native geometry record too large")
        records.append((cid,ns,raw,digest(raw)))
    with closing(lib.open_db(path,True)) as conn:
        with conn:
            conn.execute("DELETE FROM results")
            conn.executemany("INSERT INTO results VALUES(?,?,?,?)",records)
            if timing_binding(root)!=binding:raise ValueError("Native timing binding changed during admission")
    return len(records)

def reference_grid(item):
    raw=lib.parse_msd_grid(item[1])
    if raw is None:raise ValueError("Missing stored MSD reference")
    return [numbers(dict(zip(SKILLS,map(f32,r)))) for r in raw]

def candidates_from_probe(report,rows,root,sha):
    if (report.get("kind")!="native527_timing_probe_v1" or report.get("passed") is not True
        or report.get("native_only") is not True or report.get("engine_sha256")!=sha
        or report.get("namespace")!=lib.namespace(root,sha)):
        raise ValueError("Probe not bound to current engine/library")
    keys=Counter(item[2] for item in rows.values())
    candidates=[];skips=Counter();seen=set()
    for r in report["rows"]:
        cid=r["chart_id"];item=rows.get(cid)
        if cid in seen:raise ValueError("Duplicate probe chart ID")
        seen.add(cid)
        if not item or item[2]!=r["chart_key"]:skips["inventory_mismatch"]+=1;continue
        if keys[item[2]]!=1:skips["duplicate_chart_key"]+=1;continue
        e=r.get("modes",{}).get("native_cache",{}).get("geometry_evidence")
        if not e:skips["no_candidate_geometry"]+=1;continue
        source=local_simfile(root,item[0])
        if source is None:skips["missing_source"]+=1;continue
        try:
            _,proof,hashes=lib.source_snapshot(root,source,strict=True)
            if proof!=e["source_digest"] or hashes[str(source)]!=e["source_sha256"] or e["variant_key"]!=r["variant_key"]:
                raise ValueError("Probe source changed")
            reference_grid(item)
        except (OSError,ValueError,KeyError,NotImplementedError):
            skips["stale_source_or_reference"]+=1;continue
        candidates.append({"chart_id":cid,"chart_key":item[2],"source":item[0],
            "source_sha256":e["source_sha256"],"source_digest":proof,"variant_key":e["variant_key"],
            "inventory_identity":lib.identity(item),"probe_rows_sha256":e["rows_sha256"]})
    return candidates,dict(skips)

def prepare_capture(db,probe,folder):
    with exclusive(update_lock(db)):
        config,root,engine,sha=lib.config_root(db)
        binding=timing_binding(root);rows=lib.legacy.inventory(root)
        report=json.loads(probe.read_text(encoding="utf-8"))
        candidates,skips=candidates_from_probe(report,rows,root,sha)
        if not candidates:raise ValueError("No unique current native geometry candidates")
        cases=[dict(c,id=c["chart_id"]+"-"+str(i),rate=rate,goal=goal,msd=False)
               for c in candidates for i,(rate,goal) in enumerate(SCENARIOS)]
        token=uuid.uuid4().hex;destination="Save/native-mina-"+token+".tsv"
        manifest={"schema":"mina527-export-v1","geometry_policy":EVIDENCE,"root":str(root),"token":token,
                  "destination":destination,"cases":cases,"skips":skips,"engine_sha256":sha,
                  "namespace":lib.namespace(root,sha),"probe_sha256":file_hash(probe)}
        actor_cases=",\n".join("{id="+lua_string(c["id"])+",key="+lua_string(c["chart_key"])+
            ",rate="+repr(c["rate"])+",goal="+repr(c["goal"])+"}" for c in cases)
        actor=(ROOT/"scripts/native_mina_export.lua").read_text(encoding="utf-8").replace("__CASES__","{\n"+actor_cases+"\n}").replace("__DESTINATION__",lua_string(destination)).replace("__TOKEN__",lua_string(token))
        if timing_binding(root)!=binding:raise ValueError("Native inventory changed during preparation")
        folder.mkdir(parents=True,exist_ok=False)
        write_new(folder/"manifest.json",json.dumps(manifest,indent=2,allow_nan=False).encode())
        write_new(folder/"actor.lua",actor.encode())
        return {"charts":len(candidates),"scenarios":len(cases),"skips":skips,"destination":destination}

def verify_live_group(service,root,item,cases,exported,resolver,sha,binding):
    if [(c["rate"],c["goal"]) for c in cases]!=list(SCENARIOS):raise ValueError("Unexpected live scenario set")
    c=cases[0];source=local_simfile(root,item[0])
    if source is None or c["inventory_identity"]!=lib.identity(item):raise ValueError("Current inventory differs")
    tokens,proof,hashes=lib.source_snapshot(root,source,strict=True)
    if proof!=c["source_digest"] or hashes[str(source)]!=c["source_sha256"]:raise ValueError("Source changed since capture preparation")
    entries=[]
    for case in cases:
        if any(case[k]!=c[k] for k in ("chart_id","chart_key","source","source_sha256","source_digest","variant_key","inventory_identity","probe_rows_sha256")):
            raise ValueError("Mixed live capture identity")
        e=exported[case["id"]]
        if "error" in e:raise ValueError(e["error"])
        if verify_reference_identity(case,e,resolver)!=source:raise ValueError("Native capture source differs")
        entries.append(e)
    if any(e["raw"]!=entries[0]["raw"] for e in entries):raise ValueError("Live geometry changed between scenarios")
    n,evidence,verify=native_prepare(root,item[0],item[2],c["variant_key"],native_raw=entries[0]["raw"])
    if evidence["rows_sha256"]!=c["probe_rows_sha256"]:raise ValueError("Current geometry differs from probe")
    specs=[{"command":"ssr","rate":r,"goals":[g]} for r,g in SCENARIOS]
    ssr=service.calculate_rows(n["rows"],specs)
    for answer,e in zip(ssr["results"],entries):
        actual=numbers(answer["rows"][0]["values"]);expected=numbers(e["live_ssr"])
        if any(actual[k]!=expected[k] for k in SKILLS):raise ValueError("Live SSR differs")
    grid=lib.grid_payload(service.calculate_rows(n["rows"],[{"command":"msd","rates":lib.GRID}]),item[1])
    if grid["rows_sha256"]!=evidence["rows_sha256"]:raise ValueError("Computed grid geometry differs")
    verify()
    if timing_binding(root)!=binding:raise ValueError("Native timing binding changed")
    return dict(grid,reference_grid=reference_grid(item),inventory_identity=lib.identity(item),stat_digest=tokens,
        source_digest=proof,source_sha256=c["source_sha256"],variant_key=c["variant_key"],timing="native_cache",
        timing_binding=binding,source_evidence=EVIDENCE,engine_sha256=sha,
        reference_geometry_exact=True,live_ssr_scenarios_exact=len(SCENARIOS),cache_origin_proven=False)

def audit(db,folder,*,admit=False):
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
        accepted={};out=[];resolver=LibraryResolver(root)
        with NativeMinaService(db,dict(config,mina527_cache=False),engine=engine,timeout=30) as service:
            for cid,cases in groups.items():
                entry={"chart_id":cid,"chart_key":cases[0]["chart_key"]}
                try:
                    item=rows[cid]
                    if item[2]!=entry["chart_key"] or keys[item[2]]!=1:raise ValueError("Unique current ChartKey required")
                    v=verify_live_group(service,root,item,cases,exported,resolver,sha,binding)
                    accepted[cid]=v
                    entry.update(status="verified",comparison=v["comparison"],max_abs_error=v["max_abs_error"],rows_sha256=v["rows_sha256"])
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,NotImplementedError,sqlite3.Error) as exc:
                    entry.update(status="blocked",reason=str(exc)[:300])
                out.append(entry)
        if timing_binding(root)!=binding or file_hash(destination)!=digest(raw):raise ValueError("Native timing or capture changed during audit")
        for cid,v in accepted.items():
            item=rows[cid];source=local_simfile(root,item[0])
            if source is None or not lib.valid_result(root,source,item,v,strict=True):raise ValueError("Accepted source changed")
        count=publish(db,root,config,sha,accepted) if admit and accepted else 0
    return {"kind":"native527_live_geometry_v1","passed":bool(accepted),"production_rating_changed":False,
            "selected":len(groups),"verified":len(accepted),"blocked":len(groups)-len(accepted),
            "admitted":count,"exact_live_scenarios_per_verified_chart":len(SCENARIOS),
            "verified_msd_comparisons":dict(Counter(v["comparison"] for v in accepted.values())),"rows":out}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    a=sub.add_parser("prepare");a.add_argument("--db",type=Path,required=True);a.add_argument("--probe",type=Path,required=True);a.add_argument("--folder",type=Path,required=True)
    a=sub.add_parser("audit");a.add_argument("--db",type=Path,required=True);a.add_argument("--folder",type=Path,required=True);a.add_argument("--output",type=Path,required=True);a.add_argument("--admit",action="store_true")
    a=p.parse_args()
    if a.command=="prepare":
        print(json.dumps(prepare_capture(a.db,a.probe,a.folder),indent=2));return 0
    if a.output.exists():raise FileExistsError(a.output)
    try:report=audit(a.db,a.folder,admit=a.admit)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError,sqlite3.Error) as exc:
        report={"kind":"native527_live_geometry_v1","passed":False,"reason":str(exc),"production_rating_changed":False}
    write_new(a.output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in report.items() if k!="rows"},indent=2))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
