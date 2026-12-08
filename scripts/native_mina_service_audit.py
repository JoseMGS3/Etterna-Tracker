"""Revalidate the integrated 6O.8 service against the frozen 6O.4 matrix.
Run as python -m scripts.native_mina_service_audit. No new game export.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sqlite3
import time

from .native_mina_service import NativeMinaService,MAX_COMMANDS
from .native_mina_matrix import run as matrix_run
from .native_mina_export import digest,write_new
from tracker.desktop_runtime import settings,exclusive,update_lock

def request_adapter(service,stats):
    def run(engine,commands):
        if Path(engine).resolve()!=service.engine or not commands or commands[0]!={"command":"info"}:
            raise ValueError("Matrix requested unexpected engine")
        info=None;answers=[]
        for start in range(1,len(commands),MAX_COMMANDS):
            part=commands[start:start+MAX_COMMANDS]
            if any(c["rows"]!=part[0]["rows"] for c in part):raise ValueError("Mixed native row inputs")
            result=service.calculate_rows(part[0]["rows"],[{k:v for k,v in c.items() if k!="rows"} for c in part])
            if info is not None and info!=result["info"]:raise ValueError("Engine info changed")
            info=result["info"];answers.extend(result["results"])
            stats.update(result["cache"] or {"requests":len(part)})
        if info is None:raise ValueError("Empty matrix request")
        return [info]+answers
    return run

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("db","folder","reference","output-folder"):p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args();c=settings(a.db)
    old=json.loads(a.reference.read_text(encoding="utf-8"))
    if old.get("kind")!="native_mina_6o4_matrix" or old.get("reproduction_acceptance",{}).get("passed") is not True:
        raise ValueError("Expected accepted reference matrix")
    a.output_folder.mkdir(parents=True,exist_ok=False)
    report={"kind":"native_mina_6o8_service_audit","reference_sha256":digest(a.reference.read_bytes()),
            "production_enabled":False,"passed":False}
    stats=Counter();start=time.perf_counter()
    try:
        with exclusive(update_lock(a.db)):
            with NativeMinaService(a.db,c) as service:
                report["engine_sha256"]=service.sha
                if service.sha!=old["engine_sha256"]:raise ValueError("Engine differs from accepted matrix")
                result=a.output_folder/"matrix.json"
                matrix_run(a.folder,service.engine,result,diagnose_msd=True,request_fn=request_adapter(service,stats),batch=True)
                new=json.loads(result.read_text(encoding="utf-8"))
                report.update(exact_reference=new==old,ssr_exact=new.get("ssr_exact"),
                              reproduction_acceptance=new.get("reproduction_acceptance"))
                report["passed"]=new==old
    except (OSError,ValueError,KeyError,TypeError,RuntimeError,ArithmeticError,NotImplementedError,sqlite3.Error) as exc:
        report["reason"]=str(exc)
    report["cache"]=dict(stats);report["wall_seconds"]=time.perf_counter()-start
    write_new(a.output_folder/"service-audit.json",json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps(report,indent=2))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
