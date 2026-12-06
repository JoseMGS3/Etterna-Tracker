"""Read-only desktop query benchmark; no profile update, replay or artwork access."""
import argparse
import json
from pathlib import Path
import statistics
import sqlite3
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tracker.desktop_api import dispatch

def benchmark(db,samples):
    queries={
        "tracked":("plays",{"tab":"tracked","sort":"date","limit":30}),
        "top_ssr":("plays",{"tab":"top","sort":"ssr","limit":30}),
        "top_dan":("plays",{"tab":"top","sort":"dan","limit":30}),
        "rated":("plays",{"tab":"rated","skill":"Overall","sort":"ssr","limit":30}),
        "dan_rc":("plays",{"tab":"dan","side":"rc","sort":"dan","limit":30}),
        "dan_ln":("plays",{"tab":"dan","side":"ln","sort":"dan","limit":30}),
        "unrated":("plays",{"tab":"unrated","sort":"date","limit":30}),
        "charts":("charts",{"query":"","skill":"Overall","played":"all","sort":"msd","direction":"desc","limit":30,"offset":0}),
        "progression":("progression",{}),
        "clears":("clears",{}),
        "regular_rating":("regular_rating",{}),
    }
    result={}
    for name,(command,args) in queries.items():
        try:
            t=time.perf_counter();dispatch(db,command,args);first=(time.perf_counter()-t)*1000
            times=[]
            for _ in range(samples):
                t=time.perf_counter();dispatch(db,command,args);times.append((time.perf_counter()-t)*1000)
            times.sort()
            result[name]={"first_ms":round(first,3),"median_ms":round(statistics.median(times),3),
                          "p95_ms":round(times[max(0,(95*len(times)+99)//100-1)],3),"samples":samples}
        except (ValueError,OSError,KeyError,TypeError,sqlite3.Error) as exc:
            result[name]={"error":str(exc)}
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db",type=Path,default=Path(__file__).resolve().parents[1]/"pruebasgpt/cache/desktop-ui.db")
    parser.add_argument("--samples",type=int,default=15)
    args=parser.parse_args()
    if not 1<=args.samples<=100:parser.error("samples must be 1–100")
    if not args.db.is_file():parser.error("published desktop database not found")
    print(json.dumps(benchmark(args.db,args.samples),indent=2,ensure_ascii=False))

if __name__=="__main__":main()
