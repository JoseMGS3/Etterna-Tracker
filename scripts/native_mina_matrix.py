"""6O.4: fresh live GetSSRs/GetMSD matrix; independent engine and row checks.
Run from the repo root. No cache/profile writes; install/restore reuse existing actor.
"""
import argparse
from collections import Counter,defaultdict
import json
import math
from pathlib import Path
import subprocess
import sys
import uuid

if __package__:
    from .native_mina_export import ROOT,DEFAULT_ENGINE,SKILLS,SCHEMA,load_manifest,parse_export,serialize_native,digest,write_new,lua_string,f32,compare,request,verify_info
    from .native_mina_normalizer_audit import verify_reference_identity,ordinal,geometry
    from .native_mina_normalizer import normalize,POLICY,add,sub,mul
else:
    from native_mina_export import ROOT,DEFAULT_ENGINE,SKILLS,SCHEMA,load_manifest,parse_export,serialize_native,digest,write_new,lua_string,f32,compare,request,verify_info
    from native_mina_normalizer_audit import verify_reference_identity,ordinal,geometry
    from native_mina_normalizer import normalize,POLICY,add,sub,mul

GRID=[i/10 for i in range(7,21)]
MID=[1.05,1.55]
GOALS=[.8,.8999,.9,.93,.95,.965,1.]
QUOTAS={"sm":12,"ssc":3,"osu":9}

def matrix_cases(previous,baseline,quotas=QUOTAS):
    if (baseline.get("token")!=previous["token"] or baseline.get("timing_source")!="emulated_cache"
        or baseline.get("policy")!=POLICY or baseline.get("osu_lifts") is not False
        or baseline.get("candidate_acceptance",{}).get("passed") is not True):
        raise ValueError("Expected accepted 6O.3 RC report for same export")
    old={r["id"]:r for r in baseline["rows"]}
    if len(old)!=len(baseline["rows"]) or set(old)!={c["id"] for c in previous["cases"]}:raise ValueError("Baseline inventory differs")
    by_key=defaultdict(list)
    for c in previous["cases"]:by_key[c["chart_key"]].append(c)
    selected=[];counts=Counter()
    for key,group in by_key.items():
        fmt=Path(group[0]["source"]).suffix.lower().lstrip(".")
        if counts[fmt]>=quotas.get(fmt,0):continue
        if not all(old[c["id"]]["status"]=="compared" and old[c["id"]]["geometry"]["absolute_times_exact"] and old[c["id"]]["serialized_rows_exact"] and old[c["id"]]["live_vs_offline"]["max_abs_error"]==0 for c in group):continue
        if any(any(c[k]!=group[0][k] for k in ("source","source_sha256","variant_key")) for c in group):raise ValueError("Inconsistent source identity")
        selected.append(group[0]);counts[fmt]+=1
    if dict(counts)!=quotas:raise ValueError("Insufficient exact charts by format: "+str(counts))
    cases=[]
    for c in selected:
        for rate in GRID+MID:
            goals=GOALS if rate in GRID else [.93]
            for i,goal in enumerate(goals):
                case=dict(c,id=c["id"]+"-mx-"+digest(f"{rate}:{goal}".encode())[:16],
                          rate=rate,goal=goal,expected_ssr=None,msd=i==0)
                case.pop("rows",None)
                cases.append(case)
    return cases

def prepare(previous_folder,baseline_path,folder):
    previous=load_manifest(previous_folder);baseline=json.loads(baseline_path.read_text(encoding="utf-8"))
    cases=matrix_cases(previous,baseline)
    sys.path.insert(0,str(ROOT))
    from tracker.desktop_charts import LibraryResolver
    root=Path(previous["root"]).resolve(strict=True);resolver=LibraryResolver(root)
    for c in {c["chart_key"]:c for c in cases}.values():
        path=resolver.source(c["source"])
        if path is None or digest(path.read_bytes())!=c["source_sha256"]:raise ValueError("Source changed: "+c["chart_key"])
    token=uuid.uuid4().hex;destination="Save/native-mina-"+token+".tsv"
    manifest={"schema":"mina527-export-v1","token":token,"root":str(root),"destination":destination,
              "cases":cases,"matrix":{"parent_token":previous["token"],"baseline_sha256":digest(baseline_path.read_bytes()),
              "expected_engine_sha256":baseline["engine_sha256"],"rates":GRID,"midrates":MID,"goals":GOALS,"formats":QUOTAS}}
    write_matrix_actor(manifest,folder)

def write_matrix_actor(manifest,folder):
    cases=manifest["cases"];token=manifest["token"];destination=manifest["destination"]
    rows=",\n".join("{id="+lua_string(c["id"])+",key="+lua_string(c["chart_key"])+
                     ",rate="+repr(c["rate"])+",goal="+repr(c["goal"])+",msd="+("true" if c["msd"] else "false")+",rating=true}" for c in cases)
    template=(ROOT/"scripts/native_mina_export.lua").read_text(encoding="utf-8")
    actor=template.replace("__CASES__","{\n"+rows+"\n}").replace("__DESTINATION__",lua_string(destination)).replace("__TOKEN__",lua_string(token))
    folder.mkdir(parents=True,exist_ok=False)
    write_new(folder/"manifest.json",json.dumps(manifest,ensure_ascii=True,allow_nan=False).encode())
    write_new(folder/"actor.lua",actor.encode())
    print("Prepared",len(cases),"matrix scenarios")


def retry(previous_folder,folder):
    """Preserve the matrix inventory, issue a fresh token and use current Lua.
    Never copy stale actor code, overlay backups or overwrite old exports.
    """
    manifest=load_manifest(previous_folder)
    if manifest.get("schema")!="mina527-export-v1" or "matrix" not in manifest or not manifest.get("cases"):
        raise ValueError("Expected an existing matrix manifest")
    old_token=manifest["token"];token=uuid.uuid4().hex
    manifest=dict(manifest,token=token,destination="Save/native-mina-"+token+".tsv",retry_of=old_token)
    write_matrix_actor(manifest,folder)

def msd_cache_value(x):
    # NotesWriterSSC::MSDsAtRateToString: std::to_string(float).substr(0,5).
    return f32(float(f"{f32(x):.6f}"[:5]))

def msd_interpolate(rate,grid):
    r=mul(f32(rate),10.);i=int(r)-7;prop=f32(r-int(r))
    if not 0<=i<len(GRID):raise ValueError("Outside MSD grid")
    low=grid[GRID[i]]
    if prop==0:return low
    high=grid[GRID[i+1]]
    return {k:add(mul(prop,sub(high[k],low[k])),low[k]) for k in SKILLS}

def validate_response(answer,mode,length):
    if answer.get("schema")!=SCHEMA or answer.get("calc_version")!=527 or answer.get("mode")!=mode or len(answer.get("rows",[]))!=length:
        raise ValueError("Unexpected "+mode+" response: "+str(answer.get("error","")))
    return answer["rows"]

def reproduction_acceptance(results,expected_ssr):
    """A distinct observational gate, never a prediction of cache origin.
    Each chart must match all its MSD rates in one coherent representation.
    Live SSR and geometry must still be exact using the original cache mode.
    """
    expected_rates=set(GRID+MID)
    def exact_msds(items,field):
        return (len(items)==len(expected_rates) and {s["rate"] for s in items}==expected_rates
                and all(s[field]["expected"]==s[field]["actual"] and s[field]["max_abs_error"]==0 for s in items))
    representations=Counter();unresolved=[]
    ssr_count=0;ssr_exact=True
    for row in results:
        ssr_count+=len(row["ssr"])
        ssr_exact=ssr_exact and all(s["expected"]==s["actual"] and s["max_abs_error"]==0 for s in row["ssr"])
        rep="unresolved"
        if row.get("status")=="compared" and row.get("serialized_rows_exact") is True and row.get("geometry",{}).get("absolute_times_exact") is True:
            if exact_msds(row["msd"],"full_precision"):rep="full"
            elif exact_msds(row["msd"],"cache_precision"):rep="cache"
            else:
                diag=row.get("raw_timing_msd_diagnostic",{})
                if (diag.get("timing_source")=="simfile" and "reason" not in diag
                    and diag.get("geometry",{}).get("row_masks_equal") is True
                    and len(row["msd"])==len(expected_rates) and {s["rate"] for s in row["msd"]}==expected_rates
                    and {s["rate"]:s["cache_precision"]["expected"] for s in diag.get("msd",[])}==
                        {s["rate"]:s["cache_precision"]["expected"] for s in row["msd"]}):
                    if exact_msds(diag["msd"],"full_precision"):rep="raw_full"
                    elif exact_msds(diag["msd"],"cache_precision"):rep="raw_cache"
        representations[rep]+=1
        if rep=="unresolved":unresolved.append(row["chart_key"])
    return {"scope":"observed_dual_representation","cache_origin_proven":False,
            "representations":dict(representations),"unresolved_charts":unresolved,
            "ssr_count":ssr_count,"msd_exact":(len(results)-len(unresolved))*len(expected_rates),
            "passed":bool(results) and ssr_count==expected_ssr and ssr_exact and not unresolved}

def run(folder,engine,output,*,diagnose_msd=False,request_fn=request,normalize_fn=normalize,batch=False):
    if output.exists():raise FileExistsError(output)
    manifest=load_manifest(folder)
    if "matrix" not in manifest:raise ValueError("Not a 6O.4 matrix manifest")
    engine_hash=digest(engine.read_bytes())
    if engine_hash!=manifest["matrix"]["expected_engine_sha256"]:raise ValueError("Engine differs from 6O.3 baseline")
    root=Path(manifest["root"]).resolve(strict=True)
    sys.path.insert(0,str(ROOT))
    from tracker.desktop_charts import LibraryResolver
    resolver=LibraryResolver(root);metadata={}
    export_bytes=(root/manifest["destination"]).read_bytes()
    native=parse_export(export_bytes.decode("utf-8"),manifest["token"],metadata=metadata)
    if metadata.get("osu_lifts") is not False:raise ValueError("Matrix requires lifts disabled, same as accepted baseline")
    # Keep the full private score inventory in the local native TSV only.
    metadata.pop("score_rows",None)
    metadata["profile_guid_available"]=bool(metadata.pop("profile_guid",None))
    cases=manifest["cases"]
    if len({c["id"] for c in cases})!=len(cases) or set(native)!={c["id"] for c in cases}:raise ValueError("Export inventory differs")
    groups=defaultdict(list)
    for c in cases:groups[c["chart_key"]].append(c)
    results=[]
    for key,group in groups.items():
        out={"chart_key":key,"format":Path(group[0]["source"]).suffix.lower().lstrip("."),"ssr":[],"msd":[]}
        try:
            c=group[0];e=native[c["id"]];source=verify_reference_identity(c,e,resolver)
            normalized=normalize_fn(source,ordinal(c),emulate_cache=True)
            raw=e["raw"];rows=serialize_native(raw);out["geometry"]=geometry(raw,normalized["raw_rows"])
            out["serialized_rows_exact"]=rows==normalized["rows"]
            if not out["geometry"]["absolute_times_exact"] or not out["serialized_rows_exact"]:raise ValueError("6O.3 row regression")
            for entry in group:
                other=native[entry["id"]]
                if "error" in other:raise ValueError(other["error"])
                if (other["key"],other["filename"])!=(e["key"],e["filename"]) or other["raw"]!=raw:raise ValueError("Native geometry changed within matrix")
                if bool("live_msd" in other)!=entry["msd"]:raise ValueError("MSD inventory differs")
            if batch:
                commands=[{"command":"msd","rows":rows,"rates":GRID}]+[
                    {"command":"ssr","rows":rows,"rate":rate,"goals":[c["goal"] for c in group if c["rate"]==rate]} for rate in GRID+MID]
                info,answer,*ssr_answers=request_fn(engine,[{"command":"info"}]+commands)
                answers=iter(ssr_answers)
            else:
                info,answer=request_fn(engine,[{"command":"info"},{"command":"msd","rows":rows,"rates":GRID}])
            verify_info(info)
            grid={}
            for rate,row in zip(GRID,validate_response(answer,"msd",len(GRID))):
                if f32(rate)!=row["rate"]:raise ValueError("MSD rate echo differs")
                grid[rate]=row["values"]
            cached={r:{k:msd_cache_value(v) for k,v in x.items()} for r,x in grid.items()}
            for rate in GRID+MID:
                g=[c for c in group if c["rate"]==rate]
                if not g:raise ValueError("Missing rate")
                goals=[c["goal"] for c in g]
                if batch:answer=next(answers)
                else:info,answer=request_fn(engine,[{"command":"info"},{"command":"ssr","rows":rows,"rate":rate,"goals":goals}])
                verify_info(info)
                if answer.get("rate")!=f32(rate):raise ValueError("SSR rate echo differs")
                for c,row in zip(g,validate_response(answer,"ssr",len(g))):
                    if row["goal"]!=f32(c["goal"]) or row["effective_goal"]!=min(f32(c["goal"]),f32(.965)):raise ValueError("Goal echo differs")
                    out["ssr"].append({"rate":rate,"goal":c["goal"],**compare(native[c["id"]]["live_ssr"],row["values"],0.)})
                m=[native[c["id"]]["live_msd"] for c in g if c["msd"]]
                if len(m)!=1:raise ValueError("Missing or duplicate MSD")
                direct=msd_interpolate(rate,grid);cache=msd_interpolate(rate,cached)
                out["msd"].append({"rate":rate,"mode":"grid" if rate in GRID else "interpolated",
                    "full_precision":compare(m[0],direct,0.),"cache_precision":compare(m[0],cache,0.)})
            if diagnose_msd and any(s["cache_precision"]["max_abs_error"] for s in out["msd"]) and any(s["full_precision"]["max_abs_error"] for s in out["msd"]):
                # A fresh song load may calculate MSD before timing is
                # rounded into cache. Test that independent hypothesis
                # without using native MSD values to choose rows.
                diagnostic={"timing_source":"simfile","promoted":False}
                try:
                    original=normalize_fn(source,ordinal(c),emulate_cache=False)
                    diagnostic["geometry"]=geometry(raw,original["raw_rows"])
                    diagnostic["serialized_rows_exact"]=rows==original["rows"]
                    info,answer=request_fn(engine,[{"command":"info"},{"command":"msd","rows":original["rows"],"rates":GRID}])
                    verify_info(info);raw_grid={}
                    for rate,row in zip(GRID,validate_response(answer,"msd",len(GRID))):
                        if f32(rate)!=row["rate"]:raise ValueError("Raw MSD rate echo differs")
                        raw_grid[rate]=row["values"]
                    raw_cache={rate:{k:msd_cache_value(v) for k,v in x.items()} for rate,x in raw_grid.items()}
                    diagnostic["msd"]=[{"rate":s["rate"],"full_precision":compare(s["full_precision"]["expected"],msd_interpolate(s["rate"],raw_grid),0.),
                        "cache_precision":compare(s["cache_precision"]["expected"],msd_interpolate(s["rate"],raw_cache),0.)} for s in out["msd"]]
                    diagnostic["full_exact"]=all(s["full_precision"]["max_abs_error"]==0 for s in diagnostic["msd"])
                    diagnostic["cache_exact"]=all(s["cache_precision"]["max_abs_error"]==0 for s in diagnostic["msd"])
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,NotImplementedError,subprocess.SubprocessError) as exc:
                    diagnostic["reason"]=str(exc)
                out["raw_timing_msd_diagnostic"]=diagnostic
            if digest(source.read_bytes())!=c["source_sha256"]:raise ValueError("Source changed during audit")
            out["status"]="compared"
        except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,NotImplementedError,subprocess.SubprocessError) as exc:
            out.update(status="error",reason=str(exc))
        results.append(out)
    ssr=[s for r in results for s in r["ssr"]];msd=[s for r in results for s in r["msd"]]
    # Do not fit a per-value correction. A complete chart must match one
    # coherent display representation (fresh or cache-truncated).
    for r in results:
        r["msd_representation"]="full" if len(r["msd"])==len(GRID+MID) and all(s["full_precision"]["max_abs_error"]==0 for s in r["msd"]) else (
            "cache" if len(r["msd"])==len(GRID+MID) and all(s["cache_precision"]["max_abs_error"]==0 for s in r["msd"]) else "unresolved")
    passed=(len(ssr)==len(cases) and all(s["max_abs_error"]==0 for s in ssr)
            and len(msd)==len(groups)*len(GRID+MID)
            and all(r["status"]=="compared" and r["msd_representation"]!="unresolved" for r in results))
    report={"kind":"native_mina_6o4_matrix","token":manifest["token"],"engine_sha256":engine_hash,
            "manifest_sha256":digest((folder/"manifest.json").read_bytes()),"export_sha256":digest(export_bytes),"policy":POLICY,
            "metadata":metadata,"matrix":manifest["matrix"],"charts":len(groups),
            "ssr_attempted":len(cases),"ssr_exact":sum(s["max_abs_error"]==0 for s in ssr),
            "msd_attempted":len(groups)*len(GRID+MID),"msd_full_exact":sum(s["full_precision"]["max_abs_error"]==0 for s in msd),
            "msd_cache_exact":sum(s["cache_precision"]["max_abs_error"]==0 for s in msd),
            "representations":dict(Counter(r["msd_representation"] for r in results)),
            "passed":passed,"native_parity_proven":False,"rows":results}
    if diagnose_msd:report["reproduction_acceptance"]=reproduction_acceptance(results,len(cases))
    output.parent.mkdir(parents=True,exist_ok=True)
    write_new(output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in report.items() if k not in ("rows","metadata")},indent=2))
    return 0 if passed else 1

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="cmd",required=True)
    a=sub.add_parser("prepare");a.add_argument("--previous-folder",type=Path,required=True);a.add_argument("--baseline-report",type=Path,required=True);a.add_argument("--folder",type=Path,required=True)
    a=sub.add_parser("retry");a.add_argument("--previous-folder",type=Path,required=True);a.add_argument("--folder",type=Path,required=True)
    a=sub.add_parser("audit");a.add_argument("--folder",type=Path,required=True);a.add_argument("--engine",type=Path,default=DEFAULT_ENGINE);a.add_argument("--output",type=Path,required=True);a.add_argument("--diagnose-msd",action="store_true")
    a=p.parse_args()
    if a.cmd=="prepare":prepare(a.previous_folder,a.baseline_report,a.folder);return 0
    if a.cmd=="retry":retry(a.previous_folder,a.folder);return 0
    return run(a.folder,a.engine.resolve(strict=True),a.output,diagnose_msd=a.diagnose_msd)

if __name__=="__main__":raise SystemExit(main())
