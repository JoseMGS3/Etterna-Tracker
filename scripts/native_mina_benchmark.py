"""6O.7 reference/uncached, cold batched and warm persistent-cache benchmark.

Reuses the frozen 6O.4–6O.6 exports and compares full reports, not
rounded summaries. Writes only into a new explicit benchmark folder.
"""
import argparse
from collections import Counter,defaultdict
import contextlib
import io
import json
from pathlib import Path
import sys
import time
import tracemalloc
import sqlite3
import subprocess

if __package__:
    from . import native_mina_matrix as matrix,native_mina_gain as gain,native_mina_rating as rating
    from .native_mina_export import ROOT,DEFAULT_ENGINE,digest,write_new,request,f32
    from .native_mina_normalizer import normalize
    from .native_mina_perf import EngineCache,PreparedGain
else:
    import native_mina_matrix as matrix,native_mina_gain as gain,native_mina_rating as rating
    from native_mina_export import ROOT,DEFAULT_ENGINE,digest,write_new,request,f32
    from native_mina_normalizer import normalize
    from native_mina_perf import EngineCache,PreparedGain

def read(path):return json.loads(path.read_text(encoding="utf-8"))

class Meter:
    def __init__(self,backend):
        self.backend=backend;self.stats=Counter();self.prepared=None
    def call(self,engine,commands):
        start=time.perf_counter();self.stats["request_calls"]+=1
        self.stats["logical_commands"]+=len(commands)-1
        try:return self.backend(engine,commands)
        finally:self.stats["request_seconds"]+=time.perf_counter()-start
    def norm(self,*a,**kw):
        start=time.perf_counter();self.stats["normalizations"]+=1
        try:return normalize(*a,**kw)
        finally:self.stats["normalization_seconds"]+=time.perf_counter()-start
    def prepare(self,scores,variants):
        start=time.perf_counter()
        self.prepared=PreparedGain(scores,variants)
        self.stats["prepare_rating_seconds"]+=time.perf_counter()-start
        return self.prepared

def measure(fn,memory=False):
    if memory:tracemalloc.start()
    start=time.perf_counter();cpu=time.process_time()
    try:
        with contextlib.redirect_stdout(io.StringIO()):value=fn()
        result={"wall_seconds":time.perf_counter()-start,"python_cpu_seconds":time.process_time()-cpu}
        if memory:result["python_peak_traced_bytes"]=tracemalloc.get_traced_memory()[1]
        return value,result
    finally:
        if memory:tracemalloc.stop()

def edge_cases(folder,rating_folder,matrix_report):
    """Read-only counterfactual regression using actual matrix charts and
    live PBs. No claim that hypothetical scores were played in Etterna."""
    manifest,_,meta,h=rating.load_snapshot(folder)
    meta,_=rating.rating_metadata(rating_folder,manifest,meta,h)
    scores=meta["score_rows"];variants=rating.selection_variants(scores);selected=variants[0]
    prepared=PreparedGain(scores,variants);rows=[];seen=set()
    by_chart=defaultdict(list)
    for s in scores:
        if s["pb"]:by_chart[s["chart_key"]].append(s)
    for chart in matrix_report["rows"]:
        key=chart["chart_key"]
        for ssr in chart["ssr"]:
            # Use measured native matrix SSR for existing PB rates.
            prior=[s for s in by_chart[key] if rating.rate_key(s["rate"])==rating.rate_key(ssr["rate"])]
            if not prior or ssr["goal"]<=.8:continue
            p=prior[0];kind="replacement" if f32(ssr["goal"])>p["goal"] else "no_improvement"
            # Bound repeated similar cases, while seeking nonselected PBs.
            if sum(r["kind"]==kind for r in rows)>=24:continue
            ident=(key,ssr["rate"],ssr["goal"])
            if ident in seen:continue
            seen.add(ident)
            args=(scores,selected,key,ssr["rate"],ssr["goal"],ssr["actual"])
            def evaluate(prep):
                try:return gain.counterfactual(*args,variants=variants,prepared=prep)
                except (ValueError,NotImplementedError,ArithmeticError) as exc:return {"status":"rejected","reason":str(exc)}
            a=evaluate(None);b=evaluate(prepared)
            rows.append({"chart_key":key,"rate":ssr["rate"],"goal":ssr["goal"],"kind":kind,
                         "status":a["status"],"selected":a.get("selected"),"exact":a==b})
    coverage={"replacement_projected":sum(r["kind"]=="replacement" and r["status"]=="projected" for r in rows),
              "no_improvement_rejected":sum(r["kind"]=="no_improvement" and r["status"]=="not_pb_improvement" for r in rows),
              "nonselected":sum(r["selected"] is False for r in rows),
              "ambiguous_or_invalid_rejected":sum(r["status"]=="rejected" for r in rows)}
    return {"rows":rows,"coverage":dict(Counter(r["kind"] for r in rows)),
            "status":dict(Counter(r["status"] for r in rows)),"observed_paths":coverage,
            "passed":all(r["exact"] for r in rows) and coverage["replacement_projected"]>0 and coverage["no_improvement_rejected"]>0,
            "rating_cache":dict(prepared.stats)}

def run(a):
    engine=a.engine.resolve(strict=True);folder=a.folder.resolve(strict=True);rf=a.rating_folder.resolve(strict=True)
    reference={k:read(p) for k,p in (("matrix",a.matrix_report),("rating",a.rating_report),("gain",a.gain_report))}
    if (reference["matrix"].get("reproduction_acceptance",{}).get("passed") is not True or
        reference["rating"].get("passed") is not True or reference["gain"].get("passed") is not True):
        raise ValueError("Expected accepted 6O.4–6O.6 references")
    h=digest(engine.read_bytes())
    if h!=reference["matrix"]["engine_sha256"]:raise ValueError("Engine differs from reference")
    a.output_folder.mkdir(parents=True,exist_ok=False)
    out=a.output_folder;cache=out/"engine-results.sqlite3"
    report={"kind":"native_mina_6o7_benchmark","engine_sha256":h,"production_enabled":False,
            "native_parity_proven":False,"reference_hashes":{k:digest(p.read_bytes()) for k,p in (
                ("matrix",a.matrix_report),("rating",a.rating_report),("gain",a.gain_report))},
            "runs":{},"passed":False}
    try:
        # Rating audit remains uncached and revalidates the active snapshot.
        live,rt=measure(lambda:rating.audit(folder,rf),a.trace_memory)
        report["rating"]={**rt,"exact_reference":live==reference["rating"],"max_abs_error":live.get("max_abs_error")}
        if live!=reference["rating"]:raise ValueError("Rating reference differs")
        def exercise(name,backend=None):
            meter=Meter(request if backend is None else backend.request)
            mp=out/(name+"-matrix.json");gp=out/(name+"-gain.json")
            _,mt=measure(lambda:matrix.run(folder,engine,mp,diagnose_msd=True,request_fn=meter.call,
                          normalize_fn=meter.norm,batch=backend is not None),a.trace_memory)
            mx=read(mp);matrix_stats=dict(meter.stats);meter.stats.clear()
            cache_matrix=backend.summary() if backend is not None else None
            _,gt=measure(lambda:gain.run(folder,mp,a.rating_report,engine,gp,None,[1.2,1.5],[.95,.98],6,rf,
                          request_fn=meter.call,normalize_fn=meter.norm,
                          prepared_factory=meter.prepare if backend is not None else None),a.trace_memory)
            gx=read(gp)
            info={"matrix":{**mt,**matrix_stats,"exact_reference":mx==reference["matrix"]},
                  "gain":{**gt,**dict(meter.stats),"exact_reference":gx==reference["gain"]}}
            if backend is not None:
                info["cache_after_matrix"]=cache_matrix;info["cache_after_gain"]=backend.summary()
                info["prepared_rating"]=dict(meter.prepared.stats) if meter.prepared is not None else {}
            else:info["processes"]=matrix_stats["request_calls"]+meter.stats["request_calls"]
            report["runs"][name]=info
            if not info["matrix"]["exact_reference"] or not info["gain"]["exact_reference"]:
                raise ValueError(name+" full report regression")
            print(name+": exact matrix and gain; wall seconds",round(mt["wall_seconds"],3),round(gt["wall_seconds"],3),flush=True)
        print("6O.7: uncached reference",flush=True);exercise("uncached")
        print("6O.7: cold bounded batches",flush=True)
        with EngineCache(cache,engine,create=True) as backend:exercise("cold",backend)
        print("6O.7: warm cache (reopened)",flush=True)
        with EngineCache(cache,engine) as backend:exercise("warm",backend)
        cold=report["runs"]["cold"]["cache_after_gain"];warm=report["runs"]["warm"]["cache_after_gain"]
        report["cache_reuse"]={"cold_misses":cold["misses"],"warm_misses":warm["misses"],
                               "warm_hits":warm["hits"],"warm_processes":warm["processes"],
                               "passed":cold["misses"]>0 and warm["misses"]==0 and warm["hits"]==warm["requests"]
                                        and warm["entries"]==cold["entries"] and warm["processes"]==1}
        print("6O.7: existing PB scenarios",flush=True)
        edge,et=measure(lambda:edge_cases(folder,rf,reference["matrix"]),a.trace_memory)
        report["edge_cases"]={**edge,**et}
        reference_run=report["runs"]["uncached"]
        report["speedup"]={name:{part:reference_run[part]["wall_seconds"]/run[part]["wall_seconds"]
                                  for part in ("matrix","gain")} for name,run in report["runs"].items() if name!="uncached"}
        report["passed"]=report["cache_reuse"]["passed"] and edge["passed"] and digest(engine.read_bytes())==h
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError,NotImplementedError,sqlite3.Error,subprocess.SubprocessError) as exc:
        report["reason"]=str(exc)
    write_new(out/"benchmark.json",json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in report.items() if k!="edge_cases"},indent=2))
    return 0 if report["passed"] else 1

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("folder","rating-folder","matrix-report","rating-report","gain-report","output-folder"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--engine",type=Path,default=DEFAULT_ENGINE)
    p.add_argument("--trace-memory",action="store_true",help="Python allocations only; affects timing, not worker RSS")
    return run(p.parse_args())

if __name__=="__main__":raise SystemExit(main())
