"""R32B session-wide prospective evidence. No per-map start confirmation."""
import argparse,json
from collections import Counter
from pathlib import Path
from statistics import mean
from tracker.incremental_store import file_hash
from tracker.desktop_insights import timestamp
from . import native_mina_prospective_r30 as r30
from . import native_mina_playability_r31 as r31
from .native_mina_generalization_r32b import KIND,R32A_SHA,ARMS
from .native_mina_desktop_gain import read_baseline_scores
from .native_mina_rating import rate_key

def load(folder):
    p=folder/"frozen.json";h=file_hash(p)
    if (folder/"frozen.sha256").read_text(encoding="ascii").strip()!=h:raise ValueError("Frozen R32B manifest changed")
    m=json.loads(p.read_text(encoding="utf-8"));entries=m["entries"]
    if m["kind"]!=KIND or m["r32a_sha256"]!=R32A_SHA or not 1<=len(entries)<=12 or len({e["queue"]["family"] for e in entries})!=len(entries) or [e["index"] for e in entries]!=list(range(1,len(entries)+1)):
        raise ValueError("Invalid R32B manifest")
    return m,h

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def inventory(m):
    xml,_=read_baseline_scores(Path(m["profile_path"]));keys={s.score_key for s in xml}
    if len(keys)!=len(xml) or not set(m["prior_score_hashes"])<=keys:raise ValueError("Saved score inventory differs")
    return [s for s in xml if s.score_key not in m["prior_score_hashes"]]

def identity(s):
    return {"score_key":s.score_key,"chart_key":s.chart_key,"rate":rate_key(s.rate),
            "date_time":s.date_time,"wife":s.wife_score,"normalized":s.ssr_norm_percent,"grade":s.grade,
            "calc_version":s.calc_version,"valid":s.valid,"no_cc":s.no_chord_cohesion,"ssrs":s.stored_ssrs,"modifiers":s.modifiers}

def snapshot(new):
    return sorted((identity(s) for s in new),key=lambda v:v["score_key"])

def start_record(folder,m,h):
    path=Path(m["profile_path"])
    if file_hash(path)!=m["rating"]["profile_sha256"] or inventory(m):raise ValueError("Profile changed since freeze; do not start")
    r30.dump(folder/"session-start.json",{"manifest_sha256":h,"time":r30.now()})
    for e in m["entries"]:print(e["index"],e["queue"]["title"],e["queue"]["rate"],e["library_metadata"])
    print("Session started. Play once per listed chart/rate; log only unsaved attempts and skips.")

def session_start(folder,m,h):
    p=folder/"session-start.json";v=read(p)
    if v["manifest_sha256"]!=h or timestamp(v["time"]) is None or timestamp(v["time"])<timestamp(m["frozen_at"]):
        raise ValueError("Invalid session start")
    return v,file_hash(p)

def annotations(folder,m,h,s,sh):
    out={}
    for p in sorted(folder.glob("note-*.json")):
        v=read(p);i=v["index"]
        if type(i) is not int or not 1<=i<=len(m["entries"]) or p.name!=f"note-{i:03d}.json" or i in out or v["manifest_sha256"]!=h or v["start_sha256"]!=sh or v["status"] not in ("abandoned","failed","not_started") or timestamp(v["time"]) is None or timestamp(v["time"])<timestamp(s["time"]):
            raise ValueError("Invalid session annotation")
        out[i]=(v,file_hash(p))
    return out

def resolve_entries(m,new,s,z,notes):
    # In-memory adapter to the old audit interface, NOT a journal of actual
    # individual starts. All entries share the one observed session window.
    events=[];meta={}
    for e in m["entries"]:
        i=e["index"];c=e["queue"];matches=[t for t in new if t.chart_key==c["chart_key"] and rate_key(t.rate)==rate_key(c["rate"])]
        n=notes.get(i);note=n["note"] if n else "";source="unknown";status="unknown";active=False
        if len(matches)>1:source="multiple_saved_scores"
        elif matches:
            t=matches[0];dt=timestamp(t.date_time)
            if n is not None:source="annotation_saved_score_conflict"
            elif dt is None or not r30.second(s)<=dt<=r30.second(z):source="outside_session_window"
            else:
                status="failed" if t.grade.casefold().endswith("failed") else "completed"
                active=True;source="unique_saved_score"
        elif n is not None:
            status=n["status"];active=status!="not_started";source="manual_unsaved_annotation"
        if active:events.append({"index":i,"action":"start","time":s})
        events.append({"index":i,"action":"finish" if active else "skip","time":z,"status":status,"difficulty":"unknown","note":note})
        meta[i]={"source":source,"matching_score_keys":[t.score_key for t in matches],
                 "manual_annotation":n}
    return events,meta

def session_evidence(folder,m,h):
    s,sh=session_start(folder,m,h);p=folder/"session-end.json";z=read(p)
    notes=annotations(folder,m,h,s,sh)
    if z["manifest_sha256"]!=h or z["start_sha256"]!=sh or timestamp(z["time"]) is None or timestamp(z["time"])<timestamp(s["time"]) or z["notes_sha256"]!={str(i):v[1] for i,v in notes.items()}:
        raise ValueError("Session end binding differs")
    if any(timestamp(v[0]["time"])>timestamp(z["time"]) for v in notes.values()):raise ValueError("Annotation after session end")
    new=inventory(m)
    if snapshot(new)!=z["new_scores"]:raise ValueError("Saved new score identity changed after session end")
    events,meta=resolve_entries(m,new,s["time"],z["time"],{i:v[0] for i,v in notes.items()})
    jh=r30.digest(r30.encode({"start":sh,"end":file_hash(p),"notes":z["notes_sha256"],"events":events,"meta":meta}))
    return events,jh,meta

def record(a):
    m,h=load(a.folder)
    if a.cmd=="start":start_record(a.folder,m,h);return
    s,sh=session_start(a.folder,m,h)
    if (a.folder/"session-end.json").exists():raise ValueError("Session already closed")
    if a.cmd=="note":
        if not 1<=a.index<=len(m["entries"]):raise ValueError("Invalid queue index")
        r30.dump(a.folder/f"note-{a.index:03d}.json",{"index":a.index,"status":a.status,"note":a.note,
                      "time":r30.now(),"manifest_sha256":h,"start_sha256":sh})
        return
    t=r30.now();notes=annotations(a.folder,m,h,s,sh);new=inventory(m)
    r30.dump(a.folder/"session-end.json",{"manifest_sha256":h,"start_sha256":sh,"time":t,
             "notes_sha256":{str(i):v[1] for i,v in notes.items()},"new_scores":snapshot(new)})
    _,meta=resolve_entries(m,new,s["time"],t,{i:v[0] for i,v in notes.items()})
    print("Session evidence:",dict(Counter(v["source"] for v in meta.values())))

def audit(a):
    m,h=load(a.folder);_,jh,meta=session_evidence(a.folder,m,h)
    def journal(folder,m,h):
        events,jh,_=session_evidence(folder,m,h)
        return events,jh,None,len(m["entries"])
    def baseline(m,root,scores,old,changed,installed):
        return r31.frozen_recovery(m,root,scores,old,changed,installed,a.original_rating_folder)
    result=r30.audit(a,manifest_loader=load,baseline_resolver=baseline,journal_loader=journal)
    if result["journal_sha256"]!=jh:raise ValueError("Session changed before audit")
    for row in result["rows"]:
        v=meta[row["index"]];row["session_evidence"]=v
        if v["source"]=="multiple_saved_scores":row["status"]="ambiguous_multiple_saved_scores"
        elif v["source"]=="annotation_saved_score_conflict":row["status"]="annotation_saved_score_conflict"
        elif v["source"]=="outside_session_window":row["status"]="outside_session_window"
        elif v["source"]=="unknown":row["status"]="unknown_unlogged_attempt"
    started=[r for r in result["rows"] if r["outcome"] in ("completed","failed","abandoned")]
    evaluable=[r for r in started if r["status"]=="matched_completed" or (r["status"]=="no_saved_score" and r["outcome"] in ("failed","abandoned")) or (r["status"]=="saved_not_execution_validated" and r["outcome"]=="failed")]
    actual=[r.get("actual_marginal_gain",{"Overall":0.})["Overall"] for r in evaluable]
    result.update(kind=KIND,protocol="session_wide_saved_score_matching",counts=dict(Counter(r["status"] for r in result["rows"])),
        attempt_outcomes=dict(Counter(r["outcome"] for r in result["rows"])),started_n=len(started),
        protocol_clean_saved_inventory=False,
        paired_strategy_mae={a:mean(abs(r["queue"]["strategy_gain"][a]-y) for r,y in zip(evaluable,actual)) if actual else None for a in ARMS},
        paired_global_mae={a:mean(abs(r["queue"]["global_gain"][a]-y) for r,y in zip(evaluable,actual)) if actual else None for a in ARMS},
        attempt_gain_evaluable=len(evaluable),completion_metrics={"n":len(started),"observed":mean(r["outcome"]=="completed" for r in started) if started else None,
            "brier":{k:mean((r["queue"]["completion"][k]-(r["outcome"]=="completed"))**2 for r in started) if started else None for k in ("global_scenario","local_scenario")}},
        session_notes="A unique saved score within the session window is inferred completed/failed; no independent proof of first attempt or order. Unsaved attempts require manual notes. Unknown, conflicting and multiple-score cases excluded from completion/gain metrics. No per-map start timestamps fabricated or persisted.")
    result["strategy_outcomes"]={}
    for arm in ARMS:
        rs=[r for r in result["rows"] if r["queue"]["strategy"]==arm]
        es=[r for r in evaluable if r["queue"]["strategy"]==arm]
        result["strategy_outcomes"][arm]={"n":len(rs),"outcomes":dict(Counter(r["outcome"] for r in rs)),
            "gain_evaluable":len(es),"mean_observed_marginal_gain":mean(r.get("actual_marginal_gain",{"Overall":0.})["Overall"] for r in es) if es else None}
    result["saved_score_order"]=[r["index"] for r in sorted((r for r in result["rows"] if r["session_evidence"]["source"]=="unique_saved_score" and r.get("date_time")),key=lambda r:(timestamp(r["date_time"]),r["index"]))]
    result["ledger_sha256"]=r31.ledger_append(a.ledger,{"id":"r32b:"+h+":"+jh,"kind":"session_attempts","manifest_sha256":h,"journal_sha256":jh,
            "rows":[{k:r[k] for k in ("index","queue","outcome","status","session_evidence")} for r in result["rows"]]})
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="cmd",required=True)
    for cmd in ("start","note","end"):
        c=sub.add_parser(cmd);c.add_argument("--folder",type=Path,required=True)
        if cmd=="note":
            c.add_argument("--index",type=int,required=True);c.add_argument("--status",choices=("abandoned","failed","not_started"),required=True);c.add_argument("--note",default="")
    c=sub.add_parser("audit")
    for k in ("db","rating-folder","original-rating-folder","folder","ledger","output"):c.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if a.cmd!="audit":record(a);return 0
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a)
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError,RuntimeError,NotImplementedError) as e:r={"kind":KIND,"passed":False,"reason":str(e)}
    r30.dump(a.output,r);print("R32B session audit:",r["passed"]);return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
