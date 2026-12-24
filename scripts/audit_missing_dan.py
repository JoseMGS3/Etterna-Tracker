"""Read-only audit of published scores without Dan simulation judgments."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sqlite3
from contextlib import closing

def audit(db, examples=15):
    counts=Counter();statuses=Counter();reasons=Counter();rows=[]
    with closing(sqlite3.connect(Path(db).resolve(strict=True).as_uri()+"?mode=ro",uri=True)) as conn:
        conn.execute("PRAGMA query_only=ON")
        for (payload,) in conn.execute("SELECT payload FROM plays"):
            p=json.loads(payload);counts["total"]+=1
            if any((p.get("side_judgments") or {}).get(side) for side in ("rc","ln")):
                counts["published_simulation"]+=1
                if p.get("rc") is None and p.get("ln") is None:counts["simulated_without_credit"]+=1
                continue
            counts["without_published_simulation"]+=1
            statuses[p.get("status") or "unknown"]+=1
            why=list(dict.fromkeys(p.get("unrated_reasons") or [p.get("reason") or p.get("status") or "unknown"]))
            reasons.update(why)
            if len(rows)<examples:
                rows.append({k:p.get(k) for k in ("title","rate","score_key","wife","status","category","od","variant_key","date_time")} | {"reasons":why})
    return {"counts":dict(counts),"statuses":dict(statuses),"reasons":dict(reasons.most_common()),"examples":rows,
            "note":"Published simulation only; reconstruction of an individual plot may fail separately."}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True);p.add_argument("--examples",type=int,default=15)
    a=p.parse_args()
    if a.examples<0:p.error("examples must be nonnegative")
    print(json.dumps(audit(a.db,a.examples),ensure_ascii=True,indent=2))

if __name__=="__main__":main()
