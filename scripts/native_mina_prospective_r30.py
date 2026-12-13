"""R30 frozen R29 first-attempt experiment. Manual journal, read-only audit.
No production activation, no score writes, no inference of unsaved outcomes.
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
from tracker.desktop_charts import LibraryResolver,local_simfile
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from .native_mina_desktop_gain import (current_grids,grid_at,read_baseline_scores,installed_token,
    inventory_from_metadata,session_library_rows,reconstruct)
from .native_mina_reconciled_baseline import reconcile
from .native_mina_gain_batch import prepare_group
from . import native_mina_live_geometry as live
from .native_mina_timing_provider import prepare as native_prepare
from .native_mina_perf import encode as geometry_encode
from .native_mina_pattern_audit import raw_mapping,replay_features
from .native_mina_pattern_features import analyze
from .native_mina_rating import rate_key,selection_variants
from .native_mina_prepared_rating import PreparedGain
from .native_mina_export import digest,write_new,SKILLS,f32
from .native_mina_probability_v2 import crps

R29_SHA="90446d899ba7f34bd7a03defe66973efce15f069cb95d6fc75ffc3cd0f1c9b54"
KIND="native527_prospective_r30_v1"
STATUSES=("completed","failed","abandoned","not_started")
DIFFICULTIES=("easy","comfortable","challenging","very_difficult","far_above_skill","unknown")

def encode(x):
    return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False,ensure_ascii=True).encode()
def dump(path,x):write_new(path,encode(x))
def now():return datetime.now().isoformat(timespec="microseconds")
def second(t):return timestamp(t).replace(microsecond=0)
def score_hash(s):return digest(encode(s.to_dict()))
def rating(xml,installed):
    rows,_=reconstruct(xml,installed)
    return PreparedGain(rows,selection_variants(rows)).before
def delta(a,b):return {k:a[k]-b[k] for k in SKILLS}

def pareto_comparison(report):
    rows=[r for r in report["search"]["cohorts"]["library"]["rows"] if r.get("admitted")]
    def front(name):
        def vector(r):
            m=r["models"]["supported"];risk=r["additive"]["risk"] if name=="additive" else r["risk"]["risk"]["local_strain"]
            return (r["gain"]["expected_gain"],m["robust_p90"],-m["error_radius"],-risk,-r["risk"]["unsupported_label_share"])
        return [r for r in rows if not any(all(a>=b for a,b in zip(vector(q),vector(r))) and any(a>b for a,b in zip(vector(q),vector(r))) for q in rows if q is not r)]
    def cells(rs):return {(r["chart_key"],rate_key(r["rate"])) for r in rs}
    a=front("additive");b=front("local");ak=cells(a);bk=cells(b)
    return {"admitted":len(rows),"additive":len(a),"local_strain":len(b),"common":len(ak&bk),
            "additive_only":sorted(ak-bk),"local_only":sorted(bk-ak),
            "original_queue_unchanged":True,"notes":"Same admitted cells and other objectives; no new outcomes."}

def library_index(db):
    rows,_=session_library_rows(db,("r30",))
    index={c["chart_id"]:c for c,source,search,plays in rows}
    if len(index)!=len(rows):raise ValueError("Duplicate library chart identity")
    return index

def freeze(a):
    if file_hash(a.report)!=R29_SHA:raise ValueError("Original R29 report SHA differs")
    r=json.loads(a.report.read_text(encoding="utf-8"))
    if r["kind"]!="native527_supported_gain_v1" or not r["passed"]:raise ValueError("Invalid R29 report")
    q=r["search"]["prospective"]["queue"]
    if len(q)!=12 or len({x["chart_key"] for x in q})!=12 or q!=r["search"]["budgets"]["384"]["queue"]:raise ValueError("Wrong frozen queue")
    rows={(x["chart_key"],rate_key(x["rate"])):x for x in r["search"]["cohorts"]["library"]["rows"]}
    dbhash=file_hash(a.db);entries=[];checks=[]
    with exclusive(update_lock(a.db)),readonly(a.db,check=True) as db:
        db.execute("BEGIN");config,root,engine,sha=lib.config_root(a.db);native=cache_metadata(root)
        scores,p,proof,path,token,verify=reconcile(db,root,config,sha,a.rating_folder,native=native)
        if proof!=r["rating"]:raise ValueError("R29 rating proof differs")
        grids,_,_,_=current_grids(a.db,root,config,sha,native=native,use_live_geometry=True)
        grid=digest(lib.encode(sorted((cid,v) for cid,(_,v) in grids.items())))
        if grid!=r["grid_fingerprint"]:raise ValueError("R29 geometry snapshot differs")
        xml,_=read_baseline_scores(path);prior={s.score_key:score_hash(s) for s in xml}
        if len(prior)!=len(xml):raise ValueError("Duplicate old score key")
        library=library_index(db)
        for i,c in enumerate(q,1):
            row=rows[(c["chart_key"],rate_key(c["rate"]))];cid=c["chart_id"]
            if not row["admitted"] or row["chart_id"]!=cid or row["played"] or row["pb"] is not None:raise ValueError("Queue candidate differs")
            item,v=grids[cid];meta=library[cid]
            if item[2]!=c["chart_key"] or meta["chart_key"]!=c["chart_key"] or grid_at(v,c["rate"])!=row["msds"]:raise ValueError("Queue chart identity or MSD differs")
            commands,check=prepare_group(root,item,v,[({"analysis_rate":c["rate"]},.93)])
            geom=commands[0]["rows"];anchors=raw_mapping(root,item,v,geom)
            n=sum(m.bit_count() for m,t in geom)
            if n!=len(anchors) or n!=row["risk"]["heads"]:raise ValueError("Queue head inventory differs")
            check();checks.append(check)
            entries.append({"index":i,"queue":c,"forecast":row,"item":list(item),"geometry":v,
                "library_metadata":{k:meta.get(k) for k in ("title","pack","difficulty","description","variant_key","chart_key","chart_id")},
                "heads":n,"anchor_sha256":digest(encode(sorted((a,b,t) for (a,b),t in anchors.items())))})
        for check in checks:check()
        verify()
        if file_hash(a.db)!=dbhash or file_hash(a.report)!=R29_SHA:raise ValueError("Freeze evidence changed")
    a.folder.mkdir(parents=True,exist_ok=False)
    manifest={"kind":KIND,"report_sha256":R29_SHA,"frozen_at":now(),"root":str(root),"profile_path":str(path),
              "engine_sha256":sha,"installed_keys":sorted(native),"rating":proof,"grid_fingerprint":grid,
              "prior_score_hashes":prior,"prior_rows":scores,"entries":entries,"pareto_comparison":pareto_comparison(r)}
    dump(a.folder/"frozen.json",manifest)
    h=file_hash(a.folder/"frozen.json")
    write_new(a.folder/"frozen.sha256",h.encode("ascii"))
    print("Frozen SHA-256:",h)
    for e in entries:
        c=e["queue"];m=e["library_metadata"]
        print(e["index"],c["title"],"|",m.get("pack"),"|",m.get("difficulty"),"|",m.get("description"),"|",c["rate"],"x |",c["chart_key"])

def load(folder):
    p=folder/"frozen.json";h=file_hash(p)
    if (folder/"frozen.sha256").read_text(encoding="ascii").strip()!=h:raise ValueError("Frozen manifest changed")
    m=json.loads(p.read_text(encoding="utf-8"))
    if m["kind"]!=KIND or m["report_sha256"]!=R29_SHA or len(m["entries"])!=12:raise ValueError("Invalid frozen manifest")
    return m,h

def journal(folder,m,h):
    events=[];prev=h;started=None;finished=0
    for p in sorted(folder.glob("event-*.json")):
        e=json.loads(p.read_text(encoding="utf-8"))
        if p.name!=f"event-{len(events)+1:03d}.json" or e["previous_sha256"]!=prev or e["manifest_sha256"]!=h:raise ValueError("Journal chain differs")
        if timestamp(e["time"]) is None or timestamp(e["time"])<timestamp(events[-1]["time"] if events else m["frozen_at"]):raise ValueError("Journal clock reversed")
        if e["index"]!=finished+1 or e["index"]>len(m["entries"]):raise ValueError("Wrong journal order")
        if e["action"]=="start" and started is None:started=e
        elif e["action"]=="finish" and started is not None and e["status"] in STATUSES[:3]:
            started=None;finished+=1
        elif e["action"]=="skip" and started is None and e["status"]=="not_started":finished+=1
        else:raise ValueError("Invalid journal transition")
        if e["action"]!="start" and e["difficulty"] not in DIFFICULTIES:raise ValueError("Invalid difficulty")
        events.append(e);prev=file_hash(p)
    return events,prev,started,finished

def record(a,*,manifest_loader=load):
    m,h=manifest_loader(a.folder);events,prev,started,finished=journal(a.folder,m,h)
    if finished==len(m["entries"]):raise ValueError("All attempts already recorded")
    e=m["entries"][finished];c=e["queue"]
    if a.cmd=="start":
        if started is not None:raise ValueError("Finish current attempt before starting another")
        print("NEXT:",c["title"],c["rate"],"x",e["library_metadata"],"ChartKey:",c["chart_key"])
        if input("Confirm exact chart and rate before starting (yes): ").strip().lower()!="yes":return
        fields={}
    elif a.cmd=="finish":
        if started is None:raise ValueError("No open attempt")
        fields={"status":a.status,"difficulty":a.difficulty,"note":a.note}
    else:
        if started is not None:raise ValueError("Cannot skip a started attempt")
        fields={"status":"not_started","difficulty":"unknown","note":a.note}
    ev=dict(fields,action=a.cmd,index=finished+1,time=now(),previous_sha256=prev,manifest_sha256=h)
    dump(a.folder/f"event-{len(events)+1:03d}.json",ev)
    print("Recorded",a.cmd,finished+1,c["title"])

def prepare_frozen_geometry(root,item,v,entry,sha):
    """Audit-only revalidation against the original frozen evidence.

    A restart may invalidate a global cache/stat token without changing
    any note geometry. Never alter the frozen record or authorize a
    current library record from this check. Require original source bytes,
    engine, inventory, serialized rows and exact raw head coordinates.
    """
    source=local_simfile(root,item[0])
    if source is None:raise ValueError("Frozen simfile unavailable")
    tokens,proof,_=lib.source_snapshot(root,source,strict=True)
    if proof!=v["source_digest"] or lib.identity(item)!=v["inventory_identity"]:
        raise ValueError("Frozen source bytes or inventory identity changed")
    if v.get("engine_sha256")!=sha:raise ValueError("Frozen geometry engine differs")
    native=v.get("source_evidence")==live.EVIDENCE
    binding=live.timing_binding(root) if native else None
    old_binding=v.get("timing_binding")
    if native and not live.valid_record(v,sha,old_binding):
        raise ValueError("Invalid original live geometry evidence")
    if native and binding!=old_binding:
        # Read current timing independently; don't forge a new live record
        # or relax the shared production admission path.
        normalized,evidence,verify_native=native_prepare(root,item[0],item[2],v["variant_key"])
        if evidence["source_digest"]!=proof or evidence["variant_key"]!=v["variant_key"]:
            raise ValueError("Reconstructed native source identity differs")
        geom=normalized["rows"]
        def verify_geometry():verify_native()
        method="reconstructed_native_same_frozen_rows"
    else:
        # Only the stat token may be refreshed in a private temporary copy
        # after exact proof of source bytes; prepare_group still checks rows.
        commands,verify_geometry=prepare_group(root,item,dict(v,stat_digest=tokens),
            [({"analysis_rate":entry["queue"]["rate"]},.93)])
        geom=commands[0]["rows"]
        method="unchanged_binding" if tokens==v["stat_digest"] else "same_source_bytes_new_stat"
    if digest(geometry_encode(geom))!=v["rows_sha256"] or len(geom)!=v["row_count"]:
        raise ValueError("Current rows differ from frozen geometry")
    anchors=raw_mapping(root,item,v,geom)
    if len(anchors)!=entry["heads"] or sum(m.bit_count() for m,t in geom)!=entry["heads"]:
        raise ValueError("Frozen head count changed")
    if digest(encode(sorted((a,b,t) for (a,b),t in anchors.items())))!=entry["anchor_sha256"]:
        raise ValueError("Frozen anchor identity changed")
    def check():
        verify_geometry()
        if local_simfile(root,item[0])!=source or lib.source_snapshot(root,source,strict=True)[:2]!=(tokens,proof):
            raise ValueError("Current source changed during prospective audit")
        if native and live.timing_binding(root)!=binding:
            raise ValueError("Current native timing changed during prospective audit")
    check()
    return geom,anchors,check,{"method":method,"rows_sha256":v["rows_sha256"],
            "source_digest":proof,"frozen_timing_binding":old_binding,"current_timing_binding":binding,
            "stat_token_changed":tokens!=v["stat_digest"],"anchors_exact":True,
            "library_record_republished":False}

def audit(a,*,manifest_loader=load,baseline_resolver=None,journal_loader=journal):
    m,h=manifest_loader(a.folder);events,jh,started,finished=journal_loader(a.folder,m,h)
    if started is not None or finished!=len(m["entries"]):raise ValueError("Resolve all journal entries first")
    starts={e["index"]:e for e in events if e["action"]=="start"}
    ends={e["index"]:e for e in events if e["action"] in ("finish","skip")}
    dbhash=file_hash(a.db);replay_hashes={};checks=[]
    with exclusive(update_lock(a.db)),readonly(a.db,check=True) as db:
        db.execute("BEGIN");config,root,engine,sha=lib.config_root(a.db);native=cache_metadata(root)
        if str(root)!=m["root"] or sha!=m["engine_sha256"] or sorted(native)!=m["installed_keys"]:raise ValueError("Installation or engine inventory differs")
        scores,p,proof,path,token,verify=reconcile(db,root,config,sha,a.rating_folder,native=native)
        if str(path)!=m["profile_path"]:raise ValueError("Profile identity differs")
        xml,_=read_baseline_scores(path);bykey={s.score_key:s for s in xml};prior=m["prior_score_hashes"]
        if len(bykey)!=len(xml) or not set(prior)<=bykey.keys():raise ValueError("Previous scores missing")
        changed=[k for k in prior if score_hash(bykey[k])!=prior[k]]
        old=[bykey[k] for k in prior];baseline_recovery=None
        if baseline_resolver is None:
            if changed:raise ValueError("Old saved score records changed: "+str(len(changed)))
            old_rows,_=reconstruct(old,set(native))
            if {s["score_key"]:s for s in old_rows}!={s["score_key"]:s for s in m["prior_rows"]}:raise ValueError("Frozen prior rating rows differ")
            before=rating(old,set(native))
            def rate_selected(selected):return rating(old+selected,set(native))
        else:
            before,rate_selected,baseline_recovery,check_baseline=baseline_resolver(m,root,scores,old,changed,set(native))
            checks.append(check_baseline)
        if before!=m["rating"]["reconstructed"]:raise ValueError("Prior score rating differs")
        new=[s for s in xml if s.score_key not in prior];links=dict(db.execute("SELECT score_key,chart_id FROM play_charts"))
        inventory=inventory_from_metadata(root,native,LibraryResolver(root))
        used=set();selected=[];out=[]
        for e in m["entries"]:
            i=e["index"];c=e["queue"];r=e["forecast"];end=ends[i]
            item=tuple(e["item"]);v=e["geometry"];cid=c["chart_id"]
            if inventory.get(cid)!=item:raise ValueError("Frozen chart source identity changed")
            try:
                geom,anchors,check,geometry_proof=prepare_frozen_geometry(root,item,v,e,sha)
            except (OSError,ValueError,KeyError,TypeError,ArithmeticError,RuntimeError,NotImplementedError) as exc:
                raise ValueError(f"R30 chart {i}: {c['title']} ({cid}, {c['rate']}x): {exc}") from exc
            checks.append(check)
            row={"index":i,"queue":c,"outcome":end["status"],"difficulty":end["difficulty"],"note":end["note"],
                 "geometry_verification":geometry_proof,"predictions":r["models"],"expected_gain":r["gain"]["expected_gain"],"predicted_miss_risk":{"local_strain":r["risk"]["risk"]["local_strain"],"additive":r["additive"]["risk"]},
                 "status":"not_started" if i not in starts else "no_saved_score"}
            matches=[s for s in new if s.chart_key==c["chart_key"] and rate_key(s.rate)==rate_key(c["rate"])]
            if i not in starts:
                if matches:row["status"]="unlogged_saved_score"
            elif len(matches)>1:row["status"]="ambiguous_multiple_saved_scores"
            elif len(matches)==1:
                s=matches[0];t=timestamp(s.date_time)
                row.update(score_key=s.score_key,date_time=s.date_time,raw_accuracy=s.wife_score,normalized_accuracy=s.ssr_norm_percent,grade=s.grade)
                if t is None or not second(starts[i]["time"])<=t<=second(end["time"]):
                    row["status"]="outside_attempt_window"
                elif links.get(s.score_key)!=cid:row["status"]="chart_variant_link_unverified"
                else:
                    used.add(s.score_key);selected.append(s)
                    row["actual_marginal_gain"]=delta(rate_selected([s]),before)
                    row["status"]="saved_not_execution_validated"
                    if end["status"]=="completed":
                        try:
                            _,series,trans=analyze(geom,c["rate"])
                            replay,rp=replay_features(root,s,anchors,series,c["rate"],transitions=trans)
                            if replay["heads"]!=e["heads"] or not 0<=s.ssr_norm_percent<=1 or "mirror" in s.modifiers.casefold():raise ValueError("Invalid completed score totals")
                            replay_hashes[rp]=replay["replay_sha256"];row["replay"]=replay
                            actual=f32(s.ssr_norm_percent);misses=sum(q["misses"] for q in replay["quartiles"])
                            row.update(status="matched_completed",normalized_accuracy=actual,actual_misses=misses,actual_miss_share=misses/replay["heads"],
                                       actual_minus_predicted_pp=100*(actual-r["models"]["supported"]["point"]),
                                       actual_minus_expected_gain=row["actual_marginal_gain"]["Overall"]-row["expected_gain"])
                        except (OSError,ValueError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:row["replay_reason"]=str(exc)
            out.append(row);check()
        for check in checks:check()
        verify()
        joint=rate_selected(selected)
        after=p.before
        if any(file_hash(p)!=v for p,v in replay_hashes.items()) or file_hash(a.db)!=dbhash or file_hash(a.folder/"frozen.json")!=h or journal_loader(a.folder,m,h)[1]!=jh:raise ValueError("Audit evidence changed")
    matched=[r for r in out if r["status"]=="matched_completed"]
    def metrics(arm):
        return {"n":len(matched),"mae_pp":100*mean(abs(r["predictions"][arm]["point"]-r["normalized_accuracy"]) for r in matched),
                "bias_pp":100*mean(r["predictions"][arm]["point"]-r["normalized_accuracy"] for r in matched),
                "crps_pp":100*mean(crps(r["predictions"][arm]["distribution"],r["normalized_accuracy"]) for r in matched),
                "brier90":mean((r["predictions"][arm]["probabilities"]["0.9"]-(r["normalized_accuracy"]>=.9))**2 for r in matched)} if matched else {"n":0}
    extras=[s.to_dict() for s in new if s.score_key not in used]
    return {"kind":KIND,"passed":True,"manifest_sha256":h,"journal_sha256":jh,
            "production_rating_changed":False,"model_changed":False,**({"baseline_recovery":baseline_recovery} if baseline_recovery is not None else {}),"rows":out,"counts":dict(Counter(r["status"] for r in out)),
            "attempt_outcomes":dict(Counter(r["outcome"] for r in out)),
            "geometry_verification_counts":dict(Counter(r["geometry_verification"]["method"] for r in out)),"unmatched_new_scores":extras,
            "protocol_clean_saved_inventory":not changed and not extras and all(r["status"] in ("matched_completed","saved_not_execution_validated","no_saved_score","not_started") for r in out),
            "accuracy_metrics":{arm:metrics(arm) for arm in ("msd_strain","calibrated","local_calibrated","supported")},
            "verified_completed_n":len(matched),"started_n":len(starts),"journal_completed_n":sum(r["outcome"]=="completed" for r in out),
            "verified_ge90":sum(r["normalized_accuracy"]>=.90 for r in matched),
            "verified_ge93":sum(r["normalized_accuracy"]>=.93 for r in matched),
            "paired_marginal_gain":{"n":len(matched),"mean_forecast":mean(r["expected_gain"] for r in matched) if matched else None,
                "mean_observed":mean(r["actual_marginal_gain"]["Overall"] for r in matched) if matched else None,
                "mae":mean(abs(r["actual_minus_expected_gain"]) for r in matched) if matched else None},
            "pareto_comparison":m["pareto_comparison"],
            "interface_decision":"manual_review_required_not_activated",
            "risk_mae_pp":{arm:100*mean(abs(r["predicted_miss_risk"][arm]-r["actual_miss_share"]) for r in matched) if matched else None for arm in ("local_strain","additive")},
            "rating":{"before":before,"after":after,"live_proof":proof,"whole_session_delta":delta(after,before),
                      "linked_scores_joint_delta":delta(joint,before),"all_linked_scores_marginals_are_not_additive":True},
            "notes":"Manual journal cannot prove all unsaved attempts. Saved normalized accuracy not independently recomputed from offsets. Replay head/count parity is not full execution proof. No score imputation for abandoned attempts. Rating from exact post-session live capture, linked subset using saved SSRs. Metrics conditional on verified completed scores. Passing audit is not approval for production."}

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="cmd",required=True)
    f=sub.add_parser("freeze")
    for k in ("db","report","rating-folder","folder"):f.add_argument("--"+k,type=Path,required=True)
    for cmd in ("start","finish","skip"):
        c=sub.add_parser(cmd);c.add_argument("--folder",type=Path,required=True)
        if cmd=="finish":
            c.add_argument("--status",choices=STATUSES[:3],required=True);c.add_argument("--difficulty",choices=DIFFICULTIES,required=True)
        if cmd!="start":c.add_argument("--note",default="")
    c=sub.add_parser("audit")
    for k in ("db","rating-folder","folder","output"):c.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if a.cmd=="freeze":freeze(a);return 0
    if a.cmd!="audit":record(a);return 0
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a)
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError,RuntimeError,NotImplementedError) as e:r={"kind":KIND,"passed":False,"reason":str(e)}
    dump(a.output,r);print("Prospective audit:",r["passed"]);return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
