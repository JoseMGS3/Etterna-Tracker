"""6O.6: experimental native SSR Gain, isolated CLI (no desktop writes).
Use only an accepted fresh matrix, verified live baseline, exact source rows
and the same MinaCalc executable. No automatic fallback to legacy engine.
"""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import subprocess
import sys

if __package__:
    from .native_mina_export import ROOT,DEFAULT_ENGINE,SKILLS,digest,write_new,f32,request,verify_info,numbers,serialize_native
    from .native_mina_matrix import validate_response,reproduction_acceptance
    from .native_mina_normalizer import normalize,POLICY
    from .native_mina_normalizer_audit import verify_reference_identity,ordinal,geometry
    from .native_mina_rating import load_snapshot,rating_metadata,audit as audit_rating,select_all,select_chart,ratings,rate_key,selection_variants,invariant_ratings
else:
    from native_mina_export import ROOT,DEFAULT_ENGINE,SKILLS,digest,write_new,f32,request,verify_info,numbers,serialize_native
    from native_mina_matrix import validate_response,reproduction_acceptance
    from native_mina_normalizer import normalize,POLICY
    from native_mina_normalizer_audit import verify_reference_identity,ordinal,geometry
    from native_mina_rating import load_snapshot,rating_metadata,audit as audit_rating,select_all,select_chart,ratings,rate_key,selection_variants,invariant_ratings

GAIN_POLICY="native-527-live-baseline-candidate-v1"

def counterfactual(scores,selected,chart_key,rate,goal,values,*,variants=None,prepared=None):
    """Replace a rate PB only after a strictly higher normalized Wife.
    Keep every other score and reapply native top-two rules, not family caps.
    """
    rate=f32(rate);goal=f32(goal);numbers(values)
    if not .7-1e-7<=rate<=2 or not 0.8<goal<=1:raise ValueError("Unsupported gain rate/goal")
    key=rate_key(rate)
    group=[dict(s) for s in (prepared.groups.get(chart_key,[]) if prepared is not None else scores) if s["chart_key"]==chart_key]
    same=[s for s in group if rate_key(s["rate"])==key and s["pb"]]
    if len(same)>1:raise ValueError("Ambiguous live PB")
    if same and goal<=same[0]["goal"]:
        return {"status":"not_pb_improvement","previous_goal":same[0]["goal"]}
    if same:same[0]["pb"]=False
    hypothetical={"score_key":"~native-hypothetical","chart_key":chart_key,"rate":rate,
                  "goal":goal,"calc_version":527,"valid":True,"no_cc":True,"failed":False,
                  "pb":True,"values":values}
    if prepared is None and any(s["score_key"]==hypothetical["score_key"] for s in scores):raise ValueError("Synthetic score key collision")
    group.append(hypothetical)
    # A tied target may have invariant rating but uncertain selection identity.
    replacement=select_chart(group,strict_identity=True)
    if prepared is None:
        if variants is None:variants=[selected]
        before=invariant_ratings(variants)
        after=invariant_ratings([dict(v,**{chart_key:replacement}) for v in variants])
    else:
        before=prepared.before
        after=prepared.after(chart_key,replacement)
    delta={k:after[k]-before[k] for k in SKILLS}
    return {"status":"projected","selected":any(s is hypothetical for s in replacement),
            "previous_goal":same[0]["goal"] if same else None,
            "before":before,"after":after,"delta":delta,"ssr":values}

def check_matrix(report,manifest,manifest_hash,engine_hash,export_hash):
    if (report.get("kind")!="native_mina_6o4_matrix" or report.get("token")!=manifest["token"]
        or report.get("manifest_sha256")!=manifest_hash or report.get("engine_sha256")!=engine_hash
        or report.get("export_sha256")!=export_hash
        or report.get("policy")!=POLICY
        or report.get("ssr_exact")!=report.get("ssr_attempted") or report.get("ssr_attempted")!=len(manifest["cases"])):
        raise ValueError("6O.4 matrix not accepted or mismatched")
    dual=report.get("reproduction_acceptance")
    accepted_dual=(isinstance(dual,dict) and dual.get("passed") is True
                   and dual==reproduction_acceptance(report["rows"],len(manifest["cases"])))
    if report.get("passed") is not True and not accepted_dual:raise ValueError("6O.4 matrix not accepted or mismatched")
    charts={r["chart_key"]:r for r in report["rows"]}
    if len(charts)!=len(report["rows"]) or set(charts)!={c["chart_key"] for c in manifest["cases"]}:
        raise ValueError("Matrix chart inventory differs")
    for r in charts.values():
        if (r.get("status")!="compared" or r.get("serialized_rows_exact") is not True
            or not r.get("geometry",{}).get("absolute_times_exact") or (r.get("msd_representation") not in ("full","cache") and not accepted_dual)):
            raise ValueError("Matrix chart not accepted")
    return charts

def run(folder,matrix_report,rating_report,engine,output,chart_keys,rates,goals,limit,rating_folder=None,*,request_fn=request,normalize_fn=normalize,prepared_factory=None):
    if output.exists():raise FileExistsError(output)
    report={"kind":"native_mina_6o6_gain_candidate","policy":GAIN_POLICY,"experimental":True,
            "production_enabled":False,"passed":False,"rows":[]}
    try:
        manifest,native,meta,export_hash=load_snapshot(folder)
        engine_hash=digest(engine.read_bytes())
        report.update(token=manifest["token"],engine_sha256=engine_hash,export_sha256=export_hash)
        matrix=json.loads(matrix_report.read_text(encoding="utf-8"))
        charts=check_matrix(matrix,manifest,digest((folder/"manifest.json").read_bytes()),engine_hash,export_hash)
        old=json.loads(rating_report.read_text(encoding="utf-8"));live=audit_rating(folder,rating_folder)
        if old!=live or live.get("passed") is not True or live.get("export_sha256")!=export_hash:
            raise ValueError("6O.5 rating baseline not accepted or mismatched")
        meta,binding=rating_metadata(rating_folder,manifest,meta,export_hash)
        if any(live.get(k)!=v for k,v in binding.items()):raise ValueError("Rating export changed during gain audit")
        report.update(binding)
        scores=meta["score_rows"];variants=selection_variants(scores);selected=variants[0]
        prepared=prepared_factory(scores,variants) if prepared_factory is not None else None
        report["baseline"]=invariant_ratings(variants) if prepared is None else prepared.before
        if report["baseline"]!=live["actual"]:raise ValueError("Prepared baseline differs from accepted rating")
        report["baseline_selection_variants"]=len(variants)
        report["matrix_acceptance_scope"]="strict" if matrix.get("passed") is True else "observed_dual_representation"
        report["baseline_error_vs_game"]=live["max_abs_error"]
        sys.path.insert(0,str(ROOT))
        from tracker.desktop_charts import LibraryResolver
        resolver=LibraryResolver(Path(manifest["root"]).resolve(strict=True))
        cases={}
        for c in manifest["cases"]:cases.setdefault(c["chart_key"],c)
        keys=chart_keys or list(cases)[:limit]
        if len(set(keys))!=len(keys) or any(k not in charts for k in keys):raise ValueError("Gain chart outside accepted matrix")
        if len(keys)*len(rates)*len(goals)>200:raise ValueError("Gain batch too large")
        for key in keys:
            c=cases[key];e=native[c["id"]]
            try:
                source=verify_reference_identity(c,e,resolver)
                norm=normalize_fn(source,ordinal(c),emulate_cache=True,use_lifts=False)
                raw=e["raw"];rows=serialize_native(raw)
                if not geometry(raw,norm["raw_rows"])["absolute_times_exact"] or rows!=norm["rows"]:
                    raise ValueError("Native geometry changed")
                if digest(source.read_bytes())!=c["source_sha256"]:raise ValueError("Source changed")
            except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,NotImplementedError) as exc:
                for rate in rates:
                    for goal in goals:report["rows"].append({"chart_key":key,"rate":rate,"goal":goal,"status":"error","reason":str(exc)})
                continue
            for rate in rates:
                try:
                    info,answer=request_fn(engine,[{"command":"info"},{"command":"ssr","rows":norm["rows"],"rate":rate,"goals":goals}])
                    verify_info(info)
                    if answer.get("rate")!=f32(rate):raise ValueError("Engine rate echo differs")
                    results=validate_response(answer,"ssr",len(goals))
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError,subprocess.SubprocessError) as exc:
                    for goal in goals:report["rows"].append({"chart_key":key,"rate":rate,"goal":goal,"status":"error","reason":str(exc)})
                    continue
                for goal,row in zip(goals,results):
                    base={"chart_key":key,"rate":rate,"goal":goal}
                    try:
                        if row["goal"]!=f32(goal) or row["effective_goal"]!=min(f32(goal),f32(.965)):raise ValueError("Engine goal echo differs")
                        if digest(source.read_bytes())!=c["source_sha256"]:raise ValueError("Source changed")
                        result=counterfactual(scores,selected,key,rate,goal,row["values"],variants=variants,prepared=prepared)
                        report["rows"].append(dict(base,effective_goal=row["effective_goal"],**result))
                    except (ValueError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:
                        report["rows"].append(dict(base,status="error",reason=str(exc)))
        report["status"]=dict(Counter(r["status"] for r in report["rows"]))
        report["positive_overall"]=sum(r.get("delta",{}).get("Overall",0)>0 for r in report["rows"])
        report["passed"]=bool(report["rows"]) and all(r["status"] in ("projected","not_pb_improvement") for r in report["rows"]) and any(r["status"]=="projected" for r in report["rows"])
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:
        report["reason"]=str(exc)
    output.parent.mkdir(parents=True,exist_ok=True)
    write_new(output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in report.items() if k!="rows"},indent=2))
    return 0 if report["passed"] else 1

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--folder",type=Path,required=True);p.add_argument("--matrix-report",type=Path,required=True)
    p.add_argument("--rating-report",type=Path,required=True);p.add_argument("--engine",type=Path,default=DEFAULT_ENGINE)
    p.add_argument("--output",type=Path,required=True);p.add_argument("--chart-key",nargs="+")
    p.add_argument("--rating-folder",type=Path)
    p.add_argument("--rates",nargs="+",type=float,default=[1.2,1.5]);p.add_argument("--goals",nargs="+",type=float,default=[.95,.98])
    p.add_argument("--limit",type=int,default=6)
    a=p.parse_args()
    if (not 1<=a.limit<=24 or len(set(a.rates))!=len(a.rates) or len(set(a.goals))!=len(a.goals)
        or any(not math.isfinite(r) or not .7<=r<=2 for r in a.rates)
        or any(not math.isfinite(g) or not .8<g<=1 for g in a.goals)):
        p.error("Invalid gain scenario")
    return run(a.folder,a.matrix_report,a.rating_report,a.engine.resolve(strict=True),a.output,a.chart_key,a.rates,a.goals,a.limit,a.rating_folder)

if __name__=="__main__":raise SystemExit(main())
