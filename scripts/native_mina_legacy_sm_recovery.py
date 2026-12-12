"""6O.8.4e: calculate candidate MSD for legacy SM without changing the library."""
import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time

from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_charts import local_simfile,LibraryResolver
from tracker.charts import build_index,normalize as select_variant
from tracker.chart_variant import variant_key
from . import native_mina_library as lib
from .native_mina_desktop_gain import installed_token
from .native_mina_export import write_new
from .native_mina_service import NativeMinaService
from .native_mina_legacy_sm import recover_sm
from . import native_mina_legacy_overlay as overlay

def audit(db,*,admit=False):
    started=time.monotonic();output=[];counts=Counter();accepted={}
    with exclusive(update_lock(db)):
        config,root,engine,sha=lib.config_root(db)
        token=installed_token(root);ns=lib.namespace(root,sha)
        rows=lib.legacy.inventory(root)
        if len(rows)>lib.MAX_CHARTS:raise ValueError("Inventory exceeds audit bound")
        with closing(lib.open_db(lib.db_path(db,root,config))) as conn:
            conn.execute("BEGIN");issues=lib.load_issues(conn,ns)
        resolver=LibraryResolver(root);index=build_index(root)
        with NativeMinaService(db,dict(config,mina527_cache=False),engine=engine,timeout=30) as service:
            for cid,item in sorted(rows.items()):
                issue=issues.get(cid)
                if not issue or issue[0]!=lib.identity(item) or "utf-8" not in issue[2].lower():continue
                rel,raw,key,name,desc=item
                entry={"chart_id":cid,"chart_key":key,"format":Path(rel).suffix.lower()}
                output.append(entry)
                try:
                    source=local_simfile(root,rel)
                    if source is None:raise ValueError("Source unavailable")
                    tokens,proof,hashes=lib.source_snapshot(root,source,strict=True)
                    matches=list(dict.fromkeys(e for e in index.get(key,[]) if not e.index_error and e.stepstype.casefold()=="dance-single"
                        and e.chart_name==(name or "") and e.description==(desc or "") and resolver.source(e.path)==source))
                    if len(matches)!=1:raise ValueError("Chart source/variant unresolved")
                    variant=select_variant(matches[0])
                    source_sha=hashes[str(source)]
                    if variant["file_sha256"]!=source_sha:raise ValueError("Variant source changed")
                    n=recover_sm(source,variant["chart_index"])
                    if lib.source_snapshot(root,source,strict=True)[:2]!=(tokens,proof):raise ValueError("Source changed during normalization")
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,NotImplementedError) as exc:
                    entry.update(status="blocked",reason=str(exc).replace(str(root),"<Etterna>")[:250]);counts["blocked"]+=1;continue
                result=service.calculate_rows(n,[{"command":"msd","rates":lib.GRID}])
                if lib.source_snapshot(root,source,strict=True)[:2]!=(tokens,proof):raise ValueError("Source changed during calculation")
                grid=lib.grid_payload(result,raw)
                entry.update(status=grid["comparison"],variant_key=variant_key(source_sha,variant["chart_index"]),
                    source_digest=proof,rows_sha256=grid["rows_sha256"],row_count=grid["row_count"],max_abs_error=grid["max_abs_error"])
                counts[entry["status"]]+=1
                if grid["comparison"]=="exact_cache_match":
                    accepted[cid]=dict(grid,inventory_identity=lib.identity(item),stat_digest=tokens,
                        source_digest=proof,source_sha256=source_sha,variant_key=entry["variant_key"],
                        timing=lib.TIMING,policy=overlay.EVIDENCE,source_evidence=overlay.EVIDENCE,
                        engine_sha256=sha,cache_origin_proven=False)
        if token!=installed_token(root) or ns!=lib.namespace(root,sha):raise ValueError("Inventory or policy changed")
        admitted=0
        if admit:
            for cid,v in accepted.items():
                item=rows[cid];source=local_simfile(root,item[0])
                if source is None or not lib.valid_result(root,source,item,v,strict=True):
                    raise ValueError("Legacy source changed before admission")
            admitted=overlay.publish(db,root,config,sha,accepted)
    return {"kind":"native527_legacy_sm_recovery_v1","passed":True,"production_rating_changed":False,
            "library_cache_changed":False,"legacy_overlay_changed":admit,"legacy_overlay_records":admitted,"engine_cache_changed":False,"live_parity_proven":False,
            "engine_sha256":sha,"namespace":ns,"selected":len(output),"summary":dict(counts),"rows":output,
            "elapsed_seconds":time.monotonic()-started}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True);p.add_argument("--output",type=Path,required=True)
    p.add_argument("--admit",action="store_true",help="Publish exact candidates to isolated experimental overlay")
    a=p.parse_args()
    try:
        if a.output.exists():raise ValueError("Output already exists")
        report=audit(a.db,admit=a.admit)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,sqlite3.Error,NotImplementedError) as exc:
        report={"kind":"native527_legacy_sm_recovery_v1","passed":False,"reason":str(exc)}
    write_new(a.output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in report.items() if k!="rows"},indent=2))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
