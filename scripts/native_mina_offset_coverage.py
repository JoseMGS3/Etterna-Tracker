"""Read-only coverage audit for future offset-aware accuracy models."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import mean,median,pstdev
from types import SimpleNamespace
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_judgments import parse_v2,wife3
from tracker.replay_audit import read_text,parse_input
from tracker.incremental_store import file_hash
from .native_mina_desktop_gain import prepare_baseline,installed_token,metadata
from .native_mina_library import config_root
from .native_mina_export import write_new

def summarize_offsets(events):
    offsets=[e[1] for e in events if e[1] is not None and e[3]<5]
    if len(offsets)<30:raise ValueError("Fewer than 30 recorded non-miss offsets")
    center=median(offsets)
    return {"hits":len(offsets),"mean_ms":mean(offsets),"median_ms":center,"sd_ms":pstdev(offsets),
            "median_absolute_deviation_ms":median(abs(x-center) for x in offsets)}

def centered_wife3(events):
    # Descriptive J4 sensitivity only: retain misses, mines and hold-drop penalties.
    # Not an exact reproduction of the original score and not an attainable PB.
    heads=[e for e in events if e[3]<=5]
    if not heads:raise ValueError("No judged heads")
    center=summarize_offsets(events)["median_ms"]
    original=sum(e[4] for e in events)
    shifted=sum(wife3(e[1]-center) if e[1] is not None and e[3]<5 else e[4] for e in events)
    return {"recorded_curve_fraction":original/(2*len(heads)),
            "centered_curve_fraction":shifted/(2*len(heads)),
            "delta_fraction":(shifted-original)/(2*len(heads))}

def safe_path(root,folder,key):
    if not key or key in (".","..") or Path(key).name!=key or "/" in key or "\\" in key:raise ValueError("Invalid ScoreKey")
    base=(root/"Save"/folder).resolve()
    p=(base/key).resolve()
    if not base.is_relative_to(root/"Save") or p.parent!=base:raise ValueError("Replay outside Save")
    return p

def input_offsets(root,s):
    identity=SimpleNamespace(score_key=s["score_key"],chart_key=s["chart_key"],rate=s["rate"])
    values=[];errors=[]
    for suffix,compressed in (("z",True),("",False)):
        p=safe_path(root,"InputData",s["score_key"]+suffix)
        if not p.is_file():continue
        try:
            before=file_hash(p);raw=read_text(p,compressed=compressed);parse_input(raw,identity)
            h=raw.splitlines()[0].split()
            if file_hash(p)!=before:raise ValueError("InputData changed")
            values.append({"song_offset_raw":float(h[3]),"global_offset_raw":float(h[4]),"sha256":before})
        except (OSError,EOFError,ValueError,OverflowError) as exc:errors.append(str(exc))
    if not values:return {"status":"unavailable","errors":errors}
    if any((v["song_offset_raw"],v["global_offset_raw"])!=(values[0]["song_offset_raw"],values[0]["global_offset_raw"]) for v in values):
        return {"status":"conflicting_headers"}
    return {"status":"verified_header",**values[0],"visual_delay":None}

def audit(dbpath,limit):
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=config_root(dbpath)
        token=installed_token(root);scores,prepared,proof,path,token=prepare_baseline(db,root,config,native=cache_metadata(root),inventory_token=token)
        eligible={s["score_key"]:s for s in scores if s["valid"] and not s["failed"] and s["no_cc"] and s["calc_version"]==527}
        rows=[];counts=Counter()
        for key,payload in db.execute("SELECT score_key,payload FROM plays ORDER BY score_key"):
            if key not in eligible:continue
            if limit and len(rows)>=limit:break
            s=eligible[key];play=json.loads(payload);native=play.get("native_judgments")
            row={"score_key":key,"chart_key":s["chart_key"],"rate":s["rate"],"accuracy":s["goal"],"date_time":play.get("date_time"),
                 "input_offsets":input_offsets(root,s),"visual_delay":None}
            counts["input_"+row["input_offsets"]["status"]]+=1
            try:
                p=safe_path(root,"ReplaysV2",key);before=file_hash(p)
                events,judgments,drops,mines=parse_v2(read_text(p))
                if file_hash(p)!=before:raise ValueError("Replay changed")
                if not native:raise ValueError("Published native judgment totals unavailable")
                expected=native["normalized"]
                if native["judge_scale"]==1 and any(x is None for x in expected):expected=native["counts"]
                holds=(native["let_go"],native["hold_missed"])
                if judgments!=expected or any(x is None for x in holds) or drops!=sum(holds) or mines!=native["mines"]:raise ValueError("Replay totals differ")
                row.update(status="complete_recorded_totals",offsets=summarize_offsets(events),replay_sha256=before)
                if native.get("wife_version")==3 and native.get("judge_scale")==1:
                    row["wife3_sensitivity"]=centered_wife3(events)
            except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as exc:row.update(status="unavailable",reason=str(exc)[:200])
            counts[row["status"]]+=1
            rows.append(row)
        if installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"]:raise ValueError("Profile or inventory changed")
    return {"kind":"native527_offset_coverage_v1","passed":bool(rows),"production_rating_changed":False,
            "model_changed":False,"profile_sha256":proof["profile_sha256"],"eligible":len(eligible),
            "sampled":len(rows),"counts":dict(counts),"visual_delay_historical_available":False,
            "rows":rows}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True);p.add_argument("--output",type=Path,required=True)
    p.add_argument("--limit",type=int,default=0,help="0 examines all eligible published scores")
    a=p.parse_args()
    if a.limit<0:p.error("Invalid limit")
    if a.output.exists():raise FileExistsError(a.output)
    try:report=audit(a.db,a.limit)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:
        report={"kind":"native527_offset_coverage_v1","passed":False,"reason":str(exc),"model_changed":False}
    write_new(a.output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in report.items() if k!="rows"},indent=2))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
