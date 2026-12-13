"""Read-only triage of existing native527 library grids and stored failures.

No engine calculations, no cache repairs or namespace changes. Report current
metadata-validated coverage; historical status.json counts may differ.
"""
import argparse
from collections import Counter,defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time

from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_charts import local_simfile
from . import native_mina_library as lib
from .native_mina_desktop_gain import installed_token
from .native_mina_export import write_new,f32
from .native_mina_audit import SKILLS,numbers

def error_bucket(v):
    if v==0:return "zero"
    if v<=.001:return "up_to_0.001"
    if v<=.01:return "up_to_0.01"
    if v<=.1:return "up_to_0.1"
    if v<=1:return "up_to_1"
    return "over_1"

def compare_grid(item,payload):
    reference=lib.parse_msd_grid(item[1])
    if reference is None:return {"reference":False}
    grid=payload["grid"];full=payload["full_grid"]
    if len(grid)!=len(lib.GRID) or len(full)!=len(lib.GRID):
        raise ValueError("Invalid stored grid length")
    errors={k:0. for k in SKILLS};affected=0;full_exact=True
    for q,raw,ref in zip(grid,full,reference):
        numbers(q);numbers(raw)
        for k,v in zip(SKILLS,ref):
            expected=f32(v);delta=abs(q[k]-expected)
            errors[k]=max(errors[k],delta)
            affected+=int(delta!=0)
            full_exact=full_exact and raw[k]==expected
    return {"reference":True,"max_abs_error":max(errors.values()),"axis_max_abs_error":errors,
            "different_components":affected,"full_precision_exact":full_exact}

def classify(root,rows,results,issues):
    keys=Counter(item[2] for item in rows.values())
    counts=Counter();formats=defaultdict(Counter);failure_reasons=Counter()
    exclusions=Counter();buckets=Counter();axes=Counter();details=[]
    for cid,item in sorted(rows.items()):
        rel,_,key,_,_=item
        fmt=Path(rel).suffix.lower().lstrip(".") or "unknown"
        v=results.get(cid);issue=issues.get(cid)
        record={"chart_id":cid,"chart_key":key,"format":fmt}
        if v:
            # Mirror current_grids order and keep duplicate exclusions distinct
            # from stale/unavailable sources, even when both apply.
            path=local_simfile(root,rel)
            current=bool(path and lib.valid_result(root,path,item,v))
            comparison=v["comparison"]
            if comparison not in ("exact_cache_match","differs_from_cache","missing_reference"):
                raise ValueError("Unknown saved comparison")
            counts["stored_"+comparison]+=1
            if not current:counts["stale_grid"]+=1
            if comparison=="exact_cache_match":
                if keys[key]!=1:reason="duplicate_chart_key"
                elif not path:reason="source_unavailable"
                elif not current:reason="source_or_inventory_stale"
                else:reason="admitted"
            else:reason=comparison
            exclusions[reason]+=1;formats[fmt][reason]+=1
            if reason!="admitted":
                record.update(reason=reason,stored_comparison=comparison,source_current=current,
                              chart_key_occurrences=keys[key])
                if comparison=="differs_from_cache" and current:
                    stats=compare_grid(item,v)
                    record.update(stats)
                    if stats["reference"]:
                        buckets[error_bucket(stats["max_abs_error"])]+=1
                        axes.update(k for k,err in stats["axis_max_abs_error"].items() if err>0)
                details.append(record)
        else:
            if issue and issue[0]==lib.identity(item):
                # Do not disclose absolute installation paths in diagnostics.
                reason=str(issue[2]).replace(str(root),"<Etterna>").replace(str(root).replace("\\","/"),"<Etterna>")
                counts["recorded_failure"]+=1
                failure_reasons[reason]+=1
                category="recorded_failure"
                record.update(issue_state=issue[1],issue_reason=reason)
            else:
                category="stale_issue" if issue else "not_analyzed"
            exclusions[category]+=1;formats[fmt][category]+=1
            record["reason"]=category;details.append(record)
    return {"inventory":len(rows),"stored_counts":dict(counts),
            "gain_admission":dict(exclusions),"by_format":{k:dict(v) for k,v in formats.items()},
            "failure_reasons":dict(failure_reasons),"mismatch_error_buckets":dict(buckets),
            "mismatch_affected_axes":dict(axes),"problem_charts":details,
            "orphan_results":len(set(results)-set(rows)),"orphan_issues":len(set(issues)-set(rows))}

def audit(db):
    start=time.monotonic()
    with exclusive(update_lock(db)):
        config,root,engine,sha=lib.config_root(db)
        token=installed_token(root);ns=lib.namespace(root,sha)
        rows=lib.legacy.inventory(root)
        if len(rows)>lib.MAX_CHARTS:raise ValueError("Inventory exceeds audit bound")
        path=lib.db_path(db,root,config)
        if not path.is_file():raise ValueError("Existing native library cache required")
        with closing(lib.open_db(path)) as conn:
            conn.execute("BEGIN")
            results=lib.load(conn,ns);issues=lib.load_issues(conn,ns)
            if not results and not issues:raise ValueError("No records in current namespace; do not rebuild before investigating")
            report=classify(root,rows,results,issues)
        if token!=installed_token(root) or ns!=lib.namespace(root,sha):
            raise ValueError("Native inventory or code changed during audit")
    return dict(report,kind="native527_library_triage_v1",passed=True,read_only=True,
                engine_sha256=sha,namespace=ns,source_validation="metadata_not_full_hash",
                elapsed_seconds=time.monotonic()-start,production_rating_changed=False)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True);p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    try:report=audit(a.db)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,sqlite3.Error) as exc:
        report={"kind":"native527_library_triage_v1","passed":False,"reason":str(exc)}
    write_new(a.output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in report.items() if k!="problem_charts"},indent=2))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
