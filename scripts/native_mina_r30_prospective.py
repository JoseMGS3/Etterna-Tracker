"""R30: immutable R29 cohort, manual first-attempt ledger and post-session audit.

Local SHA-256 evidence is not an independent timestamp or automatic telemetry.
The audit never changes the profile, rating, caches, or production models.
"""
import argparse
from collections import Counter
from datetime import datetime
import json
import math
from pathlib import Path
from statistics import mean
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_insights import timestamp
from tracker.desktop_charts import LibraryResolver
from . import native_mina_live_geometry as live
from .native_mina_timing_provider import prepare as native_prepare
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from .native_mina_desktop_gain import (current_grids,grid_at,installed_token,metadata,
    read_baseline_scores,verify_primary_records,inventory_from_metadata)
from .native_mina_reconciled_baseline import reconcile
from .native_mina_gain_batch import prepare_group
from .native_mina_pattern_audit import raw_mapping,replay_features
from .native_mina_pattern_features import analyze
from .native_mina_prospective_gain import unchanged_prior
from .native_mina_low_counterfactual import compare
from .native_mina_prepared_rating import PreparedGain
from .native_mina_rating import rate_key,selection_variants
from .native_mina_probability_v2 import crps
from .native_mina_export import digest,write_new,SKILLS,f32

KIND="native527_r30_prospective_v1"
R29_SHA="90446d899ba7f34bd7a03defe66973efce15f069cb95d6fc75ffc3cd0f1c9b54"
ARMS=("msd_strain","calibrated","local_calibrated","supported")
STATUSES=("completed","failed","abandoned","skipped")
DIFFICULTIES=("easy","comfortable","challenging","very_difficult","far_above_skill","unknown")

def canonical(x):return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def read_bound(path,sha):
    raw=path.read_bytes()
    if digest(raw)!=sha.lower():raise ValueError("SHA-256 differs: "+str(path))
    return json.loads(raw)
def now():return datetime.now().isoformat(timespec="microseconds")
def cell(r):return r["chart_key"],rate_key(r["rate"])

def pareto_comparison(report):
    rs=[r for r in report["search"]["cohorts"]["library"]["rows"] if r.get("admitted")]
    def vector(r,mode):
        m=r["models"]["supported"];risk=r["additive"]["risk"] if mode=="additive" else r["risk"]["risk"]["local_strain"]
        return (r["gain"]["expected_gain"],m["robust_p90"],-m["error_radius"],-risk,-r["risk"]["unsupported_label_share"])
    def front(mode):
        vs=[vector(r,mode) for r in rs]
        return [r for i,r in enumerate(rs) if not any(all(a>=b for a,b in zip(v,vs[i])) and any(a>b for a,b in zip(v,vs[i])) for j,v in enumerate(vs) if i!=j)]
    a,b=front("additive"),front("local_strain")
    expected={cell(r) for r in report["search"]["budgets"]["384"]["front"]}
    if {cell(r) for r in a}!=expected:raise ValueError("R29 Pareto parity differs")
    def short(r):return {"chart_key":r["chart_key"],"title":r["title"],"rate":r["rate"]}
    aa={cell(r) for r in a};bb={cell(r) for r in b}
    return {"admitted":len(rs),"additive":list(map(short,a)),"local_strain":list(map(short,b)),
        "common":len(aa&bb),"queue_in_local_strain":sum(cell(r) in bb for r in report["search"]["prospective"]["queue"]),
        "notes":"Only change risk objective, keep all other R29 objectives and admitted cells. No reselection for prospective test."}

def library_chart(db,cid):
    row=db.execute("SELECT payload,source FROM library WHERE chart_id=?",(cid,)).fetchone()
    if row is None:raise ValueError("Chart missing from published library")
    return json.loads(row[0]),row[1]

def geometry(db,root,grids,row):
    cid=row["chart_id"];c,source=library_chart(db,cid);item,v=grids[cid]
    if c["chart_key"]!=row["chart_key"] or item[2]!=row["chart_key"] or source!=item[0] or grid_at(v,row["rate"])!=row["msds"]:
        raise ValueError("Chart identity/MSD differs: "+row["title"])
    commands,check=prepare_group(root,item,v,[({"analysis_rate":row["rate"]},.93)])
    rows=commands[0]["rows"];anchors=raw_mapping(root,item,v,rows)
    check()
    proof={"source":source,"source_digest":v["source_digest"],"variant_key":v["variant_key"],
           "inventory_identity":v["inventory_identity"],"source_evidence":v.get("source_evidence"),
           "rows_sha256":v["rows_sha256"],"row_count":v["row_count"],
           "anchors_sha256":digest(canonical([[r,l,t] for (r,l),t in sorted(anchors.items())])),
           "heads":len(anchors),"pack":c.get("pack"),"difficulty":c.get("difficulty"),
           "chart_description":item[4],"chart_name":item[3]}
    if proof["heads"]!=row["risk"]["heads"]:raise ValueError("Frozen head count differs")
    return proof,rows,anchors,check

def outcome_geometry(db,root,grids,inventory,entry):
    q=entry["forecast"];f=entry["geometry"];cid=q["chart_id"]
    if cid in grids:
        g,rows,anchors,check=geometry(db,root,grids,q)
        if g!=f:raise ValueError("Frozen geometry differs")
        return rows,anchors,check,"current_grid_exact"
    # A new gameplay session can invalidate live-overlay stat tokens simply
    # by saving Preferences.ini. Recompute native timing for this exact
    # frozen chart, never admit a new grid or change its frozen forecast.
    if f["source_evidence"]!=live.EVIDENCE:raise ValueError("Current admitted grid missing")
    item=inventory[cid];c,source=library_chart(db,cid)
    if (lib.identity(item)!=f["inventory_identity"] or item[2]!=q["chart_key"]
        or source!=f["source"] or source!=item[0] or c["chart_key"]!=q["chart_key"]):
        raise ValueError("Frozen chart inventory differs")
    n,e,check=native_prepare(root,source,q["chart_key"],f["variant_key"])
    if e["source_digest"]!=f["source_digest"] or e["rows_sha256"]!=f["rows_sha256"] or e["row_count"]!=f["row_count"]:
        raise ValueError("Frozen native timing differs")
    rows=n["rows"];raw=[(r,m,t) for r,m,t in n["raw_rows"] if m]
    if len(raw)!=len(rows) or any(m!=x[0] for (_,m,_),x in zip(raw,rows)):
        raise ValueError("Rebound native head mapping differs")
    anchors={(int(r),lane):x[1] for (r,m,_),x in zip(raw,rows) for lane in range(4) if m&(1<<lane)}
    if len(anchors)!=f["heads"] or digest(canonical([[r,l,t] for (r,l),t in sorted(anchors.items())]))!=f["anchors_sha256"]:
        raise ValueError("Frozen native anchors differ")
    check()
    return rows,anchors,check,"native_timing_recomputed_exact_frozen_rows"

def freeze(a):
    report=read_bound(a.report,R29_SHA)
    if report["kind"]!="native527_supported_gain_v1" or not report["passed"] or not report["backtest"]["control_parity"]:
        raise ValueError("Successful R29 required")
    q=report["search"]["prospective"]["queue"]
    if len(q)!=12 or len({r["chart_key"] for r in q})!=12:raise ValueError("Unexpected queue")
    library={cell(r):r for r in report["search"]["cohorts"]["library"]["rows"]}
    before=file_hash(a.db);checks=[];entries=[]
    with exclusive(update_lock(a.db)),readonly(a.db,check=True) as db:
        db.execute("BEGIN");config,root,engine,sha=lib.config_root(a.db);token=installed_token(root);native=cache_metadata(root)
        scores,prepared,proof,path,token,verify=reconcile(db,root,config,sha,a.rating_folder,native=native,inventory_token=token)
        if proof!=report["rating"]:raise ValueError("R29 rating evidence differs")
        xml,_=read_baseline_scores(path);prior=sorted(s.score_key for s in xml)
        if len(prior)!=len(set(prior)):raise ValueError("Duplicate prior saved key")
        snap={};grids,_,_,_=current_grids(a.db,root,config,sha,native=native,snapshot=snap,use_live_geometry=True)
        grid=digest(lib.encode(sorted((cid,v) for cid,(_,v) in grids.items())))
        if grid!=report["grid_fingerprint"]:raise ValueError("R29 grid differs")
        for i,entry in enumerate(q,1):
            row=library[cell(entry)]
            if (not row["admitted"] or row["chart_id"]!=entry["chart_id"] or not row["gain"]["complete_domain"]
                or row["gain"]["expected_gain"]!=entry["gain"] or row["played"] or any(x["chart_key"]==row["chart_key"] for x in scores)):
                raise ValueError("Queue admission differs")
            for arm in ARMS:
                d=row["models"][arm]["distribution"]
                if len(d)!=24 or abs(math.fsum(w for x,w in d)-1)>1e-12 or any(not 0<=x<=1 or w<0 for x,w in d):
                    raise ValueError("Invalid forecast distribution")
            g,rows,anchors,check=geometry(db,root,grids,row);checks.append(check)
            entries.append({"id":i,"forecast":row,"geometry":g,"queue":entry})
        for check in checks:check()
        verify_primary_records(snap["path"],snap["ns"],snap["primary"],snap["token"])
        verify()
        if file_hash(a.db)!=before or file_hash(a.report)!=R29_SHA:raise ValueError("Freeze evidence changed")
        out={"kind":KIND,"passed":True,"phase":"freeze","frozen_at":now(),"r29_sha256":R29_SHA,
             "root":str(root),"profile_path":str(path),"profile_guid":metadata(db,"profile")["avatar_guid"],
             "engine_sha256":sha,"rating":proof,"prior_scores":scores,"prior_xml_keys":prior,
             "installed_keys":sorted(native),"grid_fingerprint":grid,"db_sha256":before,
             "entries":entries,"pareto":pareto_comparison(report),
             "notes":"Original queue fixed; local clock and manual first-attempt declarations; no independent attestation."}
    a.folder.mkdir(parents=True,exist_ok=False)
    write_new(a.folder/"freeze.json",canonical(out))
    write_new(a.folder/"attempts.jsonl",b"")
    return out

def load_freeze(folder,sha):
    f=read_bound(folder/"freeze.json",sha)
    if f["kind"]!=KIND or f["phase"]!="freeze" or not f["passed"] or f["r29_sha256"]!=R29_SHA or len(f["entries"])!=12:
        raise ValueError("Invalid frozen cohort")
    return f

def parse_ledger(raw,f,sha):
    events=[];attempts={};active=None;last=timestamp(f["frozen_at"]);chain=sha
    for line in raw.splitlines():
        e=json.loads(line);h=e.pop("sha256")
        if e["previous"]!=chain or digest(canonical(e))!=h or e["freeze_sha256"]!=sha:raise ValueError("Ledger chain differs")
        t=timestamp(e["at"]);i=e["id"]
        if t is None or t<last or type(i) is not int or not 1<=i<=len(f["entries"]):raise ValueError("Invalid ledger time or id")
        if e["event"]=="start":
            if active is not None or i in attempts:raise ValueError("Duplicate or overlapping first attempt")
            attempts[i]={"start":e["at"]};active=i
        elif e["event"]=="finish":
            if active!=i or e["status"] not in STATUSES[:-1] or e["difficulty"] not in DIFFICULTIES:raise ValueError("Invalid finish")
            attempts[i].update(end=e["at"],status=e["status"],difficulty=e["difficulty"],note=e["note"]);active=None
        elif e["event"]=="skip":
            if active is not None or i in attempts:raise ValueError("Invalid skip")
            attempts[i]={"status":"skipped","end":e["at"],"note":e["note"]}
        else:raise ValueError("Unknown ledger event")
        last=t;chain=h;events.append(e)
    return attempts,active,chain

def append_event(a,f,sha):
    p=a.folder/"attempts.jsonl";raw=p.read_bytes();attempts,active,chain=parse_ledger(raw,f,sha)
    e={"freeze_sha256":sha,"previous":chain,"event":a.action,"id":a.id,"at":now()}
    if a.action=="finish":e.update(status=a.status,difficulty=a.difficulty,note=a.note)
    if a.action=="skip":e["note"]=a.note
    line=canonical(dict(e,sha256=digest(canonical(e))))+b"\n"
    parse_ledger(raw+line,f,sha)
    if p.read_bytes()!=raw:raise ValueError("Ledger changed")
    with p.open("ab") as out:out.write(line);out.flush()
    print(a.action,a.id,f["entries"][a.id-1]["forecast"]["title"],flush=True)

def match_attempt(attempt,entry,new):
    # Etterna's saved wall-clock is second-resolution. Accept inclusive
    # endpoints; do not infer first attempt when multiple scores overlap.
    if not attempt or "start" not in attempt or "end" not in attempt:return []
    start=timestamp(attempt["start"]).replace(microsecond=0);end=timestamp(attempt["end"]).replace(microsecond=0)
    q=entry["forecast"]
    return [s for s in new if s.chart_key==q["chart_key"] and rate_key(s.rate)==rate_key(q["rate"])
            and timestamp(s.date_time) is not None and start<=timestamp(s.date_time)<=end]

def evaluate(a,f,sha):
    raw=(a.folder/"attempts.jsonl").read_bytes();attempts,active,chain=parse_ledger(raw,f,sha)
    if active is not None:raise ValueError("Finish the open attempt before evaluation")
    before=file_hash(a.db);out=[];used=set();checks=[];replay_hashes={}
    prior=f["prior_scores"];base=PreparedGain(prior,selection_variants(prior))
    if base.before!=f["rating"]["reconstructed"]:raise ValueError("Frozen rating differs")
    with exclusive(update_lock(a.db)),readonly(a.db,check=True) as db:
        db.execute("BEGIN");config,root,engine,engine_sha=lib.config_root(a.db);token=installed_token(root);native=cache_metadata(root)
        scores,prepared,proof,path,token,verify=reconcile(db,root,config,engine_sha,a.rating_folder,native=native,inventory_token=token)
        if str(root)!=f["root"] or str(path)!=f["profile_path"] or metadata(db,"profile")["avatar_guid"]!=f["profile_guid"] or engine_sha!=f["engine_sha256"] or sorted(native)!=f["installed_keys"]:
            raise ValueError("Profile, installed ChartKeys or engine changed")
        unchanged_prior(prior,scores);by={s["score_key"]:s for s in scores}
        xml,_=read_baseline_scores(path);keys={s.score_key for s in xml}
        if not set(f["prior_xml_keys"])<=keys or len(keys)!=len(xml):raise ValueError("Saved score inventory differs")
        new=[s for s in xml if s.score_key not in f["prior_xml_keys"]]
        links=dict(db.execute("SELECT score_key,chart_id FROM play_charts"))
        snap={};grids,_,_,_=current_grids(a.db,root,config,engine_sha,native=native,snapshot=snap,use_live_geometry=True)
        inventory=inventory_from_metadata(root,native,LibraryResolver(root))
        for entry in f["entries"]:
            i=entry["id"];q=entry["forecast"];at=attempts.get(i);r={"id":i,"title":q["title"],"chart_key":q["chart_key"],"rate":q["rate"],
                "attempt":at,"status":at["status"] if at else "not_attempted","forecast":entry["queue"],
                "score_status":"unobserved","replay_geometry_validated":False,"wife_independently_recomputed":False}
            matches=match_attempt(at,entry,new);r["matching_score_keys"]=[s.score_key for s in matches]
            r["other_new_same_cell"]=[s.score_key for s in new if s.chart_key==q["chart_key"] and rate_key(s.rate)==rate_key(q["rate"])
                                       and s.score_key not in r["matching_score_keys"]]
            if len(matches)>1:r["score_status"]="ambiguous_multiple_scores"
            elif len(matches)==1:
                s=matches[0];used.add(s.score_key);r["score_key"]=s.score_key
                r["recorded"]={"wife_score":s.wife_score,"normalized_accuracy":s.ssr_norm_percent,
                    "judge_scale":s.judge_scale,"grade":s.grade,"calc_version":s.calc_version,"modifiers":s.modifiers}
                native_score=by.get(s.score_key)
                if r["status"]!="completed":r["score_status"]="saved_noncompleted_attempt"
                elif links.get(s.score_key)!=q["chart_id"] or native_score is None:
                    r["score_status"]="wrong_or_unlinked_chart_variant"
                else:
                    try:
                        rows,anchors,check,method=outcome_geometry(db,root,grids,inventory,entry);checks.append(check)
                        r["geometry_verification"]=method
                        _,series,_=analyze(rows,q["rate"])
                        replay,rp=replay_features(root,s,anchors,series,q["rate"])
                        replay_hashes[rp]=replay["replay_sha256"]
                        actual=native_score["goal"]
                        if native_score.get("ssr_source")=="xml_loader_default_zero" or not 0<=actual<=1:raise ValueError("Invalid realized SSR evidence")
                        r.update(score_status="compared",replay_geometry_validated=True,actual=actual,
                                 misses=sum(x["misses"] for x in replay["quartiles"]),heads=replay["heads"],replay_sha256=replay["replay_sha256"])
                        r["actual_miss_share"]=r["misses"]/r["heads"]
                        r["predicted_miss_share"]={"local_strain":q["risk"]["risk"]["local_strain"],"local_fatigue":q["risk"]["risk"]["local_fatigue"],"additive":q["additive"]["risk"]}
                        r["accuracy"]={arm:{"prediction":q["models"][arm]["point"],"error_pp":100*(q["models"][arm]["point"]-actual),
                            "crps_pp":100*crps(q["models"][arm]["distribution"],actual),
                            "brier90":(q["models"][arm]["probabilities"]["0.9"]-(actual>=.9))**2} for arm in ARMS}
                        r["interval_hit"]=q["models"]["supported"]["error_interval"][0]<=actual<=q["models"]["supported"]["error_interval"][1]
                        if actual>=f32(.5):
                            g=compare(prior,base,s.chart_key,s.rate,actual,native_score["values"])
                            if not g["passed"]:raise ValueError("Marginal gain reference mismatch")
                            r["gain"]={"predicted":q["gain"]["expected_gain"],"isolated":g["delta"]["Overall"],"axes":g["delta"]}
                    except (OSError,ValueError,KeyError,TypeError,ArithmeticError,NotImplementedError) as e:
                        r["reason"]=str(e)
                        if r["replay_geometry_validated"]:r["gain_status"]="unavailable"
                        else:r["score_status"]="unverified_recorded_score"
            out.append(r)
        for check in checks:check()
        verify_primary_records(snap["path"],snap["ns"],snap["primary"],snap["token"])
        if any(file_hash(p)!=h for p,h in replay_hashes.items()):raise ValueError("Replay changed")
        verify()
        if file_hash(a.db)!=before or file_hash(a.folder/"freeze.json")!=sha or (a.folder/"attempts.jsonl").read_bytes()!=raw:raise ValueError("Evidence changed")
    paired=[r for r in out if r["replay_geometry_validated"]]
    gains=[r for r in paired if "gain" in r];other=[s.score_key for s in new if s.score_key not in used]
    started=[r for r in out if r["status"] in STATUSES[:-1]]
    deviations=[{"id":r["id"],"reason":"extra_saved_same_cell","score_keys":r["other_new_same_cell"]}
                for r in out if r["other_new_same_cell"]]
    deviations.extend({"id":r["id"],"reason":"multiple_saved_scores_during_attempt"} for r in out if r["score_status"]=="ambiguous_multiple_scores")
    unmatched=[{"score_key":s.score_key,"chart_key":s.chart_key,"rate":s.rate,"date_time":s.date_time,
                "title":s.song,"grade":s.grade} for s in new if s.score_key in other]
    return {"kind":KIND,"phase":"evaluate","passed":True,"freeze_sha256":sha,"ledger_sha256":digest(raw),"ledger_head":chain,
        "rating":proof,"counts":dict(Counter(r["status"] for r in out)),"started":len(started),"compared":len(paired),
        "completed_ge90":sum(r["actual"]>=.9 for r in paired),"completed_ge93":sum(r["actual"]>=.93 for r in paired),
        "unmatched_new_score_keys":other,"unmatched_new_scores":unmatched,"protocol_deviations":deviations,
        "all_attempts_accounted_for":len(attempts)==len(f["entries"]),
        "completed_unverified":sum(r["status"]=="completed" and not r["replay_geometry_validated"] for r in out),"accuracy":{arm:{"mae_pp":mean(abs(r["accuracy"][arm]["error_pp"]) for r in paired),
                "bias_pp":mean(r["accuracy"][arm]["error_pp"] for r in paired),"crps_pp":mean(r["accuracy"][arm]["crps_pp"] for r in paired)} for arm in ARMS} if paired else {},
        "interval_coverage":mean(r["interval_hit"] for r in paired) if paired else None,
        "miss_mae_pp":{arm:100*mean(abs(r["predicted_miss_share"][arm]-r["actual_miss_share"]) for r in paired) for arm in ("local_strain","local_fatigue","additive")} if paired else {},
        "gain_pairs":len(gains),"gain_mae":mean(abs(r["gain"]["predicted"]-r["gain"]["isolated"]) for r in gains) if gains else None,
        "session_live_delta":{k:prepared.before[k]-base.before[k] for k in SKILLS},
        "session_saved_delta":{k:proof["saved"][k]-f["rating"]["saved"][k] for k in SKILLS},
        "rows":out,"pareto":f["pareto"],"promotion_authorized":False,
        "notes":"Manual attempt labels; saved normalized accuracy not independently recomputed. Replay verifies current head geometry and recorded totals. Session delta includes all intervening scores; isolated gains are not additive. Unobserved/aborted scores never imputed as zero accuracy. Small prospective cohort, no automatic promotion."}

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="action",required=True)
    for action in ("freeze","start","finish","skip","status","evaluate"):
        q=sub.add_parser(action);q.add_argument("--folder",type=Path,required=True)
        if action=="freeze":q.add_argument("--report",type=Path,required=True)
        else:q.add_argument("--freeze-sha256",required=True)
        if action in ("freeze","evaluate"):
            q.add_argument("--db",type=Path,required=True);q.add_argument("--rating-folder",type=Path,required=True)
        if action=="evaluate":q.add_argument("--output",type=Path,required=True)
        if action in ("start","finish","skip"):q.add_argument("--id",type=int,required=True)
        if action=="finish":
            q.add_argument("--status",choices=STATUSES[:-1],required=True);q.add_argument("--difficulty",choices=DIFFICULTIES,required=True)
        if action in ("finish","skip"):q.add_argument("--note",default="")
    a=p.parse_args()
    if a.action=="freeze":
        f=freeze(a);print("Freeze SHA256:",file_hash(a.folder/"freeze.json"))
        for e in f["entries"]:
            q=e["forecast"];g=e["geometry"]
            print(e["id"],q["title"],q["rate"],g["pack"],g["difficulty"],g["chart_description"],q["chart_key"])
        return 0
    sha=a.freeze_sha256.lower();f=load_freeze(a.folder,sha)
    if a.action in ("start","finish","skip"):append_event(a,f,sha);return 0
    if a.action=="status":
        attempts,active,_=parse_ledger((a.folder/"attempts.jsonl").read_bytes(),f,sha)
        for e in f["entries"]:
            i=e["id"];print(i,e["forecast"]["title"],e["forecast"]["rate"],attempts.get(i,{}).get("status","started" if i==active else "not_attempted"))
        return 0
    if a.output.exists():raise FileExistsError(a.output)
    try:r=evaluate(a,f,sha)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError,ImportError) as e:r={"kind":KIND,"phase":"evaluate","passed":False,"reason":str(e)}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode());print("R30 evaluation:",r["passed"],flush=True)
    return 0 if r["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
