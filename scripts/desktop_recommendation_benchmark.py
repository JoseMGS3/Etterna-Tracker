"""Opt-in latency matrix using the same recommended dispatch as the desktop.

Each configuration starts in a separate Python process; repetitions within
it retain session caches. Never clear shared engine caches or change settings.
Keep the game and desktop closed throughout the audit.
"""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import perf_counter

from tracker.desktop_api import dispatch, readonly
from tracker.desktop_charts import recommend_options
from tracker.incremental_store import file_hash
from .native_mina_export import write_new

SUITES=("all","impact","expected","other")


def matrix(suite,lo,hi):
    base={"min_rate":lo,"max_rate":hi,"played":"all","query":"","offset":0}
    gain=dict(base,tab="ssr_gain",mode="native",pool="Overall",
              gain_geometry="auto",limit=100)
    rows=[]
    if suite in ("all","impact"):
        for model in ("selected","dominant","hybrid"):
            for budget in ("quick","deep"):
                rows.append((f"impact_{model}_{budget}",dict(gain,gain_model=model,gain_depth=budget)))
    if suite in ("all","expected"):
        for mode in ("logit","global","local_recent"):
            for budget in ("quick","deep"):
                for depth in ("quick","balanced","adaptive","deep"):
                    rows.append((f"expected_{mode}_{budget}_{depth}",dict(gain,gain_model="expected",
                        gain_depth=budget,expected_distribution=mode,expected_depth=depth,expected_group=True)))
    if suite in ("all","other"):
        for mode,pool in (("native","Overall"),("dan","rc"),("dan","ln")):
            rows.append((f"training_{mode}_{pool}",dict(base,tab="training",mode=mode,pool=pool,
                level="progressive",limit=20)))
            for goal in ("same","faster"):
                rows.append((f"pb_{mode}_{pool}_{goal}",dict(base,tab="pb",mode=mode,pool=pool,
                    pb_mode=goal,min_increase=5,max_increase=15,limit=20)))
        for pool in ("rc","ln"):
            rows.append((f"dan_gain_{pool}",dict(base,tab="dan_gain",mode="dan",pool=pool,limit=100)))
    for _,options in rows:recommend_options(options)
    return rows


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),
        allow_nan=False).encode()).hexdigest()


def result_summary(result,elapsed):
    # Do not compare timing/counter fields. Compare the actual visible items
    # and key result metadata, including the reason for an empty result.
    fields=("policy","items","total","reason","gain_baseline","gain_saved",
            "gain_candidates","gain_evaluated","gain_skipped","gain_preliminary_evaluated",
            "gain_truncated","gain_time_truncated","available_rates","requested_rates")
    return {"api_seconds":elapsed,"internal_seconds":result.get("gain_elapsed_seconds"),
        "output_sha256":fingerprint({k:result.get(k) for k in fields}),
        "policy":result.get("policy"),"gain_policy":result.get("gain_policy"),
        "engine":result.get("gain_engine"),"items":len(result.get("items",[])),
        "total":result.get("total"),"reason":result.get("reason"),
        "blocked":bool(result.get("gain_blocked")),"time_truncated":result.get("gain_time_truncated"),
        "bounded":result.get("gain_truncated"),"evaluated":result.get("gain_evaluated"),
        "candidates":result.get("gain_candidates"),"skipped":result.get("gain_skipped"),
        "grid_charts":result.get("gain_grid_charts"),"inventory_charts":result.get("gain_inventory_charts"),
        "grid_diagnostics":result.get("gain_grid_diagnostics"),"stage_seconds":result.get("gain_stage_seconds"),
        "diagnostics":result.get("gain_diagnostics"),"warning":result.get("gain_warning")}


def run_case(db,options,repeat):
    runs=[]
    for _ in range(repeat):
        start=perf_counter()
        try:
            result=dispatch(db,"recommended",options)
            runs.append(result_summary(result,perf_counter()-start))
        except Exception as exc:
            runs.append({"api_seconds":perf_counter()-start,"error":f"{type(exc).__name__}: {exc}"})
            break
    complete=len(runs)==repeat and all("error" not in r and not r["blocked"] and
        r["time_truncated"] is not True for r in runs)
    match=complete and len({r["output_sha256"] for r in runs})==1
    status=("failed_or_incomplete" if not complete else "output_changed" if not match else
            "empty_result" if not runs[0]["items"] else "ok")
    return {"runs":runs,"status":status,"exact_output_match":match,
        "first_seconds":runs[0]["api_seconds"],
        "repeat_median_seconds":median(r["api_seconds"] for r in runs[1:]) if len(runs)>1 else None}


def evidence(db):
    with readonly(db,check=True) as con:
        row=con.execute("SELECT value FROM meta WHERE key='profile'").fetchone()
        if not row:raise ValueError("No published profile")
        profile=json.loads(row[0])
    path=Path(profile["native_profile"]).resolve(strict=True)
    actual=file_hash(path)
    if actual!=profile.get("profile_sha256"):raise ValueError("Profile changed; Reload first")
    coverage=db.parent/"native527-execution-coverage.json"
    return {"db_sha256":file_hash(db),"profile_sha256":actual,
        "coverage_sha256":file_hash(coverage) if coverage.is_file() else None}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True)
    p.add_argument("--output",type=Path)
    p.add_argument("--suite",choices=SUITES,default="all")
    p.add_argument("--repeat",type=int,choices=(2,3,4,5),default=2)
    p.add_argument("--min-rate",type=int,default=95)
    p.add_argument("--max-rate",type=int,default=105)
    p.add_argument("--worker",help=argparse.SUPPRESS)
    a=p.parse_args()
    db=a.db.resolve(strict=True)
    if a.worker:
        print(json.dumps(run_case(db,json.loads(a.worker),a.repeat),allow_nan=False))
        return 0
    if not a.output:p.error("--output required")
    if a.output.exists():raise FileExistsError(a.output)
    if a.output.resolve()==db:raise ValueError("Output overlaps database")
    before=evidence(db)
    rows=matrix(a.suite,a.min_rate,a.max_rate)
    reports=[]
    for i,(name,options) in enumerate(rows,1):
        print(f"[{i}/{len(rows)}] {name}",flush=True)
        try:
            proc=subprocess.run([sys.executable,"-m","scripts.desktop_recommendation_benchmark",
                "--db",str(db),"--repeat",str(a.repeat),"--worker",json.dumps(options)],
                capture_output=True,text=True,encoding="utf-8",timeout=900,check=True)
            result=json.loads(proc.stdout.strip().splitlines()[-1])
        except (OSError,ValueError,IndexError,subprocess.SubprocessError) as exc:
            result={"status":"worker_failed","error":str(exc)}
        reports.append(dict(name=name,options=options,**result))
        print(f"  {result['status']} first={result.get('first_seconds')} repeat={result.get('repeat_median_seconds')}",flush=True)
    after=evidence(db)
    passed=before==after and all(r["status"] in ("ok","empty_result") for r in reports)
    report={"kind":"desktop_recommendation_latency_v1","passed":passed,"suite":a.suite,
        "evidence_before":before,"evidence_after":after,"evidence_unchanged":before==after,
        "scope":"Desktop Python dispatch wall time; excludes frontend IPC/rendering. Fresh process per case, persistent engine cache retained and affected by run order. Empty results are not model validation; bounded flags are not proof of timeout.",
        "repeat":a.repeat,"cases":reports}
    write_new(a.output,json.dumps(report,indent=2,allow_nan=False).encode())
    return 0 if passed else 1


if __name__=="__main__":raise SystemExit(main())
