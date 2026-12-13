"""6O.8.4e: read-only diagnosis of legacy simfile encoding failures.

Candidate decodings are evidence only. Never replace source bytes or choose a
decoder based on MSD agreement. Keep the current normalizer namespace intact.
"""
import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time

from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_charts import local_simfile
from . import native_mina_library as lib
from .native_mina_desktop_gain import installed_token
from .native_mina_export import write_new,digest


def inspect_bytes(raw):
    try:
        raw.decode("utf-8-sig")
        return {"status":"utf8","sha256":digest(raw)}
    except UnicodeDecodeError as exc:
        first=exc.start
    bom=next((name for marker,name in ((b"\xff\xfe\x00\x00","utf-32-le"),(b"\x00\x00\xfe\xff","utf-32-be"),
              (b"\xff\xfe","utf-16-le"),(b"\xfe\xff","utf-16-be")) if raw.startswith(marker)),None)
    candidates=[]
    for encoding in ("cp1252","cp932","cp949","gb18030","latin-1"):
        try:
            text=raw.decode(encoding)
            if text.encode(encoding)==raw:candidates.append(encoding)
        except UnicodeError:pass
    # Surrogateescape is reversible; identify regions requiring a loader
    # decision without printing potentially private titles or file content.
    text=raw.decode("utf-8",errors="surrogateescape")
    bad=sum(0xdc80<=ord(c)<=0xdcff for c in text)
    return {"status":"invalid_utf8","sha256":digest(raw),"first_invalid_offset":first,
            "invalid_bytes":bad,"bom":bom,"nul_bytes":raw.count(b"\x00"),
            "roundtrip_candidates":candidates,"encoding_proven":False}


def audit(db):
    start=time.monotonic();details=[];counts=Counter();files={}
    with exclusive(update_lock(db)):
        config,root,engine,sha=lib.config_root(db)
        token=installed_token(root);ns=lib.namespace(root,sha)
        rows=lib.legacy.inventory(root)
        if len(rows)>lib.MAX_CHARTS:raise ValueError("Inventory exceeds audit bound")
        path=lib.db_path(db,root,config)
        with closing(lib.open_db(path)) as conn:
            conn.execute("BEGIN");issues=lib.load_issues(conn,ns)
        if not issues:raise ValueError("No current failure records")
        for cid,item in sorted(rows.items()):
            issue=issues.get(cid)
            if not issue or issue[0]!=lib.identity(item) or "utf-8" not in issue[2].lower():continue
            entry={"chart_id":cid,"chart_key":item[2],"format":Path(item[0]).suffix.lower(),"files":[]}
            details.append(entry)
            try:
                source=local_simfile(root,item[0])
                if source is None:raise ValueError("Source unavailable")
                tokens,proof,hashes=lib.source_snapshot(root,source,strict=True)
                for name,expected in sorted(hashes.items()):
                    p=Path(name)
                    if p!=source and p.suffix.lower()!=".osu":continue
                    if expected not in files:
                        raw=p.read_bytes()
                        if digest(raw)!=expected:raise ValueError("Source changed during encoding audit")
                        files[expected]=inspect_bytes(raw)
                    evidence=files[expected]
                    entry["files"].append(dict(evidence,role="source" if p==source else "sibling"))
                if lib.source_snapshot(root,source,strict=True)[:2]!=(tokens,proof):raise ValueError("Source changed during audit")
                invalid=[f for f in entry["files"] if f["status"]=="invalid_utf8"]
                status="source_invalid" if any(f["role"]=="source" for f in invalid) else "sibling_invalid" if invalid else "no_invalid_bytes_found"
                entry["status"]=status;counts[status]+=1
            except (OSError,ValueError,NotImplementedError) as exc:
                entry["status"]="unresolved";entry["reason"]=str(exc).replace(str(root),"<Etterna>")[:250];counts["unresolved"]+=1
        if token!=installed_token(root) or ns!=lib.namespace(root,sha):raise ValueError("Inventory or policy changed")
    return {"kind":"native527_encoding_probe_v1","passed":True,"read_only":True,
            "production_rating_changed":False,"library_cache_changed":False,"engine_cache_changed":False,
            "engine_sha256":sha,"namespace":ns,"selected":len(details),"summary":dict(counts),
            "unique_file_contents":len(files),"rows":details,"elapsed_seconds":time.monotonic()-start}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True);p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    try:report=audit(a.db)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,sqlite3.Error,NotImplementedError) as exc:
        report={"kind":"native527_encoding_probe_v1","passed":False,"reason":str(exc)}
    write_new(a.output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in report.items() if k!="rows"},indent=2))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
