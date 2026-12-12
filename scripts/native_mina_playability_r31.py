"""R31 prospective follow-up using frozen R29 distributions, not a refit.
Read-only profile/library audit; append-only attempt evidence outside Tracker.
"""
import argparse
from collections import Counter,defaultdict
import json
import math
from pathlib import Path
from statistics import mean
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_insights import timestamp
from tracker.incremental_store import file_hash
from . import native_mina_prospective_r30 as r30
from . import native_mina_library as lib
from .native_mina_reconciled_baseline import reconcile
from .native_mina_desktop_gain import current_grids,grid_at,read_baseline_scores,metadata,reconstruct
from .native_mina_gain_batch import prepare_group
from .native_mina_pattern_audit import raw_mapping
from .native_mina_pattern_features import analyze
from .native_mina_temporal_model import fatigue
from .native_mina_leoblack import Analyzer,canonical
from .native_mina_leoblack_audit import analyze_cell,bound_json,FEEDBACK
from .native_mina_leoblack_features import load_r25
from .native_mina_temporal_audit import feature_identity
from .native_mina_supported_gain_audit import R23_SHA,R26_SHA,R26_CACHE_SHA
from .native_mina_execution_envelope_audit import gain
from .native_mina_service import NativeMinaService
from .native_mina_rating import rate_key
from .native_mina_export import digest,write_new,load_manifest
from .native_mina_playability_r31_model import exposure,completion_scenario,historical_support,select_queue,compare_exposure

KIND="native527_playability_r31_v1"
R30_SHA="a8933496002d07caa1591d671388975a0c43c203c0560a466163ffa1714234c0"
DIFFICULTIES=r30.DIFFICULTIES

def diagnose(folder,report):
    m,h=r30.load(folder);events,jh,started,finished=r30.journal(folder,m,h)
    if h!=report["manifest_sha256"] or jh!=report["journal_sha256"] or started is not None or finished!=12:
        raise ValueError("Original R30 journal differs")
    starts={e["index"]:e for e in events if e["action"]=="start"}
    ends={e["index"]:e for e in events if e["action"] in ("finish","skip")}
    out=[]
    for r in report["rows"]:
        i=r["index"];start=starts.get(i);end=ends[i];c=m["entries"][i-1]["queue"]
        if r["queue"]!=c or r["outcome"]!=end["status"] or r["difficulty"]!=end["difficulty"] or r["note"]!=end["note"]:
            raise ValueError("R30 report/journal identity differs")
        t=timestamp(r.get("date_time"));s=r30.second(start["time"]) if start else None;z=r30.second(end["time"])
        inside=bool(t is not None and s is not None and s<=t<=z)
        if r["status"]=="outside_attempt_window" and inside:raise ValueError("R30 timing result differs")
        out.append({"index":i,"title":c["title"],"chart_key":c["chart_key"],"rate":c["rate"],"score_key":r.get("score_key"),
                    "start":start["time"] if start else None,"end":end["time"],"score_time":r.get("date_time"),
                    "seconds_after_start":(t-s).total_seconds() if t and s else None,
                    "seconds_after_finish":(t-z).total_seconds() if t else None,
                    "inside_original_window":inside,"status":r["status"],"outcome":r["outcome"],
                    "original_difficulty":r["difficulty"],
                    "later_annotation":"easy" if i in (1,2) else None})
    first=min(r30.second(e["time"]) for e in starts.values())
    extras=[{"score_key":s["score_key"],"chart_key":s["chart_key"],"date_time":s["date_time"],
             "before_first_start":bool(timestamp(s["date_time"]) and timestamp(s["date_time"])<first)}
            for s in report["unmatched_new_scores"] if s["score_key"] not in {r.get("score_key") for r in out}]
    return m,{"manifest_sha256":h,"journal_sha256":jh,"rows":out,"other_scores":extras,
              "strict_metrics_unchanged":True,"notes":"Wall-clock timestamps, no relaxed windows or inferred reassignment. Later difficulty annotation is not a training label."}

def ledger_append(folder,batch):
    # Exclusive file creation; hash-linked immutable batches. The local
    # chain detects accidental modifications, not malicious rewrites.
    folder.mkdir(parents=True,exist_ok=True)
    prev="0"*64;seen={}
    paths=sorted(folder.glob("batch-*.json"))
    for i,p in enumerate(paths,1):
        row=json.loads(p.read_text(encoding="utf-8"))
        if p.name!=f"batch-{i:06d}.json" or row["previous_sha256"]!=prev or row["batch"]["id"] in seen:
            raise ValueError("Attempt ledger chain differs")
        seen[row["batch"]["id"]]=row["batch"];prev=file_hash(p)
    if batch["id"] in seen:
        if seen[batch["id"]]!=batch:raise ValueError("Conflicting ledger batch")
        return prev
    p=folder/f"batch-{len(paths)+1:06d}.json"
    r30.dump(p,{"previous_sha256":prev,"batch":batch})
    return file_hash(p)

def extract(analyzer,rows,rate):
    f,series,_=analyze(rows,rate);f["fatigue"]=fatigue(rows,rate,series);f.pop("seconds",None)
    report,groups,vec=analyze_cell(analyzer,rows,rate)
    payload={"report":report,"vector":vec,"interval_groups":[{"pattern":k[0],"bpm_bin":k[1],"mixed":k[2],"intervals":iv} for k,iv in groups.items()]}
    return exposure(f,payload)

def historical(a,m):
    original=bound_json(a.r26_report,R26_SHA);raw=bound_json(a.r26_cache,R26_CACHE_SHA)
    if not original["passed"] or not raw["passed"] or original["leo_cache_sha256"]!=R26_CACHE_SHA:
        raise ValueError("Historical R26 evidence differs")
    old,_=load_r25(a.r25_cache,original["r25_cache_sha256"],feature_identity())
    if set(old)!=set(raw["cells"]):raise ValueError("Historical cell inventory differs")
    bycell=defaultdict(list)
    for k,e in raw["cells"].items():
        if digest(canonical(e["payload"]))!=e["payload_sha256"] or e["r25_payload_sha256"]!=old[k]["payload_sha256"] or any(e[f]!=old[k][f] for f in ("chart_id","chart_key","rate","geometry_sha256")):
            raise ValueError("Historical pattern feature differs")
        bycell[(e["chart_key"],rate_key(e["rate"]))].append(k)
    prior={s["score_key"]:s for s in m["prior_rows"]};used=set();out=[];counts=Counter()
    for r in original["replay_rows"]:
        s=prior.get(r["score_key"])
        if s is None or s["chart_key"]!=r["chart_key"]:raise ValueError("Frozen history/replay identity differs")
        if not s["valid"] or s["failed"] or not s["no_cc"] or s["goal"]<.90:continue
        keys=bycell[(s["chart_key"],rate_key(s["rate"]))]
        if len(keys)!=1:counts["ambiguous_or_missing"]+=1;continue
        k=keys[0]
        if k in used:continue
        used.add(k);e=raw["cells"][k]
        out.append({"chart_key":e["chart_key"],"rate":e["rate"],"exposure":exposure(old[k]["features"],e["payload"])})
    counts.update(cells=len(out),keys=len({r["chart_key"] for r in out}))
    if not out:raise ValueError("No historical successful replay witnesses")
    return out,dict(counts)

def inventory_delta(old,current):
    a={r["score_key"]:r for r in old};b={r["score_key"]:r for r in current}
    if len(a)!=len(old) or len(b)!=len(current):raise ValueError("Duplicate rating inventory score")
    return {"added":sorted(b.keys()-a.keys()),"removed":sorted(a.keys()-b.keys()),
            "changed":sorted(k for k in a.keys()&b.keys() if a[k]!=b[k])}

def original_capture(folder,proof,root):
    folder=Path(folder).resolve(strict=True)
    if file_hash(folder/"manifest.json")!=proof["capture_manifest_sha256"]:raise ValueError("Original R30 capture manifest differs")
    m=load_manifest(folder)
    if Path(m["root"]).resolve()!=root or m["profile_sha256"]!=proof["profile_sha256"]:
        raise ValueError("Original R30 capture identity differs")
    raw=(root/m["destination"]).resolve(strict=True)
    if not raw.is_relative_to((root/"Save").resolve()) or file_hash(raw)!=proof["capture_sha256"]:
        raise ValueError("Original R30 live TSV differs")
    data=(folder/"saved_rows.json").read_bytes()
    if digest(data)!=proof["capture_inventory_sha256"] or digest(data)!=m["saved_inventory_sha256"]:
        raise ValueError("Original R30 capture inventory differs")
    return m,json.loads(data)

def same_r30_scores(xml,m,r):
    bykey={s.score_key:s for s in xml};prior=m["prior_score_hashes"]
    extras={s["score_key"]:s for s in r["unmatched_new_scores"]}
    linked={x["score_key"]:x for x in r["rows"] if x.get("score_key")}
    expected=set(prior)|set(extras)|set(linked)
    if len(bykey)!=len(xml) or set(bykey)!=expected:raise ValueError("Post-R30 full saved score inventory changed")
    if any(r30.score_hash(bykey[k])!=h for k,h in prior.items()):raise ValueError("Pre-R30 saved scores changed")
    if any(r30.encode(bykey[k].to_dict())!=r30.encode(v) for k,v in extras.items()):raise ValueError("R30 unmatched score evidence changed")
    for k,v in linked.items():
        t=bykey[k]
        if t.chart_key!=v["queue"]["chart_key"] or rate_key(t.rate)!=rate_key(v["queue"]["rate"]) or t.date_time!=v["date_time"] or t.wife_score!=v["raw_accuracy"] or t.grade!=v["grade"]:
            raise ValueError("R30 linked score identity changed")
    return len(bykey)

def equivalent_capture(old_rows,new_rows,old_proof,new_proof):
    diff=inventory_delta(old_rows,new_rows)
    if any(diff.values()):raise ValueError("R30 rating inventory changed: "+str({k:len(v) for k,v in diff.items()}))
    for k in ("reconstructed","live","scores","saved_scores","excluded_not_installed","selection_variants","equivalent_pb_ties"):
        if old_proof[k]!=new_proof[k]:raise ValueError("R30 rating proof differs: "+k)
    if any(new_proof["live_errors"].values()) or not new_proof["live_pb_identity_proven"]:
        raise ValueError("Exact refreshed live rating parity required")
    return {"method":"fresh_capture_exact_r30_rating_inventory","original_profile_sha256":old_proof["profile_sha256"],
            "current_profile_sha256":new_proof["profile_sha256"],"original_capture_sha256":old_proof["capture_sha256"],
            "current_capture_sha256":new_proof["capture_sha256"],"inventory_delta":diff}

def rebased_capture(old_rows,new_rows,old_proof,new_proof,diagnostic):
    if diagnostic.get("kind")!=KIND or diagnostic.get("diagnostic")!="baseline_binding":
        raise ValueError("Expected explicit R31 baseline diagnostic")
    checks=diagnostic["checks"]
    if not all(checks[k] for k in ("capture_profile_path_matches","config_profile_path_matches","profile_guid_matches","engine_matches","installed_keys_match")):
        raise ValueError("Diagnostic installation or profile identity differs")
    if diagnostic["profile_hashes"]["r30_capture"]!=old_proof["profile_sha256"]:
        raise ValueError("Diagnostic original profile differs")
    diff=inventory_delta(old_rows,new_rows)
    if diff!=diagnostic["rating_inventory_delta"]:
        raise ValueError("Rating inventory delta changed since diagnostic; regenerate and review")
    if not any(diff.values()):raise ValueError("No rating inventory change; use equivalent capture")
    if diff["removed"]:raise ValueError("Removed rating scores require separate investigation")
    if any(new_proof["live_errors"].values()) or not new_proof["live_pb_identity_proven"] or new_proof["live"]!=new_proof["reconstructed"]:
        raise ValueError("Exact refreshed live rating parity required")
    a={r["score_key"]:r for r in old_rows};b={r["score_key"]:r for r in new_rows}
    for k in diff["changed"]:
        if any(a[k][field]!=b[k][field] for field in ("chart_key","rate")):
            raise ValueError("Existing score chart/rate identity changed: "+k)
    return {"method":"explicit_post_r30_rebase","original_profile_sha256":old_proof["profile_sha256"],
            "diagnostic_profile_sha256":diagnostic["profile_hashes"]["disk"],
            "current_profile_sha256":new_proof["profile_sha256"],
            "original_capture_sha256":old_proof["capture_sha256"],"current_capture_sha256":new_proof["capture_sha256"],
            "inventory_delta":diff,"added_rows":[b[k] for k in diff["added"]],
            "changed_rows":[{"score_key":k,"fields":sorted(field for field in a[k].keys()|b[k].keys() if a[k].get(field)!=b[k].get(field)),
                             "before":a[k],"after":b[k]} for k in diff["changed"]],
            "rating_before_rebase":old_proof["reconstructed"],"rating_after_rebase":new_proof["reconstructed"],
            "rating_delta_since_r30":r30.delta(new_proof["reconstructed"],old_proof["reconstructed"]),
            "r30_metrics_unchanged":True,
            "notes":"New baseline only; no R30 outcomes or forecasts are rewritten. Diagnostic binds changed score IDs, not earlier values of changed fields."}

def baseline_diagnostic(a):
    r=bound_json(a.r30_report,R30_SHA);m,_=r30.load(a.r30_folder);proof=r["rating"]["live_proof"]
    with exclusive(update_lock(a.db)),readonly(a.db,check=True) as db:
        db.execute("BEGIN");config,root,engine,sha=lib.config_root(a.db)
        p=metadata(db,"profile");path=Path(p["native_profile"]).resolve(strict=True)
        old,rows=original_capture(a.rating_folder,proof,root)
        h=file_hash(path);native=cache_metadata(root);xml,_=read_baseline_scores(path);current,_=reconstruct(xml,set(native))
        diff=inventory_delta(rows,current)
        try:count=same_r30_scores(xml,m,r);full={"same":True,"count":count}
        except ValueError as e:full={"same":False,"reason":str(e)}
        checks={"published_hash_matches_disk":p["profile_sha256"]==h,"capture_hash_matches_disk":old["profile_sha256"]==h,
                "capture_profile_path_matches":Path(old["profile_path"]).resolve()==path,
                "config_profile_path_matches":Path(config["profile"]).resolve()==path,
                "profile_guid_matches":p["avatar_guid"]==old["expected_profile_guid"],
                "engine_matches":sha==m["engine_sha256"],"installed_keys_match":sorted(native)==m["installed_keys"]}
        if file_hash(path)!=h:raise ValueError("Profile changed during diagnostic")
        return {"kind":KIND,"diagnostic":"baseline_binding","checks":checks,
                "profile_hashes":{"disk":h,"published":p["profile_sha256"],"r30_capture":old["profile_sha256"]},
                "rating_inventory_delta":diff,"full_saved_score_check":full,
                "same_rating_inventory":not any(diff.values()),
                "notes":"Read-only diagnostic; no gain authorization. Fresh capture required if profile bytes differ."}

def prepare(a):
    if a.output.exists() or a.folder.exists():raise FileExistsError("New report and session folder required")
    r=bound_json(a.r30_report,R30_SHA);r29=bound_json(a.r29_report,r30.R29_SHA);r23=bound_json(a.recommendations,R23_SHA)
    if r["kind"]!=r30.KIND or not r["passed"] or not r29["passed"] or not r23["passed"]:raise ValueError("Previous experiment evidence differs")
    m,diag=diagnose(a.r30_folder,r)
    hist,hcounts=historical(a,m)
    print("Historical positive witnesses:",hcounts,flush=True)
    analyzer=Analyzer(a.analyzer);r26=bound_json(a.r26_report,R26_SHA)
    if analyzer.proof!=r26["analyzer"]:raise ValueError("Analyzer differs from R26")
    dbhash=file_hash(a.db);checks=[];evidence=[];feedback=[];rows=[];entries=[]
    original_cases=r23["cases"]["hybrid_both"]["recommendations"]
    with exclusive(update_lock(a.db)),readonly(a.db,check=True) as db:
        db.execute("BEGIN");config,root,engine,sha=lib.config_root(a.db);native=cache_metadata(root)
        scores,prepared,proof,path,token,verify=reconcile(db,root,config,sha,a.rating_folder,native=native)
        if sha!=m["engine_sha256"] or str(root)!=m["root"] or str(path)!=m["profile_path"] or sorted(native)!=m["installed_keys"]:
            raise ValueError("Post-R30 installation or profile identity changed")
        xml,_=read_baseline_scores(path);prior={s.score_key:r30.score_hash(s) for s in xml}
        old_proof=r["rating"]["live_proof"]
        if proof==old_proof:
            if a.rebase_diagnostic is not None:raise ValueError("Rebase diagnostic supplied but original capture unchanged")
            baseline_binding={"method":"original_r30_capture"}
        else:
            if a.original_rating_folder is None:raise ValueError("Fresh capture requires --original-rating-folder")
            _,old_rows=original_capture(a.original_rating_folder,old_proof,root)
            if a.rebase_diagnostic is None:
                baseline_binding=equivalent_capture(old_rows,scores,old_proof,proof)
                baseline_binding["saved_scores_verified"]=same_r30_scores(xml,m,r)
            else:
                dh=file_hash(a.rebase_diagnostic);diagnostic=json.loads(a.rebase_diagnostic.read_text(encoding="utf-8"))
                baseline_binding=rebased_capture(old_rows,scores,old_proof,proof,diagnostic)
                baseline_binding["diagnostic_sha256"]=dh
                # Extra full saved score keys (including uninstalled charts)
                # remain visible. Never silently permit missing old scores.
                bykey={t.score_key:t for t in xml}
                expected=set(m["prior_score_hashes"])|{t["score_key"] for t in r["unmatched_new_scores"]}|{t["score_key"] for t in r["rows"] if t.get("score_key")}
                if not expected<=bykey.keys():raise ValueError("Post-R30 full saved score inventory removed records")
                baseline_binding["full_saved_score_delta"]={"added":sorted(bykey.keys()-expected),
                    "changed_pre_r30":sorted(k for k,h in m["prior_score_hashes"].items() if r30.score_hash(bykey[k])!=h)}
                if set(baseline_binding["full_saved_score_delta"]["added"])!=set(baseline_binding["inventory_delta"]["added"]):
                    raise ValueError("Unexpected additional saved score inventory change")
                if file_hash(a.rebase_diagnostic)!=dh:raise ValueError("Rebase diagnostic changed")
        if len(prior)!=len(xml):raise ValueError("Duplicate score keys")
        played={s.chart_key for s in xml}|{s["chart_key"] for s in m["prior_rows"]}
        grids,_,_,_=current_grids(a.db,root,config,sha,native=native,use_live_geometry=True)
        grid=digest(lib.encode(sorted((cid,v) for cid,(_,v) in grids.items())))
        library=r30.library_index(db)
        for e,row in zip(m["entries"],r["rows"]):
            c=e["queue"]
            if c!=row["queue"] or row["index"]!=e["index"]:raise ValueError("R30 row ordering differs")
            geom,anchors,check,gproof=r30.prepare_frozen_geometry(root,tuple(e["item"]),e["geometry"],e,sha)
            ex=extract(analyzer,geom,c["rate"]);checks.append(check)
            evidence.append({"chart_key":c["chart_key"],"title":c["title"],"rate":c["rate"],
                             "outcome":row["outcome"],"exposure":ex,"geometry_verification":gproof,
                             "historical_support":historical_support(ex,hist)})
        for c in original_cases:
            if c["title"] not in FEEDBACK:continue
            f={"chart_key":c["chart_key"],"title":c["title"],"rate":c["rate"],"reported_difficulty":FEEDBACK[c["title"]],
               "outcome":None,"notes":"R23 qualitative feedback, not observed completion/abandonment."}
            if c["chart_id"] in grids:
                try:
                    item,v=grids[c["chart_id"]]
                    if item[2]!=c["chart_key"] or grid_at(v,c["rate"])!=c["msds"]:raise ValueError("R23 geometry or MSD differs")
                    commands,check=prepare_group(root,item,v,[({"analysis_rate":c["rate"]},.93)])
                    ex=extract(analyzer,commands[0]["rows"],c["rate"]);check();checks.append(check)
                    f.update(exposure=ex,historical_support=historical_support(ex,hist))
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError,RuntimeError,NotImplementedError) as exc:f["exposure_unavailable"]=str(exc)
            else:f["exposure_unavailable"]="current grid not admitted"
            feedback.append(f)
        if len(feedback)!=4:raise ValueError("Four R23 feedback charts required")
        excluded={e["chart_key"] for e in evidence}|{e["chart_key"] for e in original_cases}|played
        pool=[c for c in r29["search"]["cohorts"]["library"]["rows"] if c.get("admitted")]
        if len(pool)!=58:raise ValueError("R29 admitted cohort differs")
        cache={};candidate_geometry={}
        with NativeMinaService(a.db,dict(config,mina527_cache=False),engine=engine,timeout=60) as service:
            for c in pool:
                row=dict(c,admitted=False);cid=c["chart_id"];rate=c["rate"];key=c["chart_key"]
                if key in excluded:row["r31_reason"]="previously played or previous experiment"
                elif cid not in grids:row["r31_reason"]="current geometry not admitted"
                else:
                    try:
                        item,v=grids[cid]
                        if item[2]!=key or grid_at(v,rate)!=c["msds"]:raise ValueError("R29 MSD or chart identity differs")
                        commands,check=prepare_group(root,item,v,[({"analysis_rate":rate},.93)])
                        geom=commands[0]["rows"];anchors=raw_mapping(root,item,v,geom)
                        n=sum(m.bit_count() for m,t in geom)
                        if n!=len(anchors) or n!=c["risk"]["heads"]:raise ValueError("R29 head count differs")
                        ex=extract(analyzer,geom,rate)
                        scenario=completion_scenario(dict(chart_key=key,exposure=ex),evidence)
                        g=gain(service,root,grids,prepared,{"chart_id":cid,"chart_key":key,"analysis_rate":rate},None,c["models"]["supported"]["distribution"],cache,checks)
                        check();checks.append(check)
                        value=g["expected_gain"]
                        ok=g["complete_domain"] and value is not None and value>0
                        row.update(exposure=ex,completion=scenario,historical_support=historical_support(ex,hist),
                                   original_r29_gain=c["gain"]["expected_gain"],gain=g,admitted=ok,
                                   gain_per_attempt=None if value is None else {"unadjusted_conditional":value,
                                     "global_scenario":scenario["global_scenario"]*value,"local_scenario":scenario["local_scenario"]*value},
                                   r31_reason=None if ok else "unresolved or nonpositive current gain")
                        candidate_geometry[(key,rate_key(rate))]=(item,v,n,digest(r30.encode(sorted((i,l,t) for (i,l),t in anchors.items()))))
                    except (OSError,ValueError,KeyError,TypeError,ArithmeticError,RuntimeError,NotImplementedError,IndexError) as exc:row["r31_reason"]=str(exc)
                rows.append(row)
        queue=select_queue(rows)
        for i,c in enumerate(queue,1):
            item,v,n,anchor=candidate_geometry[(c["chart_key"],rate_key(c["rate"]))];meta=library[c["chart_id"]]
            q={"chart_id":c["chart_id"],"chart_key":c["chart_key"],"title":c["title"],"rate":c["rate"],"msd":c["msds"]["Overall"],
               "mode":c["mode"],"point":c["models"]["supported"]["point"],"completion":c["completion"],"gain":c["gain"]["expected_gain"],"gain_per_attempt":c["gain_per_attempt"]}
            entries.append({"index":i,"queue":q,"forecast":c,"item":list(item),"geometry":v,
                "library_metadata":{k:meta.get(k) for k in ("title","pack","difficulty","description","variant_key","chart_key","chart_id")},
                "heads":n,"anchor_sha256":anchor})
        for check in checks:check()
        final_grids,_,_,_=current_grids(a.db,root,config,sha,native=native,use_live_geometry=True)
        if digest(lib.encode(sorted((cid,v) for cid,(_,v) in final_grids.items())))!=grid:raise ValueError("Current grid snapshot changed")
        analyzer.verify();verify()
        if baseline_binding["method"]!="original_r30_capture":original_capture(a.original_rating_folder,old_proof,root)
        if a.rebase_diagnostic is not None and file_hash(a.rebase_diagnostic)!=baseline_binding["diagnostic_sha256"]:raise ValueError("Rebase diagnostic changed")
        if file_hash(a.db)!=dbhash or file_hash(a.r30_report)!=R30_SHA or file_hash(a.r29_report)!=r30.R29_SHA or file_hash(a.recommendations)!=R23_SHA or file_hash(a.r26_report)!=R26_SHA or file_hash(a.r26_cache)!=R26_CACHE_SHA or file_hash(a.r25_cache)!=r26["r25_cache_sha256"] or file_hash(a.r30_folder/"frozen.json")!=diag["manifest_sha256"] or r30.journal(a.r30_folder,m,diag["manifest_sha256"])[1]!=diag["journal_sha256"]:
            raise ValueError("R31 source evidence changed")
        manifest={"kind":KIND,"report_sha256":r30.R29_SHA,"r30_report_sha256":R30_SHA,"frozen_at":r30.now(),"root":str(root),"profile_path":str(path),
                  "engine_sha256":sha,"installed_keys":sorted(native),"rating":proof,"grid_fingerprint":grid,
                  "prior_score_hashes":prior,"prior_rows":scores,"entries":entries,"pareto_comparison":r["pareto_comparison"]}
    ledger_append(a.ledger,{"id":"r23:"+R23_SHA,"kind":"qualitative_feedback","rows":[{k:f[k] for k in ("chart_key","title","rate","reported_difficulty","outcome","notes")} for f in feedback]})
    ledger_hash=ledger_append(a.ledger,{"id":"r30:"+diag["manifest_sha256"]+":"+diag["journal_sha256"],"kind":"first_attempts",
                          "source_report_sha256":R30_SHA,"rows":diag["rows"],"exposure":[{k:e[k] for k in ("chart_key","title","rate","outcome","exposure")} for e in evidence]})
    n=len(evidence);completed=sum(x["outcome"]=="completed" for x in evidence)
    # LOO descriptive check, not a new independent validation.
    loo=[{"chart_key":x["chart_key"],"outcome":x["outcome"],"scenario":completion_scenario(x,evidence)} for x in evidence]
    result={"kind":KIND,"passed":True,"r30_diagnostic":diag,"historical_witnesses":hcounts,"r23_feedback":feedback,"r30_attempts":evidence,
            "completion_observed":{"started":n,"completed":completed,"fraction":completed/n},"completion_loo":loo,
            "completion_loo_brier":{k:mean((v["scenario"][k]-(v["outcome"]=="completed"))**2 for v in loo) for k in ("global_scenario","local_scenario")},
            "exposure_by_outcome":compare_exposure(evidence),
            "ledger_sha256":ledger_hash,"rating":proof,"baseline_binding":baseline_binding,"grid_charts":len(grids),"candidate_pool":len(pool),
            "admitted":sum(c["admitted"] for c in rows),"candidate_reasons":dict(Counter(c["r31_reason"] or "admitted" for c in rows)),
            "rows":rows,"prospective_queue":[e["queue"] for e in entries],
            "notes":"No comfort optimization. Frozen R29 shortlist and distributions, current rating and geometry checked; original R29 per-candidate geometry hashes were not exported, so identical MSD/head totals are not proof of exact old geometry. No full-library rescan or retraining. Completion scenario experimental; R30 timestamps not reassigned."}
    r30.dump(a.output,result)
    if entries:
        manifest["preparation_sha256"]=file_hash(a.output);manifest["ledger_sha256"]=ledger_hash
        a.folder.mkdir(parents=True,exist_ok=False);r30.dump(a.folder/"frozen.json",manifest)
        h=file_hash(a.folder/"frozen.json");write_new(a.folder/"frozen.sha256",h.encode("ascii"))
        print("R31 frozen:",h)
        for e in entries:print(e["index"],e["queue"]["title"],e["queue"]["rate"],e["queue"]["mode"],e["library_metadata"])
    else:print("No new candidate with positive supported gain; no session created")
    return result

def load(folder):
    p=folder/"frozen.json";h=file_hash(p)
    if (folder/"frozen.sha256").read_text(encoding="ascii").strip()!=h:raise ValueError("Frozen R31 manifest changed")
    m=json.loads(p.read_text(encoding="utf-8"))
    if m["kind"]!=KIND or m["report_sha256"]!=r30.R29_SHA or m["r30_report_sha256"]!=R30_SHA or not 1<=len(m["entries"])<=12 or len({e["queue"]["chart_key"] for e in m["entries"]})!=len(m["entries"]):
        raise ValueError("Invalid R31 manifest")
    return m,h

def rating_rows(rows):
    return r30.PreparedGain(rows,r30.selection_variants(rows)).before

def rebuild_pbs(rows):
    # Same saved-load PB rule as reconstruct, including invalid and CC
    # competitors. Copy every row, never change the manifest or live rows.
    out=[dict(r,pb=False) for r in rows];groups=defaultdict(list);keys=set()
    for r in out:
        if r["score_key"] in keys:raise ValueError("Duplicate mixed-baseline score")
        keys.add(r["score_key"]);groups[(r["chart_key"],rate_key(r["rate"]))].append(r)
    for rs in groups.values():
        top=[r for r in rs if r["goal"]==max(x["goal"] for x in rs)]
        if len(top)>1:
            sig={(r["calc_version"],r["valid"],r["no_cc"],r["failed"],tuple(r["values"][k] for k in r30.SKILLS)) for r in top}
            if len(sig)!=1:raise NotImplementedError("Ambiguous counterfactual PB: "+top[0]["chart_key"])
        min(top,key=lambda r:r["score_key"])["pb"]=True
    return out

def frozen_recovery(m,root,scores,old,changed,installed,original_folder):
    proof=m["rating"];frozen=m["prior_rows"];prior=m["prior_score_hashes"]
    _,captured=original_capture(original_folder,proof,root)
    if any(inventory_delta(captured,frozen).values()):raise ValueError("Original capture and frozen rating rows differ")
    if not proof["live_pb_identity_proven"] or any(proof["live_errors"].values()) or proof["live"]!=proof["reconstructed"]:
        raise ValueError("Frozen live rating proof not exact")
    if any(inventory_delta(frozen,rebuild_pbs(frozen)).values()):raise ValueError("Frozen PB reconstruction differs")
    before=rating_rows(frozen)
    if before!=proof["reconstructed"]:raise ValueError("Frozen rating differs from original live proof")
    current_old,_=reconstruct(old,installed)
    a={r["score_key"]:r for r in frozen};b={r["score_key"]:r for r in current_old}
    diff=inventory_delta(frozen,current_old)
    if diff["added"] or diff["removed"]:raise ValueError("Prior installed rating inventory membership changed")
    details=[]
    for k in diff["changed"]:
        if any(a[k][field]!=b[k][field] for field in ("chart_key","rate")):
            raise ValueError("Prior score chart/rate identity changed: "+k)
        fields=sorted(f for f in a[k].keys()|b[k].keys() if a[k].get(f)!=b[k].get(f))
        details.append({"score_key":k,"fields":fields,"before":a[k],"after":b[k]})
    current_bykey={r["score_key"]:r for r in scores}
    current_old_rating=rating_rows(current_old)
    if len(current_bykey)!=len(scores):raise ValueError("Duplicate current rating row")
    def rate_selected(selected):
        keys=[s.score_key for s in selected]
        if len(set(keys))!=len(keys) or any(k in prior or k not in current_bykey for k in keys):
            raise ValueError("Selected score is not a unique new installed rating row")
        return rating_rows(rebuild_pbs(frozen+[current_bykey[k] for k in keys]))
    def verify():
        _,again=original_capture(original_folder,proof,root)
        if any(inventory_delta(again,frozen).values()):raise ValueError("Original frozen rating evidence changed")
    verify()
    field_counts=Counter(f for d in details for f in d["fields"])
    report={"method":"explicit_frozen_baseline_counterfactual","strict_old_score_hash_parity":not changed,
            "changed_full_score_count":len(changed),"changed_full_score_keys":sorted(changed),
            "changed_rating_row_count":len(details),"changed_rating_fields":dict(field_counts),
            "changed_rating_rows":details,
            "changed_full_hash_without_rating_row_difference":sorted(set(changed)-set(diff["changed"])),
            "frozen_rating":before,"current_old_only_rating":current_old_rating,
            "old_score_change_delta":r30.delta(current_old_rating,before),
            "all_new_scores_delta_on_current_old_baseline":r30.delta(rating_rows(scores),current_old_rating),
            "notes":"Original full-score payloads were not retained, so non-rating hash differences cannot be classified by field. Marginal and linked joint gains use frozen old rating rows and current saved new rows with recomputed PBs; not proof of the historical live gain at each attempt. Whole session delta includes old-record changes."}
    return before,rate_selected,report,verify

def audit(a):
    resolver=None
    if a.recover_frozen_baseline:
        if a.original_rating_folder is None:raise ValueError("Recovery requires --original-rating-folder")
        def resolver(m,root,scores,old,changed,installed):
            return frozen_recovery(m,root,scores,old,changed,installed,a.original_rating_folder)
    elif a.original_rating_folder is not None:
        raise ValueError("Audit original capture requires --recover-frozen-baseline")
    result=r30.audit(a,manifest_loader=load,baseline_resolver=resolver);m,h=load(a.folder)
    result["kind"]=KIND;result["preparation_sha256"]=m["preparation_sha256"]
    started=[r for r in result["rows"] if r["outcome"]!="not_started"]
    if started:
        result["completion_metrics"]={"n":len(started),"observed":mean(r["outcome"]=="completed" for r in started),
             "brier":{k:mean((r["queue"]["completion"][k]-(r["outcome"]=="completed"))**2 for r in started) for k in ("global_scenario","local_scenario")},
             "mean_scenario":{k:mean(r["queue"]["completion"][k] for r in started) for k in ("global_scenario","local_scenario")}}
        # Only verified linked scores or documented unsaved non-completion
        # can enter this separate gain-per-attempt comparison.
        evaluable=[r for r in started if r["status"]=="matched_completed" or (r["status"]=="no_saved_score" and r["outcome"] in ("failed","abandoned"))]
        actual=[r["actual_marginal_gain"]["Overall"] if r["status"]=="matched_completed" else 0. for r in evaluable]
        result["attempt_gain_metrics"]={"n":len(evaluable),"mean_actual":mean(actual) if actual else None,
             "mae":{k:mean(abs(r["queue"]["gain_per_attempt"][k]-y) for r,y in zip(evaluable,actual)) if actual else None for k in ("unadjusted_conditional","global_scenario","local_scenario")}}
    ledger_hash=ledger_append(a.ledger,{"id":"r31:"+h+":"+result["journal_sha256"],"kind":"first_attempts",
                   "manifest_sha256":h,"journal_sha256":result["journal_sha256"],
                   "rows":[{k:r[k] for k in ("index","queue","outcome","difficulty","note","status")} for r in result["rows"]]})
    result["ledger_sha256"]=ledger_hash
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="cmd",required=True)
    f=sub.add_parser("prepare")
    for k in ("db","r30-report","r30-folder","r29-report","recommendations","r26-report","r26-cache","r25-cache","analyzer","rating-folder","folder","ledger","output"):
        f.add_argument("--"+k,type=Path,required=True)
    f.add_argument("--original-rating-folder",type=Path)
    f.add_argument("--rebase-diagnostic",type=Path,help="Explicitly adopt a fresh baseline with the reviewed rating inventory delta")
    b=sub.add_parser("diagnose-baseline")
    for k in ("db","r30-report","r30-folder","rating-folder","output"):b.add_argument("--"+k,type=Path,required=True)
    d=sub.add_parser("diagnose")
    for k in ("r30-report","r30-folder","output"):d.add_argument("--"+k,type=Path,required=True)
    for cmd in ("start","finish","skip"):
        c=sub.add_parser(cmd);c.add_argument("--folder",type=Path,required=True)
        if cmd=="finish":
            c.add_argument("--status",choices=r30.STATUSES[:3],required=True)
            c.add_argument("--difficulty",choices=DIFFICULTIES,default="unknown")
        if cmd!="start":c.add_argument("--note",default="")
    c=sub.add_parser("audit")
    for k in ("db","rating-folder","folder","output","ledger"):c.add_argument("--"+k,type=Path,required=True)
    c.add_argument("--recover-frozen-baseline",action="store_true",help="Explicitly evaluate new attempts on the original frozen rating rows; disclose old-score drift")
    c.add_argument("--original-rating-folder",type=Path)
    a=p.parse_args()
    if a.cmd=="prepare":
        if a.output.exists() or a.folder.exists():raise FileExistsError("New report and session folder required")
        try:prepare(a);return 0
        except (OSError,ValueError,KeyError,TypeError,ArithmeticError,RuntimeError,NotImplementedError) as e:
            if not a.output.exists():r30.dump(a.output,{"kind":KIND,"passed":False,"reason":str(e)})
            print("R31 preparation failed:",str(e));return 1
    if a.cmd=="diagnose-baseline":
        result=baseline_diagnostic(a);r30.dump(a.output,result);print(json.dumps(result,indent=2));return 0
    if a.cmd=="diagnose":
        _,result=diagnose(a.r30_folder,bound_json(a.r30_report,R30_SHA));r30.dump(a.output,result)
        for r in result["rows"]:
            if r["status"]=="outside_attempt_window":print(r["title"],"start",r["start"],"score",r["score_time"],"finish",r["end"],"delta start/end",r["seconds_after_start"],r["seconds_after_finish"])
        return 0
    if a.cmd!="audit":r30.record(a,manifest_loader=load);return 0
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a)
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError,RuntimeError,NotImplementedError) as e:r={"kind":KIND,"passed":False,"reason":str(e)}
    r30.dump(a.output,r);print("R31 audit:",r["passed"]);return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
