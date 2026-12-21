"""Audit native527 below the current Tracker counterfactual gate, without lifting it.

Distinguish native worker response, saved XML vector, and actual game score
eligibility. Native response alone does not prove score publication parity.
"""
import argparse
from collections import Counter,defaultdict
import json
from pathlib import Path
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_insights import clean_model_score
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from . import native_mina_live_geometry as live
from . import native_mina_legacy_overlay as overlay
from .native_mina_desktop_gain import (prepare_baseline,current_grids,personal_rows,installed_token,
    verify_primary_records)
from .native_mina_execution_filter import exclusions
from .native_mina_gain_batch import prepare_group
from .native_mina_service import NativeMinaService,commands_for
from .native_mina_perf import validate
from .native_mina_audit import verify_info
from .native_mina_export import SKILLS,f32,digest,write_new

BOUNDARY=f32(.8)
GOALS=(.5,.6,.7,.75,.79,.7999,.8,.8001,.81,.85,.8999,.9,.9001,.93,.965)
TOLERANCE=.01


def band(goal):
    if goal<=0:return "nonpositive"
    if goal<f32(.6):return "0_to_60"
    if goal<f32(.7):return "60_to_70"
    if goal<BOUNDARY:return "70_to_80"
    if goal==BOUNDARY:return "exact_80"
    return "above_80"


def score_inventory(scores,prepared):
    selected=[{s["score_key"] for group in v.values() for s in group} for v in prepared.variants]
    groups=defaultdict(Counter)
    for s in scores:
        if s["goal"]>BOUNDARY:continue
        c=groups[band(s["goal"])]
        eligible=s["calc_version"]==527 and s["valid"] and s["no_cc"] and not s["failed"]
        c["scores"]+=1
        if eligible:c["eligible_527_no_cc"]+=1
        if s["pb"]:c["pb"]+=1
        if s.get("ssr_source")=="xml_loader_default_zero":c["xml_default_zero"]+=1
        elif any(s["values"][k]>0 for k in SKILLS):c["explicit_positive_ssr"]+=1
        else:c["explicit_zero_ssr"]+=1
        if all(s["score_key"] in v for v in selected):c["selected_in_all_variants"]+=1
        if any(s["score_key"] in v for v in selected):c["selected_in_any_variant"]+=1
        if eligible and s["pb"] and s["values"]["Overall"]>0:c["eligible_positive_pb"]+=1
    return {k:dict(v) for k,v in groups.items()}


def probe(service,rows,rate,goal):
    command=commands_for(rows,[{"command":"ssr","rate":rate,"goals":[goal]}])[0]
    # Use uncached validated transport so low-domain errors cannot be
    # mistaken for a missing cache hit or poison the existing engine cache.
    info,result=service._transport(service.engine,[{"command":"info"},command])
    verify_info(info)
    if "error" in result:
        return {"status":"engine_rejected","goal":f32(goal),"error":str(result["error"])}
    validate(command,result)
    answer=result["rows"][0]
    return {"status":"computed","goal":answer["goal"],"effective_goal":answer["effective_goal"],
            "values":answer["values"],"grind_scaler":answer["grind_scaler"]}


def parity(saved,result):
    if result["status"]!="computed":return {"status":"unavailable"}
    differences={k:result["values"][k]-saved["values"][k] for k in SKILLS}
    worst=max(map(abs,differences.values()))
    return {"status":"compared","errors":differences,"max_abs_error":worst,
            "within_tolerance":worst<=TOLERANCE}


def sample_scores(rows,by_key,limit=24):
    # One ChartKey per sample, favor low observed goals and cover bands.
    eligible=[p for p in rows if 0<by_key[p["score_key"]]["goal"]<=BOUNDARY]
    buckets=defaultdict(list)
    for p in sorted(eligible,key=lambda p:(by_key[p["score_key"]]["goal"],p["score_key"])):
        buckets[band(by_key[p["score_key"]]["goal"])].append(p)
    selected=[];seen=set()
    while len(selected)<limit and any(buckets.values()):
        for key in sorted(buckets):
            pool=buckets[key]
            while pool:
                p=pool.pop(0)
                if p["chart_key"] in seen:continue
                seen.add(p["chart_key"]);selected.append(p);break
            if len(selected)>=limit:break
    return selected


def audit(dbpath,coverage):
    before=file_hash(dbpath)
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=lib.config_root(dbpath);token=installed_token(root);native=cache_metadata(root)
        scores,prepared,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token)
        excluded,h=exclusions(db,root,path,proof["profile_sha256"],scores,coverage)
        snap={}
        grids,inventory,_,_=current_grids(dbpath,root,config,sha,native=native,snapshot=snap,use_live_geometry=True)
        by_key={s["score_key"]:s for s in scores}
        history=[p for p in personal_rows(db,grids,scores) if p["score_key"] not in excluded and clean_model_score(p)]
        low=sample_scores(history,by_key)
        representative={}
        for p in sorted(history,key=lambda p:(abs(p["wife"]-.93),p["score_key"])):
            skill=p.get("dominant")
            if skill in SKILLS[1:]:representative.setdefault(skill,p)
        probes=[];observed=[];checks=[]
        # Do not mutate cache configuration in Settings or rebuild the worker.
        with NativeMinaService(dbpath,dict(config,mina527_cache=False),engine=engine,timeout=30) as service:
            def geometry(p):
                s=by_key[p["score_key"]];item,v=grids[p["library_id"]]
                commands,check=prepare_group(root,item,v,[({"analysis_rate":s["rate"]},.93)],session=False)
                checks.append(check);check()
                return s,commands[0]["rows"],check
            for skill,p in sorted(representative.items()):
                print("Native low-domain probe:",skill,flush=True)
                s,rows,check=geometry(p)
                results=[probe(service,rows,s["rate"],g) for g in GOALS]
                check()
                probes.append({"skill":skill,"chart_key":s["chart_key"],"rate":s["rate"],
                               "msds":p["msds"],"results":results})
            for p in low:
                s,rows,check=geometry(p)
                result=probe(service,rows,s["rate"],s["goal"]);check()
                observed.append({"score_key":s["score_key"],"chart_key":s["chart_key"],
                                 "rate":s["rate"],"goal":s["goal"],"pb":s["pb"],
                                 "stored_values":s["values"],"source":s["ssr_source"],
                                 "worker":result,"parity":parity(s,result)})
            service._check()
        for check in checks:check()
        verify_primary_records(snap["path"],snap["ns"],snap["primary"],snap["token"])
        if overlay.load(dbpath,root,config,sha)!=snap["recovered"] or live.load(dbpath,root,config,sha)!=snap["live"]:raise ValueError("Geometry evidence changed")
        for x in excluded.values():
            if file_hash(Path(x["source_identity"]["source"]))!=x["source_identity"]["source_sha256"]:raise ValueError("Execution source changed")
        if installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"] or file_hash(coverage)!=h or file_hash(dbpath)!=before:raise ValueError("Profile or evidence changed")
    counts=defaultdict(Counter)
    for p in probes:
        for r in p["results"]:
            counts[str(r["goal"])][r["status"]]+=1
            if r["status"]=="computed":
                counts[str(r["goal"])]["all_zero" if not any(r["values"].values()) else "positive_axis"]+=1
    compared=[r for r in observed if r["parity"]["status"]=="compared"]
    controls_ok=bool(probes) and all(r["status"]=="computed" for p in probes for r in p["results"] if r["goal"]>=f32(.8001))
    return {"kind":"native527_low_accuracy_audit_v1","passed":controls_ok,
            "above_80_controls_ok":controls_ok,
            "reference_source":{"tag":"v0.75.1","repository":"etternagame/etterna",
                "score_manager_blob":"5a1ba2c0bd56cd7a902bd702010e5238b04b2526",
                "mina_calc_blob":"38b2c638110fff416c66b5afd2d29de9797984d8",
                "scope":"Reviewed recalc skips nonpositive and invalid goals; SSR wrapper caps high goal. Not a live gameplay or score publication proof."},
            "model_changed":False,"production_rating_changed":False,"gain_gate_changed":False,
            "profile_sha256":proof["profile_sha256"],"coverage_sha256":h,"engine_sha256":sha,
            "grid_charts":len(grids),"inventory_charts":inventory,
            "grid_fingerprint":digest(lib.encode(sorted((cid,v) for cid,(_,v) in grids.items()))),
            "saved_inventory":score_inventory(scores,prepared),"tolerance":TOLERANCE,
            "probe_counts":{k:dict(v) for k,v in counts.items()},"probes":probes,
            "eligible_linked_low_observations":sum(0<by_key[p["score_key"]]["goal"]<=BOUNDARY for p in history),
            "saved_comparisons":observed,"compared":len(compared),
            "within_tolerance":sum(r["parity"]["within_tolerance"] for r in compared),
            "live_publication_parity_proven":False,
            "notes":"Passing means the audit ran, not that low-domain support is accepted. Explicit stored SSRs differ from XML loader default zeros. Sampled local saved parity and uncached worker responses are not live Etterna score publication proof. No unsupported outcome assigned zero or counterfactual gate lifted."}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","coverage","output"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a.db,a.coverage)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:
        r={"kind":"native527_low_accuracy_audit_v1","passed":False,"reason":str(exc),"gain_gate_changed":False}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in r.items() if k not in ("probes","saved_comparisons")},indent=2))
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
