"""Compare the offline native normalizer with previously exported native rows.
No theme install, game execution, cache or profile writes.
"""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re
import subprocess
import sqlite3
import sys
import time

if __package__:
    from .native_mina_audit import ROOT,DEFAULT_ENGINE,SCHEMA,request,verify_info,compare
    from .native_mina_export import load_manifest,parse_export,serialize_native,digest,write_new
    from .native_mina_normalizer import normalize,POLICY,source_features,source_ordinals
else:
    from native_mina_audit import ROOT,DEFAULT_ENGINE,SCHEMA,request,verify_info,compare
    from native_mina_export import load_manifest,parse_export,serialize_native,digest,write_new
    from native_mina_normalizer import normalize,POLICY,source_features,source_ordinals

def geometry(a,b):
    # a=reference, b=offline; do not pair unequal row IDs by nearest time.
    matched=len(a)==len(b)
    ids=all(x[0]==y[0] and x[1]==y[1] for x,y in zip(a,b)) and matched
    first=next(({"index":i,"reference":x,"offline":y}
        for i,(x,y) in enumerate(zip(a,b)) if tuple(x)!=tuple(y)),None)
    if first is None and not matched:
        i=min(len(a),len(b));first={"index":i,"reference":a[i] if i<len(a) else None,
                                   "offline":b[i] if i<len(b) else None}
    return {"reference_count":len(a),"offline_count":len(b),"row_masks_equal":ids,
            "absolute_times_exact":ids and first is None,
            "max_abs_time_error_seconds":max((abs(x[2]-y[2]) for x,y in zip(a,b)),default=0.) if ids else None,
            "first_difference":first}

def ordinal(c):
    m=re.fullmatch(r"V1:([0-9a-f]{64}):(single|[0-9]+)",c["variant_key"])
    if not m or m[1]!=c["source_sha256"]:raise ValueError("Unverified source variant")
    return None if m[2]=="single" else int(m[2])

def verify_reference_identity(c,e,resolver):
    source=resolver.source(c["source"])
    if source is None:raise ValueError("Manifest source not resolved")
    exported=resolver.source(e["filename"])
    if exported is None:raise ValueError("Native exported source not resolved")
    if exported!=source:raise ValueError("Native filename mismatch")
    if e["key"]!=c["chart_key"]:raise ValueError("Native ChartKey mismatch")
    if digest(source.read_bytes())!=c["source_sha256"]:raise ValueError("Manifest source SHA256 mismatch")
    return source


def diagnose_identity(c,e,resolver,*,emulate_cache=False,use_lifts=False):
    """Read-only evidence for aliases. Never promote a path mismatch.
    Paths stay local; hashes and matching geometry are reported separately.
    """
    source=resolver.source(c["source"])
    exported=resolver.source(e["filename"])
    if source is None or exported is None:raise ValueError("Unresolved diagnostic source")
    raw=source.read_bytes();other=exported.read_bytes()
    result={"chart_key":c["chart_key"],"same_chart_key":e["key"]==c["chart_key"],
            "manifest_sha256":c["source_sha256"],"source_sha256":digest(raw),
            "native_source_sha256":digest(other),"byte_identical":raw==other,
            "same_folder":source.parent==exported.parent,
            "native_format":exported.suffix.lower().lstrip("."),
            "manifest_format":source.suffix.lower().lstrip(".")}
    result["source_unchanged"]=result["source_sha256"]==c["source_sha256"]
    if not result["same_chart_key"] or not result["source_unchanged"]:
        result["classification"]="identity_or_source_changed"
    elif not result["byte_identical"]:
        result["classification"]="different_source_bytes"
    elif result["native_format"]!=result["manifest_format"]:
        result["classification"]="identical_bytes_different_format"
    else:
        result["classification"]="byte_identical_alias"
        # OSU may use sibling timing; compare the selected source's
        # actual normalized geometry rather than assume equivalence.
        try:
            normalized=normalize(source,ordinal(c),emulate_cache=emulate_cache,use_lifts=use_lifts)
            result["geometry"]=geometry(e["raw"],normalized["raw_rows"])
            result["serialized_rows_exact"]=serialize_native(e["raw"])==normalized["rows"]
            if source.read_bytes()!=raw or exported.read_bytes()!=other:raise ValueError("Source changed during alias diagnostic")
        except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,NotImplementedError) as exc:
            result["diagnostic_error"]=str(exc)
            result.pop("geometry",None);result.pop("serialized_rows_exact",None)
    return result


def variant_geometry(path,index,e,*,emulate_cache,use_lifts,timing_override=None):
    normalized=normalize(path,index,emulate_cache=emulate_cache,use_lifts=use_lifts,timing_override=timing_override)
    return {"geometry":geometry(e["raw"],normalized["raw_rows"]),
            "serialized_rows_exact":serialize_native(e["raw"])==normalized["rows"]}


def diagnose_variants(c,e,resolver,*,emulate_cache=False,use_lifts=False):
    """Compare manifest variant and candidate native variants independently.
    Never relabel a different source as the requested chart.
    """
    source=resolver.source(c["source"]);native=resolver.source(e["filename"])
    if source is None or native is None or e["key"]!=c["chart_key"]:raise ValueError("Unresolved variant identity")
    if digest(source.read_bytes())!=c["source_sha256"]:raise ValueError("Manifest source changed")
    native_hash=digest(native.read_bytes())
    def attempt(path,index):
        result={"ordinal":index}
        try:result.update(variant_geometry(path,index,e,emulate_cache=emulate_cache,use_lifts=use_lifts))
        except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,NotImplementedError) as exc:
            result["reason"]=str(exc)
        return result
    selected=attempt(source,ordinal(c))
    candidates=[attempt(native,i) for i in source_ordinals(native)]
    matches=[x["ordinal"] for x in candidates if x.get("serialized_rows_exact") and x["geometry"]["absolute_times_exact"]]
    if digest(native.read_bytes())!=native_hash or digest(source.read_bytes())!=c["source_sha256"]:raise ValueError("Source changed during variant comparison")
    return {"chart_key":c["chart_key"],"native_source_sha256":native_hash,
            "manifest_variant":selected,"native_variants":candidates,
            "exact_native_ordinals":matches,"unique_native_geometry_match":len(matches)==1,
            "identity_promoted":False}


def candidate_acceptance(report,baseline):
    """Limited sample acceptance, distinct from full-inventory parity.
    Every excluded case must already be present with the same exclusion
    status in the baseline. Numerical discrepancies never count as exclusions.
    """
    previous={r["id"]:r for r in baseline["rows"]}
    current={r["id"]:r for r in report["rows"]}
    inventory=(len(previous)==len(baseline["rows"]) and len(current)==len(report["rows"]) and
               previous.keys()==current.keys() and all(
               all(r.get(k)==previous[i].get(k) for k in ("chart_key","format","rate","goal"))
               for i,r in current.items()))
    same_mode=report.get("timing_source")==baseline.get("timing_source")=="emulated_cache"
    exclusions=[r for r in current.values() if r["status"]!="compared"]
    unexpected=[r["id"] for r in exclusions if r["status"] not in ("unsupported","reference_unresolved")
                or previous.get(r["id"],{}).get("status")!=r["status"]]
    regression=baseline_check(report,baseline)
    exact=bool(report.get("all_comparable_exact"))
    return {"scope":"supported_cases_in_same_export_only","same_inventory":inventory,
            "same_timing_mode":same_mode,"regression_passed":regression["passed"],
            "all_comparable_exact":exact,"excluded_cases":len(exclusions),
            "unexpected_exclusions":unexpected,
            "passed":inventory and same_mode and regression["passed"] and exact and not unexpected}


def baseline_check(report,baseline):
    for key in ("token","engine_sha256","osu_lifts"):
        if report[key]!=baseline[key]:raise ValueError("Baseline identity differs: "+key)
    current={r["id"]:r for r in report["rows"]}
    previous=[r for r in baseline["rows"] if r["status"]=="compared" and
              r["geometry"]["absolute_times_exact"] and r["serialized_rows_exact"] and r["live_vs_offline"]["max_abs_error"]==0]
    if not previous:raise ValueError("No exact baseline cases")
    failures=[]
    for old in previous:
        new=current.get(old["id"])
        if (new is None or new["status"]!="compared" or
            any(new[k]!=old[k] for k in ("chart_key","rate","goal","format","geometry","serialized_rows_exact","live_vs_offline"))):
            failures.append(old["id"])
    return {"required":len(previous),"matched":len(previous)-len(failures),
            "regressions":failures,"passed":not failures}


def run(folder,engine,output,tolerance,*,use_cache_timing=False,use_lifts=False,emulate_cache=False,baseline=None,diagnose_exclusions=False):
    if use_cache_timing and emulate_cache:raise ValueError("Timing modes are mutually exclusive")
    sys.path.insert(0,str(ROOT))
    from tracker.desktop_charts import LibraryResolver
    if __package__:
        from .native_mina_cache_timing import cache_timing
    else:
        from native_mina_cache_timing import cache_timing
    if output.exists():raise FileExistsError(output)
    manifest=load_manifest(folder);root=Path(manifest["root"]).resolve(strict=True)
    resolver=LibraryResolver(root)
    metadata={}
    exported=parse_export((root/manifest["destination"]).read_text(encoding="utf-8"),manifest["token"],metadata=metadata)
    if "targeted" in manifest and "osu_lifts" not in metadata:raise ValueError("Targeted export missing live preference")
    if "osu_lifts" in metadata and metadata["osu_lifts"]!=use_lifts:raise ValueError("LiftsOnOsuHolds differs from native export; select matching --osu-lifts")
    if set(exported)!={c["id"] for c in manifest["cases"]}:raise ValueError("Export inventory differs")
    results=[];identity_diagnostics={};feature_inventory={};variant_diagnostics={};cache_diagnostics={};started=time.perf_counter()
    for c in manifest["cases"]:
        fmt=Path(c["source"]).suffix.lower().lstrip(".")
        base={"id":c["id"],"chart_key":c["chart_key"],"format":fmt,"rate":c["rate"],"goal":c["goal"]}
        e=exported[c["id"]]
        try:
            if "error" in e:raise ValueError(e["error"])
            source=verify_reference_identity(c,e,resolver)
            index=ordinal(c)
            reference=serialize_native(e["raw"])
        except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as exc:
            if str(exc)=="Native filename mismatch" and c["chart_key"] not in identity_diagnostics:
                try:
                    identity_diagnostics[c["chart_key"]]=diagnose_identity(c,e,resolver,emulate_cache=emulate_cache,use_lifts=use_lifts)
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as diagnostic_error:
                    identity_diagnostics[c["chart_key"]]={"chart_key":c["chart_key"],"diagnostic_error":str(diagnostic_error)}
            if diagnose_exclusions and str(exc)=="Native filename mismatch" and c["chart_key"] not in variant_diagnostics:
                try:variant_diagnostics[c["chart_key"]]=diagnose_variants(c,e,resolver,emulate_cache=emulate_cache,use_lifts=use_lifts)
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,NotImplementedError) as err:
                    variant_diagnostics[c["chart_key"]]={"chart_key":c["chart_key"],"reason":str(err),"identity_promoted":False}
            results.append(dict(base,status="reference_unresolved",reason=str(exc)));continue
        try:
            if c["chart_key"] not in feature_inventory:
                try:feature_inventory[c["chart_key"]]=source_features(source)
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError):feature_inventory[c["chart_key"]]=None
            override=cache_timing(root,source,c["chart_key"],resolver) if use_cache_timing else None
            normalized=normalize(source,index,timing_override=override,use_lifts=use_lifts,emulate_cache=emulate_cache)
            if digest(source.read_bytes())!=c["source_sha256"]:raise ValueError("Source changed")
            g=geometry(e["raw"],normalized["raw_rows"])
            exact=reference==normalized["rows"]
            cmd={"command":"ssr","rate":c["rate"],"goals":[c["goal"]],"rows":normalized["rows"]}
            info,response=request(engine,[{"command":"info"},cmd]);verify_info(info)
            if response.get("schema")!=SCHEMA or response.get("calc_version")!=527 or response.get("mode")!="ssr" or len(response.get("rows",[]))!=1:
                raise ValueError("Unexpected engine response: "+str(response.get("error","")))
            v=response["rows"][0]["values"]
            ssr=compare(e["live_ssr"],v,tolerance)
            stored=compare(c["expected_ssr"],v,tolerance) if c["expected_ssr"] is not None else None
            results.append(dict(base,status="compared",geometry=g,serialized_rows_exact=exact,
                live_vs_offline=ssr,stored_vs_offline=stored))
        except NotImplementedError as exc:
            if diagnose_exclusions and not use_cache_timing and fmt=="osu" and c["chart_key"] not in cache_diagnostics:
                diagnostic={"chart_key":c["chart_key"],"standalone_reason":str(exc),"timing_source":"native_cache","standalone_promoted":False}
                try:
                    override=cache_timing(root,source,c["chart_key"],resolver)
                    diagnostic.update(variant_geometry(source,index,e,emulate_cache=False,use_lifts=use_lifts,timing_override=override))
                    if digest(source.read_bytes())!=c["source_sha256"]:raise ValueError("Source changed during cache diagnostic")
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,NotImplementedError,sqlite3.Error) as err:
                    diagnostic.pop("geometry",None);diagnostic.pop("serialized_rows_exact",None)
                    diagnostic["reason"]=str(err)
                cache_diagnostics[c["chart_key"]]=diagnostic
            results.append(dict(base,status="unsupported",reason=str(exc)))
        except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,subprocess.SubprocessError) as exc:
            results.append(dict(base,status="error",reason=str(exc)))
    valid=[r for r in results if r["status"]=="compared"]
    counts=Counter(r["status"] for r in results)
    formats={}
    for fmt in sorted({r["format"] for r in results}):
        group=[r for r in results if r["format"]==fmt];v=[r for r in group if r["status"]=="compared"]
        formats[fmt]={"attempted":len(group),"status":dict(Counter(r["status"] for r in group)),
                      "geometry_exact":sum(r["serialized_rows_exact"] for r in v),
                      "ssr_matches":sum(r["live_vs_offline"]["within_tolerance"] for r in v)}
    report={"kind":"offline_native_normalizer_audit","policy":POLICY,"token":manifest["token"],
        "engine_sha256":digest(engine.read_bytes()),"timing_source":"native_cache" if use_cache_timing else ("emulated_cache" if emulate_cache else "simfile"),
        "osu_lifts":use_lifts,"attempted":len(results),"comparable":len(valid),
        "status":dict(counts),"formats":formats,"tolerance":tolerance,
        "row_masks_equal":sum(r["geometry"]["row_masks_equal"] for r in valid),
        "absolute_times_exact":sum(r["geometry"]["absolute_times_exact"] for r in valid),
        "serialized_rows_exact":sum(r["serialized_rows_exact"] for r in valid),
        "live_ssr_exact":sum(r["live_vs_offline"]["max_abs_error"]==0 for r in valid),
        "live_ssr_matches":sum(r["live_vs_offline"]["within_tolerance"] for r in valid),
        "stored_ssr_comparable":sum(r["stored_vs_offline"] is not None for r in valid),
        "stored_ssr_matches":sum(r["stored_vs_offline"]["within_tolerance"] for r in valid if r["stored_vs_offline"] is not None),
        "max_abs_ssr_error":max((r["live_vs_offline"]["max_abs_error"] for r in valid),default=None),
        "elapsed_seconds":round(time.perf_counter()-started,3),
        "passed":len(valid)==len(results)>0 and all(r["serialized_rows_exact"] and r["live_vs_offline"]["within_tolerance"] for r in valid),
        "native_parity_proven":False,"rows":results}
    if "sample" in manifest:
        report["sample"]=manifest["sample"]
        report["unique_charts_comparable"]=len({r["chart_key"] for r in valid})
        report["unique_charts_exact"]=sum(all(r["status"]=="compared" and r["geometry"]["absolute_times_exact"] and r["serialized_rows_exact"] and r["live_vs_offline"]["max_abs_error"]==0 for r in results if r["chart_key"]==key) for key in {r["chart_key"] for r in results})
    report["identity_diagnostics"]=list(identity_diagnostics.values())
    if diagnose_exclusions:
        report["variant_diagnostics"]=list(variant_diagnostics.values())
        report["cache_exclusion_diagnostics"]=list(cache_diagnostics.values())
    report["native_preferences"]=metadata
    if "targeted" in manifest:report["targeted"]=manifest["targeted"]
    features={f for fs in feature_inventory.values() if fs is not None for f in fs}
    report["feature_coverage"]={}
    for f in sorted(features):
        keys={key for key,fs in feature_inventory.items() if fs is not None and f in fs}
        group=[r for r in results if r["chart_key"] in keys]
        exact_keys={key for key in keys if all(r["status"]=="compared" and r["geometry"]["absolute_times_exact"] and r["serialized_rows_exact"] and r["live_vs_offline"]["max_abs_error"]==0 for r in group if r["chart_key"]==key)}
        report["feature_coverage"][f]={"charts":len(keys),"exact_charts":len(exact_keys),"scenarios":len(group),"status":dict(Counter(r["status"] for r in group))}
    report["feature_scan_errors"]=sum(v is None for v in feature_inventory.values())
    report["all_comparable_exact"]=bool(valid) and all(r["geometry"]["absolute_times_exact"] and r["serialized_rows_exact"] and r["live_vs_offline"]["max_abs_error"]==0 for r in valid)
    report["passed"]=report["passed"] and report["all_comparable_exact"]
    if baseline is not None:
        report["baseline"]=baseline_check(report,baseline)
        report["passed"]=report["passed"] and report["baseline"]["passed"]
        report["candidate_acceptance"]=candidate_acceptance(report,baseline)
    output.parent.mkdir(parents=True,exist_ok=True)
    write_new(output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in report.items() if k!="rows"},indent=2))
    return 0 if report["passed"] else 1

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--folder",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--engine",type=Path,default=DEFAULT_ENGINE)
    p.add_argument("--tolerance",type=float,default=.01)
    p.add_argument("--baseline-report",type=Path,help="Require no regression on exact cases of same native export")
    p.add_argument("--diagnose-exclusions",action="store_true",help="Separate read-only variant and native-cache diagnostics; never promotes exclusions")
    timing=p.add_mutually_exclusive_group()
    timing.add_argument("--cache-timing",action="store_true",help="Separate diagnostic: use read-only native cached timing instead of raw timing")
    timing.add_argument("--emulate-cache-timing",action="store_true",help="Experimental cache serialization roundtrip from simfile; no database access")
    p.add_argument("--osu-lifts",action="store_true",help="Match Etterna LiftsOnOsuHolds=1; default matches official false")
    a=p.parse_args()
    if not math.isfinite(a.tolerance) or not 0<a.tolerance<=1:p.error("Invalid tolerance")
    return run(a.folder,a.engine.resolve(strict=True),a.output,a.tolerance,use_cache_timing=a.cache_timing,use_lifts=a.osu_lifts,emulate_cache=a.emulate_cache_timing,baseline=json.loads(a.baseline_report.read_text(encoding="utf-8")) if a.baseline_report else None,diagnose_exclusions=a.diagnose_exclusions)
if __name__=="__main__":raise SystemExit(main())
