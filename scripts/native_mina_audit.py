"""Standalone experimental v527 diagnostic; no rating or cache writes.

Fixture format: {"cases":[{"id":"...", "rows":[[mask,seconds],...],
"rate":1.0,"goal":0.96,"expected_ssr":{"Overall":...,...}}]}.
Only fixtures with independently exported native rows support native parity.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import time

ROOT=Path(__file__).resolve().parents[1]
DEFAULT_ENGINE=ROOT/"native-engine"/"target"/"release"/("etterna-native-engine.exe" if os.name=="nt" else "etterna-native-engine")
SCHEMA="native-minacalc-527-row-v1"
SKILLS=("Overall","Stream","Jumpstream","Handstream","Stamina","JackSpeed","Chordjack","Technical")
REV="99a9d6a2995e57f9e134b2175aecc337fbb80efd"

def numbers(values):
    if not isinstance(values,dict) or set(values)!=set(SKILLS) or any(
        type(v) not in (float,int) or not math.isfinite(v) or v<0 for v in values.values()):
        raise ValueError("Invalid skillset vector")
    return values

def request(engine,commands,timeout=90):
    # Finite batches and subprocess timeout: no orphan persistent worker.
    raw="".join(json.dumps(c,separators=(",",":"),allow_nan=False)+"\n" for c in commands)
    result=subprocess.run([str(engine)],input=raw,text=True,encoding="utf-8",
                          capture_output=True,timeout=timeout,check=True)
    responses=[json.loads(line) for line in result.stdout.splitlines()]
    if len(responses)!=len(commands):raise ValueError("Incomplete engine response")
    return responses

def verify_info(info):
    if (info.get("schema")!=SCHEMA or info.get("calc_version")!=527 or info.get("binding_revision")!=REV
        or info.get("experimental") is not True or abs(info.get("ssr_goal_cap",0)-.965)>1e-6
        or abs(info.get("low_acc_cutoff",0)-.9)>1e-6 or info.get("ssr_rating_cap")!=40
        or abs(info.get("msd_goal",0)-.93)>1e-6 or info.get("grind_scaling") is not True):
        raise ValueError("Unexpected native engine identity or configuration")

def normalized_heads_to_rows(notes):
    """Diagnostic adapter only: integer-ms heads cannot recover native row IDs
    or sub-millisecond timing. Reject duplicated lanes rather than guess."""
    if not notes:raise ValueError("No notes")
    masks={}
    for col,head,tail in notes:
        if type(col) is not int or not 0<=col<4 or type(head) is not int or (
            tail is not None and (type(tail) is not int or tail<head)):
            raise ValueError("Invalid normalized note")
        mask=1<<col
        if masks.get(head,0)&mask:raise ValueError("Duplicate lane at rounded time")
        masks[head]=masks.get(head,0)|mask
    first=min(masks)
    return [[masks[t],(t-first)/1000] for t in sorted(masks)]

def smoke(engine):
    notes=[[1<<(i%4),i*.09] for i in range(1200)]
    ssr={"command":"ssr","rows":notes,"rate":1.,"goals":[.8,.9,.93,.965,.98,1.]}
    msd={"command":"msd","rows":notes,"rates":[.7,1.,1.05,2.]}
    info,a,b,bad,repeat=request(engine,[{"command":"info"},ssr,msd,{"command":"msd","rows":[[16,0]],"rates":[1.]},ssr])
    verify_info(info)
    for result,mode,length in ((a,"ssr",6),(b,"msd",4)):
        if result.get("schema")!=SCHEMA or result.get("calc_version")!=527 or result.get("mode")!=mode or len(result.get("rows",[]))!=length:
            raise ValueError("Invalid smoke result")
        for row in result["rows"]:numbers(row["values"])
    checks={"version":True,"positive_ssr":a["rows"][2]["values"]["Overall"]>0,
            "native_cap":a["rows"][3]["values"]==a["rows"][4]["values"]==a["rows"][5]["values"],
            "repeatable":a==repeat,"invalid_mask_rejected":"error" in bad,
            "msd_rate_response":b["rows"][-1]["values"]["Overall"]>b["rows"][0]["values"]["Overall"]}
    return {"kind":"synthetic_smoke","engine_info":info,"checks":checks,"passed":all(checks.values()),
            "ssr":a,"msd":b,"native_parity_proven":False}

def compare(expected,actual,tolerance):
    expected=numbers(expected);actual=numbers(actual)
    delta={s:actual[s]-expected[s] for s in SKILLS}
    return {"expected":expected,"actual":actual,"delta":delta,"max_abs_error":max(map(abs,delta.values())),
            "within_tolerance":all(abs(v)<=tolerance+1e-9 for v in delta.values())}

def audit(engine,cases,tolerance,kind):
    if not cases:raise ValueError("No comparable fixtures")
    rows=[];started=time.perf_counter()
    for start in range(0,len(cases),8):
        chunk=cases[start:start+8]
        commands=[{"command":"info"}]+[{"command":"ssr","rows":c["rows"],"rate":c["rate"],"goals":[c["goal"]]} for c in chunk]
        info,*answers=request(engine,commands);verify_info(info)
        for case,answer in zip(chunk,answers):
            base={k:case[k] for k in ("id","rate","goal")}
            if "error" in answer:rows.append(dict(base,error=answer["error"]));continue
            if answer.get("schema")!=SCHEMA or answer.get("calc_version")!=527 or answer.get("mode")!="ssr" or len(answer.get("rows",[]))!=1:
                raise ValueError("Unexpected fixture response")
            rows.append(dict(base,**compare(case["expected_ssr"],answer["rows"][0]["values"],tolerance)))
    comparable=[r for r in rows if "max_abs_error" in r]
    return {"kind":kind,"engine_info":info,"tolerance":tolerance,"attempted":len(rows),
            "comparable":len(comparable),"matches":sum(r["within_tolerance"] for r in comparable),
            "max_abs_error":max((r["max_abs_error"] for r in comparable),default=None),
            "elapsed_seconds":round(time.perf_counter()-started,3),"rows":rows,
            "passed":len(comparable)==len(rows) and all(r["within_tolerance"] for r in comparable),
            "native_parity_proven":False}

def desktop_cases(path,limit,*,formats=None):
    """Read published native inputs and exact linked source identity. This is
    an integer-ms diagnostic, NOT a complete Etterna-native row serializer."""
    import sys
    from collections import Counter
    sys.path.insert(0,str(ROOT))
    from tracker.desktop_api import readonly
    from tracker.desktop_contributions import gain_source_resolver
    from tracker.desktop_insights import clean_model_score
    from tracker.desktop_charts import score_source_sha
    cases=[];seen=set();skips=Counter()
    with readonly(path,check=True) as db:
        db.execute("BEGIN")
        profile=json.loads(db.execute("SELECT value FROM meta WHERE key='profile'").fetchone()[0])
        inputs=json.loads(db.execute("SELECT value FROM meta WHERE key='contribution_inputs'").fetchone()[0])
        native={x["score_key"]:x for x in inputs["native"]}
        resolve=gain_source_resolver(Path(profile["native_root"]))
        for payload,source,chart_payload in db.execute("SELECT p.payload,c.source,c.payload FROM plays p JOIN play_charts pc ON p.score_key=pc.score_key JOIN library c ON c.chart_id=pc.chart_id ORDER BY p.date_time DESC,p.score_key"):
            p=json.loads(payload);c=json.loads(chart_payload);s=native.get(p["score_key"])
            if formats is not None and Path(source or "").suffix.lower().lstrip(".") not in formats:continue
            if c["chart_key"] in seen:continue
            if not s or s.get("calc_version")!=527 or s.get("valid") is not True or s.get("no_chord_cohesion") is not True or not clean_model_score(p):
                skips["ineligible_score"]+=1;continue
            if p.get("status")!="simulated" or not score_source_sha(p) or not .7<=s["rate"]<=2 or not 0<s["ssr_norm_percent"]<=1:
                skips["unresolved_or_out_of_range"]+=1;continue
            try:
                item=resolve(c,source)
                if item is None or item[1]!=p["variant_key"]:raise ValueError("Exact variant differs")
                rows=normalized_heads_to_rows(item[0])
                values=numbers(s["stored_ssrs"])
            except (ValueError,OSError,KeyError,TypeError):skips["source_or_geometry"]+=1;continue
            seen.add(c["chart_key"])
            cases.append({"id":p["score_key"],"rate":s["rate"],"goal":s["ssr_norm_percent"],"rows":rows,"expected_ssr":values,
                          "chart_key":c["chart_key"],"source":source,"variant_key":item[1],"source_sha256":item[2]})
            if len(cases)>=limit:break
    return cases,dict(skips)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument("--smoke",action="store_true")
    group.add_argument("--fixtures",type=Path)
    group.add_argument("--desktop-db",type=Path)
    p.add_argument("--engine",type=Path,default=DEFAULT_ENGINE)
    p.add_argument("--limit",type=int,default=80)
    p.add_argument("--tolerance",type=float,default=.01)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if not 1<=a.limit<=500 or not math.isfinite(a.tolerance) or not 0<a.tolerance<=1:
        p.error("Invalid limit or tolerance")
    engine=a.engine.resolve(strict=True)
    output=a.output.resolve()
    if output.exists():p.error("Refusing to overwrite an existing report")
    if a.smoke:report=smoke(engine)
    elif a.fixtures:
        cases=json.loads(a.fixtures.read_text(encoding="utf-8"))["cases"][:a.limit]
        report=audit(engine,cases,a.tolerance,"provided_rows_fixture")
    else:
        cases,skips=desktop_cases(a.desktop_db,a.limit)
        report=audit(engine,cases,a.tolerance,"published_integer_ms_diagnostic")
        report["skips"]=skips
    report["engine_sha256"]=hashlib.sha256(engine.read_bytes()).hexdigest()
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open("x",encoding="utf-8") as handle:json.dump(report,handle,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in report.items() if k not in ("rows","ssr","msd")},indent=2))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
