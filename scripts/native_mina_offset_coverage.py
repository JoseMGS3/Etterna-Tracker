"""Read-only coverage audit for future offset-aware accuracy models."""
import argparse
from collections import Counter
import json
import struct
import zlib
from pathlib import Path
from statistics import mean,median,pstdev
from types import SimpleNamespace
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_judgments import parse_v2,wife3,native_summary,NAMES
from tracker.profile import read_profile
from tracker.replay_audit import read_text,parse_input
from tracker.incremental_store import file_hash
from .native_mina_desktop_gain import prepare_baseline,installed_token,metadata
from .native_mina_library import config_root
from .native_mina_export import write_new
from .native_mina_replay_evidence import rounding_evidence,mine_evidence,normalized_wife

UPSTREAM_REV="2d706147cc4bcf95a8ceb24dc4f4129be207f803"
def f32(value):
    return struct.unpack("<f",struct.pack("<f",value))[0]

def replay_counts_j4(text):
    # Match NormalizeJudgments Float32 multiplication. V2 serialization
    # rounds to six decimals; flag near-window ambiguity without tolerating it.
    counts=[0]*6
    boundary=0
    windows=(22.5,45.,90.,135.,180.)
    for line in text.splitlines():
        a=line.split()
        if a[0]=="H" or (len(a)==4 and int(a[3]) not in (1,2,5)):continue
        x=abs(f32(f32(float(a[1]))*1000.))
        j=next((i for i,w in enumerate(windows) if x<=w),5)
        counts[j]+=1
        if any(abs(x-w)<=.0006 for w in windows):boundary+=1
    return counts,boundary

def compare_totals(native,judgments,drops,mines,*,published=None,boundary=0):
    expected=native["normalized"]
    reference="TNSNormalized"
    if native["judge_scale"]==1 and any(x is None for x in expected):
        expected=native["counts"];reference="TapNoteScores_J4"
    holds=(native["let_go"],native["hold_missed"])
    missing=[reference+"."+k for k,v in zip(NAMES,expected) if v is None]
    missing += [k for k,v in zip(("LetGo","MissedHold","HitMine"),(*holds,native["mines"])) if v is None]
    delta=[None if v is None else n-v for n,v in zip(judgments,expected)]
    hold_delta=None if any(x is None for x in holds) else drops-sum(holds)
    mine_delta=None if native["mines"] is None else mines-native["mines"]
    reasons=[]
    if missing:reasons.append("missing_native_fields")
    if any(x not in (None,0) for x in delta):reasons.append("tap_counts_differ")
    if hold_delta not in (None,0):reasons.append("hold_counts_differ")
    if mine_delta not in (None,0):reasons.append("mine_counts_differ")
    return {"complete":not reasons,"reasons":reasons,"missing_fields":missing,
            "reference":reference,"judge_scale":native["judge_scale"],
            "saved_raw":native["counts"],"saved_normalized":native["normalized"],
            "reconstructed_j4":judgments,"tap_delta":delta,
            "saved_let_go":holds[0],"saved_missed_hold":holds[1],"recorded_hold_drops":drops,"hold_delta":hold_delta,
            "saved_mines":native["mines"],"recorded_mines":mines,"mine_delta":mine_delta,
            "near_j4_boundary":boundary,"published_hold_missed":published.get("hold_missed") if published else None}

def summarize_offsets(events):
    offsets=[e[1] for e in events if e[1] is not None and e[3]<5]
    if len(offsets)<30:raise ValueError("Fewer than 30 recorded non-miss offsets")
    center=median(offsets)
    lanes={}
    for lane in range(4):
        sample=[e[1] for e in events if e[2]==lane and e[1] is not None and e[3]<5]
        if sample:lanes[str(lane)]={"hits":len(sample),"median_ms":median(sample),"sd_ms":pstdev(sample)}
    return {"hits":len(offsets),"mean_ms":mean(offsets),"median_ms":center,"sd_ms":pstdev(offsets),
            "median_absolute_deviation_ms":median(abs(x-center) for x in offsets),
            "excluded_recorded_j4_miss_or_sentinel":sum(e[3]==5 for e in events),"by_lane":lanes}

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

def input_offsets(root,s,*,raw_inputs=None):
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
            if raw_inputs is not None:raw_inputs.append(raw)
        except (OSError,EOFError,ValueError,OverflowError,zlib.error) as exc:errors.append(str(exc))
    if raw_inputs is not None and errors:raw_inputs.clear()
    if not values:return {"status":"unavailable","errors":errors}
    if any((v["song_offset_raw"],v["global_offset_raw"])!=(values[0]["song_offset_raw"],values[0]["global_offset_raw"]) for v in values):
        return {"status":"conflicting_headers"}
    return {"status":"verified_header",**values[0],"global_offset_unit":"seconds","global_offset_scope":"preference_at_inputdata_write","song_offset_scope":"replay_song_timing_offset","visual_delay":None}

def audit(dbpath,limit,*,reconcile=False):
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=config_root(dbpath)
        token=installed_token(root);scores,prepared,proof,path,token=prepare_baseline(db,root,config,native=cache_metadata(root),inventory_token=token)
        eligible={s["score_key"]:s for s in scores if s["valid"] and not s["failed"] and s["no_cc"] and s["calc_version"]==527}
        # Re-read the hash-bound XML; older publications need not be rebuilt.
        xml_scores,issues=read_profile(path)
        xml_by_key={s.score_key:s for s in xml_scores}
        rows=[];counts=Counter();mismatches=Counter()
        for key,payload in db.execute("SELECT score_key,payload FROM plays ORDER BY score_key"):
            if key not in eligible:continue
            if limit and len(rows)>=limit:break
            s=eligible[key];play=json.loads(payload);published=play.get("native_judgments")
            row={"score_key":key,"chart_key":s["chart_key"],"rate":s["rate"],"accuracy":s["goal"],"date_time":play.get("date_time"),
                 "input_offsets":input_offsets(root,s),"visual_delay":None}
            counts["input_"+row["input_offsets"]["status"]]+=1
            try:
                p=safe_path(root,"ReplaysV2",key);before=file_hash(p)
                raw=read_text(p);events,_,drops,mines=parse_v2(raw)
                judgments,boundary=replay_counts_j4(raw)
                if file_hash(p)!=before:raise ValueError("Replay changed")
                score=xml_by_key.get(key)
                if score is None or score.chart_key!=s["chart_key"] or f32(score.rate)!=f32(s["rate"]) or score.date_time!=play.get("date_time"):
                    raise ValueError("XML score identity differs from published score")
                native=native_summary(score)
                comparison=compare_totals(native,judgments,drops,mines,published=published,boundary=boundary)
                row["judgment_comparison"]=comparison
                for reason in comparison["reasons"]:mismatches[reason]+=1
                status="complete_recorded_totals"
                if not comparison["complete"]:
                    reasons=set(comparison["reasons"]);proofs={}
                    if reconcile and reasons=={"tap_counts_differ"}:
                        expected=native["normalized"] if comparison["reference"]=="TNSNormalized" else native["counts"]
                        proofs["rounding"]=rounding_evidence(raw,expected)
                    elif reconcile and reasons=={"mine_counts_differ"}:
                        inputs=[];header=input_offsets(root,s,raw_inputs=inputs)
                        if header==row["input_offsets"] and header["status"]=="verified_header":
                            proofs["mines"]=mine_evidence(raw,inputs,native["mines"])
                    row["reconciliation"]=proofs
                    if not proofs or not all(v["compatible"] for v in proofs.values()):
                        raise ValueError("Replay totals differ: "+", ".join(comparison["reasons"]))
                    status="compatible_recorded_totals"
                row.update(status=status,offsets=summarize_offsets(events),replay_sha256=before)
                if reconcile and native.get("wife_version")==3:
                    expected=native["normalized"] if comparison["reference"]=="TNSNormalized" else native["counts"]
                    try:row["wife3_j4"]=normalized_wife(raw,sum(expected),native["let_go"]+native["hold_missed"],native["mines"],s["goal"],row["offsets"]["median_ms"])
                    except (ValueError,TypeError,ArithmeticError) as exc:row["wife3_j4_unavailable"]=str(exc)[:200]
                elif native.get("wife_version")==3 and native.get("judge_scale")==1:
                    row["wife3_sensitivity"]=centered_wife3(events)
            except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as exc:row.update(status="unavailable",reason=str(exc)[:200])
            counts[row["status"]]+=1
            rows.append(row)
        if installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"]:raise ValueError("Profile or inventory changed")
    return {"kind":"native527_offset_coverage_v3" if reconcile else "native527_offset_coverage_v2","passed":bool(rows),"usable_offset_statistics":counts["complete_recorded_totals"],
            "compatible_offset_statistics":counts["compatible_recorded_totals"],"reconciled_policy":"separate_from_exact_training_evidence" if reconcile else None,
            "statistics_available":bool(counts["complete_recorded_totals"]),"mismatch_counts":dict(mismatches),
            "upstream_revision":UPSTREAM_REV,"xml_recovery_warnings":issues,"production_rating_changed":False,
            "model_changed":False,"profile_sha256":proof["profile_sha256"],"eligible":len(eligible),
            "sampled":len(rows),"counts":dict(counts),"visual_delay_historical_available":False,
            "rows":rows}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True);p.add_argument("--output",type=Path,required=True)
    p.add_argument("--limit",type=int,default=0,help="0 examines all eligible published scores")
    p.add_argument("--reconcile",action="store_true",help="Report compatible rounding/mines and experimental normalized Wife3 separately")
    a=p.parse_args()
    if a.limit<0:p.error("Invalid limit")
    if a.output.exists():raise FileExistsError(a.output)
    try:report=audit(a.db,a.limit,reconcile=a.reconcile)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:
        report={"kind":"native527_offset_coverage_v3" if a.reconcile else "native527_offset_coverage_v2","passed":False,"reason":str(exc),"model_changed":False}
    write_new(a.output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in report.items() if k!="rows"},indent=2))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
