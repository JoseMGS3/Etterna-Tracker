"""Opt-in SSR Expected Gain, not Dan Gain and not a production model.

Bounded independent proxy shortlist, actual native projections, per-rate PB
mass and adaptive quadrature. No unsupported probability mass renormalized.
"""
import argparse
from collections import Counter,defaultdict
from datetime import datetime,timezone,timedelta
import json
import math
from pathlib import Path
from statistics import mean
from time import perf_counter
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_charts import recommend_options,local_simfile
from tracker.desktop_insights import timestamp,build_personal_model
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from . import native_mina_live_geometry as live
from . import native_mina_legacy_overlay as overlay
from .native_mina_desktop_gain import (prepare_baseline,current_grids,personal_rows,installed_token,
    verify_primary_records,cached_counterfactual,session_library_rows,grid_at,metadata,read_baseline_scores)
from .native_mina_gain_batch import prepare_group,run_commands
from .native_mina_service import NativeMinaService,commands_for
from .native_mina_export import f32,digest,write_new,SKILLS
from .native_mina_rating import rate_key
from .native_mina_probability_v2 import calibration,support,forecast,scenario_points,quantile,logit,logistic
from .native_mina_offset_backtest import hybrid
from .native_mina_accuracy_hybrid import target
from .native_mina_execution_filter import exclusions
from .native_mina_expected_gain import aggregate

MODES=("global","logit","local_recent")
DEPTHS=("quick","balanced","deep","adaptive")
CATEGORIES=("new_chart","new_rate","point_beats_pb","point_at_or_below_pb")
POLICY="native527_expected_gain_adaptive_v1"

def coverage_path(dbpath):
    return Path(dbpath).resolve().parent/"native527-execution-coverage.json"

def candidate_category(known,pb,goal):
    if pb is None:return "new_rate" if known else "new_chart"
    return "point_beats_pb" if f32(goal)>pb else "point_at_or_below_pb"

def balanced_shortlist(buckets,budget):
    """Round-robin the four opportunity types, then use spare capacity."""
    pools={k:sorted(buckets.get(k,[]),key=lambda x:x["_rank"]) for k in CATEGORIES}
    out=[];seen=set()
    while len(out)<budget and any(pools.values()):
        for k in CATEGORIES:
            while pools[k]:
                p=pools[k].pop(0)
                identity=(p["chart"]["chart_key"],rate_key(p["chart"]["analysis_rate"]))
                if identity not in seen:
                    seen.add(identity);out.append(p);break
            if len(out)>=budget:break
    return out

def shortlist(db,grids,equivalent,scores,prepared,model,cal,cutoff,a,budget,key,*,impact_audit=None,continuous=None,continuous_cal=None,fallback_only=False,playability=None,research=None,local_model=None,pre_allocation="diverse"):
    known={s["chart_key"] for s in scores}
    pbs={(s["chart_key"],rate_key(s["rate"])):s["goal"] for s in scores if s["pb"]}
    buckets=defaultdict(list);diag=Counter();seen=set()
    residuals=sorted(r["actual"]-r["goal"] for r in cal)
    logs=sorted(logit(r["actual"])-logit(r["goal"]) for r in cal)
    # Cheap tail proxy, NOT the actual probability or projected gain.
    q=residuals[int(.9*(len(residuals)-1))];lq=logs[int(.9*(len(logs)-1))]
    if continuous is not None:
        from .native_mina_continuous_accuracy import estimate_details
        if not support(continuous_cal,50,30):raise ValueError("Insufficient independent Continuous calibration")
        cq=sorted(r["actual"]-r["goal"] for r in continuous_cal)
        clq=sorted(logit(r["actual"])-logit(r["goal"]) for r in continuous_cal)
        cq=cq[int(.9*(len(cq)-1))];clq=clq[int(.9*(len(clq)-1))]
    policy=a.get("expected_playability","unrestricted")
    if playability is not None:
        from .native_mina_playability import assess,diverse
    if research:
        from .native_mina_personal_frontier import estimate as local_estimate
    terms=a["query"].casefold().split()
    rows,_=session_library_rows(db,key)
    for chart,source,search,plays in rows:
        g=grids.get(chart["chart_id"])
        if not g or g[0][0]!=source or any(t not in search for t in terms):continue
        linked=chart["chart_key"] in known
        if a["played"]=="played" and not linked or a["played"]=="unplayed" and linked:continue
        if chart["chart_key"] in equivalent:
            if chart["chart_key"] in seen:continue
            seen.add(chart["chart_key"])
        for r in range(a["min_rate"],a["max_rate"]+1,5):
            rate=r/100;values=grid_at(g[1],rate)
            if values["Overall"]>a.get("expected_max_msd",math.inf) or values["JackSpeed"]>a.get("expected_max_jack",math.inf):
                diag["manual_msd_limit"]+=1;continue
            dominant=max(SKILLS[1:],key=values.__getitem__)
            if values[dominant]<=0:diag["no_positive_dominant"]+=1;continue
            p=dict(chart,msd=values["Overall"],msds=values,dominant=dominant,analysis_rate=rate,
                analysis=None,plays=plays,known_chart_key=linked,msd_engine="native527",
                msd_comparison=g[1]["comparison"],msd_source_evidence=g[1].get("source_evidence"),
                msd_max_abs_error=g[1]["max_abs_error"])
            est=hybrid(model,dict(p,rate=rate));goal=target(est)
            source_model="v3"
            if goal is None and continuous is not None:
                details=estimate_details(continuous,dict(p,rate=rate))
                if details is not None:
                    goal=details["goal"];est={"maps":details["maps"],"median":goal}
                    source_model="continuous"
            if goal is None:
                diag["unsupported:"+dominant]+=1;continue
            if continuous is not None:diag["accuracy_source:"+source_model]+=1
            if fallback_only and source_model!="continuous":continue
            evidence=None
            if playability is not None:
                evidence=assess(playability,dict(p,rate=rate),policy)
                if not evidence["admitted"]:
                    diag["playability_rejected:"+evidence["reason"]]+=1;continue
                diag["playability_admitted:"+dominant]+=1
            pb=pbs.get((p["chart_key"],rate_key(rate)))
            local=None
            if research:
                local=local_estimate(local_model,dict(p,rate=rate),prepared.before,pb)
                if local is None:raise ValueError("Local and Challenge support disagree")
                if research in ("frontier","frontier_base") and local["witnesses"]<2:
                    diag["frontier_rejected:successful_witnesses"]+=1;continue
                diag["research_admitted:"+dominant]+=1
            if impact_audit is not None:
                from .native_mina_desktop_gain import impact_v3_candidate,impact_rank
                control=impact_v3_candidate(p,a,{"native":model})
                if control is not None and f32(control["target_accuracy"])!=f32(goal):
                    raise ValueError("Common-history Impact target differs from Expected point target")
                if control is not None and (pb is None or f32(goal)>pb):
                    impact_audit.append((impact_rank(control,prepared.before,a["pool"]),
                        {"chart":p,"estimate":est,"goal":goal,"pb":pb,
                         "category":candidate_category(linked,pb,goal)}))
            tail=min(1.,max(goal+(cq if source_model=="continuous" else q),logistic(logit(goal)+(clq if source_model=="continuous" else lq))))
            # Do not remove a candidate just because the point target is below
            # its PB. Proxy only limits the shortlist; all actual PB mass is
            # computed from the complete candidate-specific distribution.
            category=candidate_category(linked,pb,goal)
            headroom=sum(max(0.,values[k]-prepared.before[k]) for k in SKILLS[1:])
            diag["supported:"+category]+=1
            rank=(-headroom,-int(pb is None or f32(tail)>pb),-values[dominant],-tail,-goal,-est["maps"],p["chart_id"],rate)
            if evidence is not None:
                rank=(-headroom*evidence["observed_share"],-evidence["observed_share"],*rank[1:])
            if local is not None:
                rank=(-local["proxy"],-local["median"],-local["observed_share90"],*rank)
            bucket=buckets[(dominant,category) if evidence is not None else category]
            bucket.append({"chart":p,"estimate":est,"goal":goal,"pb":pb,"category":category,"_rank":rank,**({"accuracy_source":source_model} if continuous is not None else {}),**({"playability":evidence} if evidence is not None else {}),**({"local_research":local} if local is not None else {})})
            if len(bucket)>budget*4:
                bucket.sort(key=lambda x:x["_rank"]);del bucket[budget*2:]
    if playability is not None:
        from .native_mina_allocation import allocate
        return allocate([e for pool in buckets.values() for e in pool],budget,lambda e:e["_rank"],pre_allocation),diag
    return balanced_shortlist(buckets,budget),diag

def pb_mass(dist,pb):
    if pb is None:return None
    return math.fsum(w for v,w in dist if f32(v)>pb)

def choose_refinement(entries,mode,level):
    """Fixed heuristic, no assertion that omitted candidates cannot win."""
    previous=str(level)
    ranked=sorted((x for x in entries if previous in x["models"][mode]["levels"]),
                  key=lambda x:(-x["models"][mode]["levels"][previous]["expected_gain"],x["chart"]["chart_id"],x["chart"]["analysis_rate"]))
    if not ranked:return []
    count=max(1,(len(ranked)+1)//2) if level==5 else min(3,len(ranked))
    threshold=ranked[count-1]["models"][mode]["levels"][previous]["expected_gain"]
    selected=ranked[:count]
    # Refine up to a bounded extra quota near the selection boundary or
    # when a PB threshold is inside the central accuracy interval.
    for x in ranked[count:]:
        m=x["models"][mode];g=m["levels"][previous]["expected_gain"];pb=x["pb"]
        if threshold-g<=.003 or pb is not None and m["p10"]<=pb<=m["p90"]:
            selected.append(x)
        if len(selected)>=count+max(1,count//2):break
    return selected

def project_points(service,root,grids,prepared,entry,points,cache,checks,metrics=None):
    pb=entry["pb"]
    goals=sorted({f32(p["accuracy"]) for p in points if pb is None or f32(p["accuracy"])>pb})
    if any(g<=f32(.8) for g in goals):raise ValueError("Sampled improving goal outside native gain domain")
    ident=(entry["chart"]["chart_id"],rate_key(entry["chart"]["analysis_rate"]))
    t=perf_counter()
    if metrics is None:metrics=Counter()
    metrics["projection_requests"]+=1
    if ident not in cache:
        cache[ident]={"rows":None,"check":None,"projected":{}}
    state=cache[ident];projected=state["projected"]
    missing=[g for g in goals if g not in projected]
    if state["check"] is None or missing and state["rows"] is None:
        item,v=grids[ident[0]]
        base,check=prepare_group(root,item,v,[(entry["chart"],.93)],session=True,metrics=metrics)
        metrics["geometry_preparations"]+=1
        metrics["geometry_session_hits"]+=int(check.geometry_session_hit)
        rows=base[0]["rows"]
        # Keep exact per-goal projections even if serialized geometry is
        # evicted; bound this second request-local geometry store.
        for other in cache.values():
            if other is not state and sum(len(x["rows"]) for x in cache.values() if x["rows"] is not None)+len(rows)>300000:
                other["rows"]=None
        state["rows"]=rows;state["check"]=check
        checks.append(check)
    rows,check=state["rows"],state["check"]
    tick=perf_counter();check();metrics["projection_source_checks_seconds"]+=perf_counter()-tick
    metrics["new_request_goals"]+=len(missing)
    metrics["reused_request_goals"]+=len(goals)-len(missing)
    if missing:
        tick=perf_counter()
        commands=commands_for(rows,[{"command":"ssr","rate":entry["chart"]["analysis_rate"],"goals":missing}])
        metrics["projection_commands_seconds"]+=perf_counter()-tick
        tick=perf_counter()
        answers=run_commands(service,commands)[0]["rows"]
        metrics["projection_transport_seconds"]+=perf_counter()-tick
        metrics["projection_batches"]+=1
        if len(answers)!=len(missing):raise ValueError("Incomplete native SSR goals")
        tick=perf_counter()
        for g,row in zip(missing,answers):
            p,hit=cached_counterfactual(prepared,entry["chart"],g,row["values"],enabled=True)
            metrics["counterfactual_requests"]+=1
            metrics["counterfactual_hits"]+=int(hit)
            if p["status"]!="projected":raise ValueError("Unexpected native PB result")
            projected[g]={"gain":p["delta"]["Overall"],"effective_goal":row["effective_goal"],"selected":p["selected"]}
        metrics["counterfactual_seconds"]+=perf_counter()-tick
    tick=perf_counter();check();metrics["projection_source_checks_seconds"]+=perf_counter()-tick
    tick=perf_counter()
    result=aggregate(points,[projected[f32(p["accuracy"])] if f32(p["accuracy"]) in projected else
                      {"gain":0.,"effective_goal":None,"selected":False} for p in points])
    metrics["aggregation_seconds"]+=perf_counter()-tick
    result.update(new_engine_goals=len(missing),reused_goals=len(goals)-len(missing),elapsed_seconds=perf_counter()-t)
    return result

def domain_partition(dist,pb):
    """Keep mass with a known zero (not a PB), or a supported projection."""
    kept=[(v,w) for v,w in dist if (pb is not None and f32(v)<=pb) or f32(v)>f32(.8)]
    mass=math.fsum(w for _,w in kept)
    return ([(v,w/mass) for v,w in kept] if mass>0 else []),max(0.,1.-mass)

def run_level(service,root,grids,prepared,entry,mode,n,cache,checks,metrics=None):
    m=entry["models"][mode]
    dist,unknown=domain_partition(m["distribution"],entry["pb"])
    if not dist:raise ValueError("All mass outside native gain domain")
    result=project_points(service,root,grids,prepared,entry,scenario_points(dist,n),cache,checks,metrics)
    # Estimate only the known contribution to the expectation. Never label
    # omitted outcomes as zero rating changes. Preserve their probability.
    result["conditional_expected_gain"]=result["expected_gain"]
    result["unresolved_mass"]=unknown
    for k in ("expected_gain","positive_gain_mass","negative_gain_mass"):
        result[k]*=1-unknown
    for p in result["scenarios"]:p["probability"]*=1-unknown
    result["complete_domain"]=unknown<1e-12
    m["levels"][str(n)]=result

def screen_rank(entry):
    return (-entry["preliminary"]["expected_gain"],*entry["_rank"])

def best_rate(items):
    """Input must already be ordered by descending ranking score."""
    seen=set();out=[]
    for item in items:
        k=item["chart"]["chart_key"]
        if k not in seen:seen.add(k);out.append(item)
    return out

def support_diagnostics(history):
    from .native_mina_probability_backtest import split_first
    from tracker.desktop_insights import model_rate,estimate_personal
    out=[]
    for a,b in ((.6,.7),(.7,.8),(.8,1.)):
        train,test,_=split_first(history,a,b);model=build_personal_model(train)["native"];counts=Counter()
        for p in test:
            skill=p.get("dominant") or "unknown"
            if target(hybrid(model,p)) is not None:counts[skill+":supported"]+=1;continue
            pool=model.get(skill,{})
            cells=pool.get("by_rate",{}).get(model_rate(p["rate"]),[])
            reason="no_rate_cells" if not cells else "no_supported_difficulty"
            if skill in model and estimate_personal(pool,p["msds"][skill],p["rate"]) is not None:reason="target_gate"
            counts[skill+":"+reason]+=1
        out.append({"window":[a,b],"counts":dict(counts)})
    return out

_CALIBRATION_SESSION=None
def calibration_session(history,cutoff):
    global _CALIBRATION_SESSION
    # Full model inputs, not just profile date. Exclusion evidence is
    # independently revalidated before every use.
    if _CALIBRATION_SESSION is not None and _CALIBRATION_SESSION[0]==history and _CALIBRATION_SESSION[1]==cutoff:
        return (*_CALIBRATION_SESSION[2],True)
    from copy import deepcopy
    cal,inner=calibration(history,cutoff)
    model=build_personal_model(history)["native"]
    _CALIBRATION_SESSION=(deepcopy(history),cutoff,(cal,inner,model))
    return cal,inner,model,False

def run_locked(dbpath,db,a,coverage,modes,depth,budget,*,reference=False,seconds=55,freeze=False,audit_grid_identity=False,audit_factorial=False,fallback_only=False,research=None,pre_allocation="diverse",final_allocation="diverse"):
    fallback=a.get("expected_accuracy","v3")=="continuous"
    policy=a.get("expected_playability","unrestricted")
    from .native_mina_playability import POLICIES,training as playability_training,diverse
    if policy!="unrestricted" and (policy not in POLICIES or tuple(modes)!=("logit",) or audit_factorial):raise ValueError("Invalid experimental playability policy (Logit only)")
    if fallback and (tuple(modes)!=("logit",) or audit_factorial):raise ValueError("Continuous Fallback is experimental and Logit-only; factorial unavailable")
    if research:
        from .native_mina_personal_frontier import RESEARCH,train as local_train,blend
        if research not in RESEARCH or policy!="challenge" or not fallback or fallback_only or reference or audit_factorial:
            raise ValueError("Research requires Challenge, Continuous Logit and no reference/factorial")
    from .native_mina_allocation import POLICIES as ALLOCATIONS,allocate
    if pre_allocation not in ALLOCATIONS or final_allocation not in ALLOCATIONS:raise ValueError("Unknown allocation")
    if (pre_allocation!="diverse" or final_allocation!="diverse") and research!="frontier_base":raise ValueError("Allocation experiment requires frontier_base")
    if fallback_only and not fallback:raise ValueError("Fallback-only audit requires Continuous Fallback")
    if audit_factorial and (len(modes)!=1 or depth!="deep"):raise ValueError("Factorial needs one distribution and fixed 19 scenarios")
    start=perf_counter();phase_start=start;phases={};metrics=Counter()
    def mark(name):
        nonlocal phase_start
        now=perf_counter();phases[name]=now-phase_start;phase_start=now
    config,root,engine,sha=lib.config_root(dbpath);token=installed_token(root);native=cache_metadata(root)
    mark("configuration_inventory")
    scores,prepared,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token,
        session_key=(str(Path(dbpath).resolve()),sha))
    mark("baseline")
    prepared_before=prepared.metrics()
    excluded,coverage_hash=exclusions(db,root,path,proof["profile_sha256"],scores,coverage)
    mark("execution_coverage")
    snap={};use_live=a.get("gain_geometry","auto")=="auto"
    grids,inventory,equivalent,grid_diag=current_grids(dbpath,root,config,sha,native=native,session=True,snapshot=snap,use_live_geometry=use_live)
    grid_fingerprint=digest(lib.encode(sorted((cid,v) for cid,(_,v) in grids.items()))) if reference or audit_grid_identity else None
    mark("grids")
    history=[p for p in personal_rows(db,grids,scores) if p["score_key"] not in excluded]
    cutoff=max(t for p in history if (t:=timestamp(p.get("date_time"))) is not None)+timedelta(microseconds=1)
    mark("history")
    cal_start=perf_counter()
    cal,inner,model,cal_hit=calibration_session(history,cutoff)
    continuous=None;continuous_cal=None;continuous_inner=[]
    if fallback:
        from .native_mina_accuracy_support import calibration as source_calibration
        from .native_mina_continuous_accuracy import training
        pools,continuous_inner=source_calibration(history,cutoff)
        continuous_cal=pools["continuous"]
        if not support(continuous_cal,50,30):raise ValueError("Insufficient independent Continuous calibration")
        continuous=training(history)
    cal_seconds=perf_counter()-cal_start
    mark("calibration")
    if not support(cal,50,30):raise ValueError("Insufficient probability calibration")
    playability=playability_training(history) if policy!="unrestricted" else None
    impact_audit=[] if audit_factorial else None
    entries,diag=shortlist(db,grids,equivalent,scores,prepared,model,cal,cutoff,a,budget*2,(str(Path(dbpath).resolve()),sha,proof["profile_sha256"]),impact_audit=impact_audit,continuous=continuous,continuous_cal=continuous_cal,fallback_only=fallback_only,playability=playability,research=research,local_model=local_train(history) if research else None,pre_allocation=pre_allocation)
    mark("shortlist")
    impact_entries=[]
    if audit_factorial:
        seen=set()
        for _,e in sorted(impact_audit,key=lambda x:x[0]):
            key=e["chart"]["chart_key"]
            if key in seen:continue
            seen.add(key);impact_entries.append(e)
            if len(impact_entries)>=budget:break
    def identity(e):return (e["chart"]["chart_id"],e["chart"]["analysis_rate"])
    forecast_entries={identity(e):e for e in impact_entries}
    forecast_entries.update({identity(e):e for e in entries})
    impact_entries=[forecast_entries[identity(e)] for e in impact_entries]
    for e in forecast_entries.values():
        e["models"]={}
        _,v=grids[e["chart"]["chart_id"]]
        e["geometry"]={k:v.get(k) for k in ("variant_key","source_digest","rows_sha256","row_count","timing","source_evidence")}
        for mode in modes:
            dist,info=forecast(e["goal"],dict(e["chart"],rate=e["chart"]["analysis_rate"]),continuous_cal if e.get("accuracy_source")=="continuous" else cal,cutoff,mode)
            if research in ("local","frontier"):
                e["base_goal"]=e["goal"]
                dist,w=blend(dist,e["local_research"]);e["goal"]=quantile(dist,.5)
                info=dict(info,local_blend_weight=w,base_goal=e["base_goal"])
            e["models"][mode]={"distribution":dist,"p10":quantile(dist,.1),"p90":quantile(dist,.9),"pb_mass":pb_mass(dist,e["pb"]),
                "unsupported_mass":math.fsum(w for v,w in dist if f32(v)<=f32(.8) and (e["pb"] is None or f32(v)>e["pb"])),
                "support":info,"levels":{},"errors":{}}
    mark("forecast")
    checks=[];cache={};truncated=False;stage_times={};screened=[];screen_counts=Counter()
    with NativeMinaService(dbpath,config,engine=engine,timeout=12,evict=True) as service:
        mark("service_open")
        t=perf_counter()
        for e in entries:
            if perf_counter()-start>=seconds:
                truncated=True;break
            if playability is not None:
                try:
                    run_level(service,root,grids,prepared,e,modes[0],5,cache,checks,metrics)
                except ValueError as exc:
                    if "outside native gain domain" not in str(exc):raise
                    screen_counts["outside_domain"]+=1;continue
                e["preliminary"]=e["models"][modes[0]]["levels"]["5"]
                screen_counts["positive" if e["preliminary"]["expected_gain"]>0 else "nonpositive"]+=1
                screened.append(e);continue
            # One optimistic native projection at the highest represented
            # accuracy. This is a screening heuristic, not an upper bound.
            upper=max(max(v for v,w in m["distribution"] if w>0) for m in e["models"].values())
            if e["pb"] is not None and f32(upper)<=e["pb"]:
                screen_counts["no_pb_tail"]+=1;continue
            if f32(upper)<=f32(.8):
                screen_counts["outside_domain"]+=1;continue
            e["preliminary"]=project_points(service,root,grids,prepared,e,[{"accuracy":upper,"probability":1.}],cache,checks,metrics)
            screen_counts["positive" if e["preliminary"]["expected_gain"]>0 else "nonpositive"]+=1
            screened.append(e)
        stage_times["preliminary"]=perf_counter()-t
        # Use positive screens first, then reserve up to a quarter for
        # nonpositive controls (selection changes need not be monotonic).
        positive=sorted((e for e in screened if e["preliminary"]["expected_gain"]>0),key=screen_rank)
        other=sorted((e for e in screened if e["preliminary"]["expected_gain"]<=0),key=screen_rank)
        reserve=min(budget//4,len(other))
        entries=(allocate(positive,budget-reserve,screen_rank,final_allocation)+allocate(other,reserve,screen_rank,final_allocation) if playability is not None else positive[:budget-reserve]+other[:reserve])
        used={id(e) for e in entries}
        entries+=( [e for e in positive+other if id(e) not in used][:budget-len(entries)] )
        for e in screened:e.pop("_rank",None)
        def stage(mode,n,pool):
            nonlocal truncated
            t=perf_counter()
            for e in pool:
                if perf_counter()-start>=seconds:
                    truncated=True;break
                m=e["models"][mode]
                if str(n) in m["levels"]:continue
                try:run_level(service,root,grids,prepared,e,mode,n,cache,checks,metrics)
                except ValueError as exc:
                    if "outside native gain domain" not in str(exc):raise
                    m["errors"][str(n)]=str(exc)
            stage_times[mode+":"+str(n)]=stage_times.get(mode+":"+str(n),0.)+perf_counter()-t
        for mode in modes:
            if depth=="adaptive":
                stage(mode,5,entries);stage(mode,9,choose_refinement(entries,mode,5));stage(mode,19,choose_refinement(entries,mode,9))
            else:stage(mode,{"quick":5,"balanced":9,"deep":19}[depth],entries)
            for e in entries:
                m=e["models"][mode]
                # A later failed refinement must not silently revert to a
                # coarser apparently successful estimate.
                m["adaptive_level"]=max(map(int,m["levels"]),default=0) if not m["errors"] else 0
        if reference:
            # Adaptive decisions are frozen before computing the controls.
            # All models first receive their requested adaptive budget.
            for n in (5,9,19):
                for mode in modes:stage(mode,n,entries)
            for e in entries:
                if perf_counter()-start>=seconds:
                    truncated=True;break
                try:
                    e["point_projection"]=project_points(service,root,grids,prepared,e,
                        [{"accuracy":e["goal"],"probability":1.}],cache,checks,metrics)
                except ValueError as exc:
                    if "outside native gain domain" not in str(exc):raise
                    e["point_projection_error"]=str(exc)
        if audit_factorial:
            mode=modes[0]
            union={identity(e):e for e in impact_entries+entries}
            stage(mode,19,list(union.values()))
            for e in union.values():
                if perf_counter()-start>=seconds:
                    truncated=True;break
                try:
                    e["point_projection"]=project_points(service,root,grids,prepared,e,
                        [{"accuracy":e["goal"],"probability":1.}],cache,checks,metrics)
                except ValueError as exc:
                    if "outside native gain domain" not in str(exc):raise
                    e["point_projection_error"]=str(exc)
        service._check()
        mark("native_evaluation")
        engine_stats=service.backend.summary() if service.backend is not None else None
    mark("service_close_and_metrics")
    support_report=support_diagnostics(history) if reference else None
    mark("reference_support_diagnostics")
    for check in checks:check()
    verify_primary_records(snap["path"],snap["ns"],snap["primary"],snap["token"])
    if overlay.load(dbpath,root,config,sha)!=snap["recovered"] or use_live and live.load(dbpath,root,config,sha)!=snap["live"]:raise ValueError("Geometry overlay changed")
    for cid in {e["chart"]["chart_id"] for e in screened+impact_entries}|{cid for members in equivalent.values() for cid in members}:
        item,v=grids[cid];source=local_simfile(root,item[0])
        if source is None or not lib.valid_result(root,source,item,v,strict=True):raise ValueError("Candidate source changed")
    for x in excluded.values():
        if file_hash(Path(x["source_identity"]["source"]))!=x["source_identity"]["source_sha256"]:raise ValueError("Excluded execution source changed")
    if file_hash(path)!=proof["profile_sha256"] or installed_token(root)!=token or file_hash(coverage)!=coverage_hash:raise ValueError("Profile, inventory or coverage changed")
    mark("evidence_revalidation")
    rankings={};comparison={};cross_model={};fixed_comparison={};discovery={}
    for mode in modes:
        valid=[e for e in entries if e["models"][mode]["adaptive_level"] and not e["models"][mode]["errors"]]
        def value(e,ref=False):
            m=e["models"][mode];return m["levels"]["19" if ref else str(m["adaptive_level"])]["expected_gain"]
        def identity(e):return [e["chart"]["chart_id"],e["chart"]["analysis_rate"]]
        ordered=sorted(valid,key=lambda e:(-value(e),identity(e)))
        rankings[mode]=[identity(e) for e in ordered]
        paired=[e for e in valid if "19" in e["models"][mode]["levels"]]
        ref_order=sorted(paired,key=lambda e:(-value(e,True),identity(e)))
        approx_order=sorted(paired,key=lambda e:(-value(e),identity(e)))
        errors=[abs(value(e)-value(e,True)) for e in paired]
        comparison[mode]={"paired":len(paired),"mean_abs_error_vs_19":mean(errors) if errors else None,
            "max_abs_error_vs_19":max(errors) if errors else None,
            "top5_overlap_vs_19":len({tuple(identity(e)) for e in ref_order[:5]}&{tuple(identity(e)) for e in approx_order[:5]}),
            "adaptive_levels":dict(Counter(e["models"][mode]["adaptive_level"] for e in valid))}
    if reference:
        for mode in modes:
            paired_levels=[e for e in entries if all(str(n) in e["models"][mode]["levels"] for n in (5,9,19))]
            def gain(e,n):return e["models"][mode]["levels"][str(n)]["expected_gain"]
            def top(n):return {(e["chart"]["chart_id"],e["chart"]["analysis_rate"]) for e in sorted(paired_levels,key=lambda e:(-gain(e,n),e["chart"]["chart_id"],e["chart"]["analysis_rate"]))[:5]}
            fixed_comparison[mode]={}
            for n in (5,9,19):
                err=[abs(gain(e,n)-gain(e,19)) for e in paired_levels]
                fixed_comparison[mode][str(n)]={"paired":len(err),"mean_abs_error_vs_19":mean(err) if err else None,
                    "max_abs_error_vs_19":max(err) if err else None,"top5_overlap_vs_19":len(top(n)&top(19))}
            point_pairs=[e for e in paired_levels if "point_projection" in e]
            discovery[mode]={"point_paired":len(point_pairs),
                "positive_expected_nonpositive_point":[{"chart_id":e["chart"]["chart_id"],"rate":e["chart"]["analysis_rate"],
                    "category":e["category"],"expected_gain":gain(e,19),"point_gain":e["point_projection"]["expected_gain"]}
                    for e in point_pairs if gain(e,19)>0 and e["point_projection"]["expected_gain"]<=0]}
        paired=[e for e in entries if all("19" in e["models"][m]["levels"] and not e["models"][m]["errors"] for m in modes)]
        for mode in modes:
            cross_model[mode]={"paired_candidates":len(paired),
                "ranking":[[e["chart"]["chart_id"],e["chart"]["analysis_rate"]] for e in sorted(paired,key=lambda e:(-e["models"][mode]["levels"]["19"]["expected_gain"],e["chart"]["chart_id"],e["chart"]["analysis_rate"]))],
                "mean_expected_gain":mean(e["models"][mode]["levels"]["19"]["expected_gain"] for e in paired) if paired else None}
    factorial=None
    if audit_factorial:
        from .native_mina_exploration import factorial_summary
        factorial=factorial_summary(entries,impact_entries,modes[0],budget)
    frozen=None
    if freeze:
        xml,_=read_baseline_scores(path)
        keys=sorted(x.score_key for x in xml)
        if len(keys)!=len(set(keys)):raise ValueError("Duplicate saved score key")
        frozen={"profile_path":str(path),"root":str(root),"all_prior_score_keys":keys,
            "created_local":datetime.now().isoformat(),"engine_sha256":sha,
            "scope":"local_wall_clock_and_full_xml_inventory_not_independent_timestamp"}
    if file_hash(path)!=proof["profile_sha256"] or installed_token(root)!=token or file_hash(coverage)!=coverage_hash:raise ValueError("Profile or evidence changed during final report")
    prepared_after=prepared.metrics()
    prepared_metrics={k:prepared_after.get(k,0)-prepared_before.get(k,0) for k in ("axis_hits","axis_calculations","axis_seconds","term_hits","term_misses")}
    prepared_metrics.update(term_entries=prepared_after["term_entries"],axis_memo_entries=prepared_after["axis_memo_entries"])
    mark("ranking_and_final_report")
    return {"kind":POLICY,"passed":any(rankings.values()),"production_rating_changed":False,"model_changed":False,
        "profile_sha256":proof["profile_sha256"],"engine_sha256":sha,"coverage_sha256":coverage_hash,
        "profile_guid":metadata(db,"profile").get("avatar_guid"),"created_utc":datetime.now(timezone.utc).isoformat(),
        "history_cutoff":cutoff.isoformat(),"prior_score_keys":sorted(s["score_key"] for s in scores),
        "baseline":prepared.before,"baseline_proof":proof,"grid_charts":len(grids),"grid_fingerprint":grid_fingerprint,"inventory_charts":inventory,
        "grid_diagnostics":grid_diag,"geometry_state":snap["live_state"],"modes":list(modes),"depth":depth,
        "calibration_cache_hit":cal_hit,"calibration_seconds":cal_seconds,"calibration_residuals":len(cal),"calibration_keys":len({r["chart_key"] for r in cal}),"inner":inner,
        "excluded_execution_scores":list(excluded),"shortlist_diagnostics":dict(diag),"candidate_categories":dict(Counter(e["category"] for e in entries)),
        "candidate_budget":budget,"preliminary_budget":budget*2,"preliminary_counts":dict(screen_counts),"preliminary_evaluated":len(screened),
        "preliminary_rows":[{"chart_id":e["chart"]["chart_id"],"chart_key":e["chart"]["chart_key"],"rate":e["chart"]["analysis_rate"],"category":e["category"],"msd":e["chart"]["msd"],**({"dominant":e["chart"]["dominant"]} if research else {}),**({"accuracy_source":e["accuracy_source"]} if fallback else {}),"gain":e["preliminary"]["expected_gain"],"selected_for_full":e in entries} for e in screened],"candidates":entries,"rankings":rankings,"comparison":comparison,"stage_seconds":stage_times,
        "time_truncated":truncated,"elapsed_seconds":perf_counter()-start,
        "phase_seconds":phases,"projection_metrics":dict(metrics),"engine_cache_metrics":engine_stats,"prepared_metrics":prepared_metrics,
        **({"accuracy_support":{"policy":"v3_then_continuous_logit","fallback_only":fallback_only,"residuals":len(continuous_cal),"keys":len({r["chart_key"] for r in continuous_cal}),"inner":continuous_inner}} if fallback else {}),
        "factorial":factorial,"support_diagnostics":support_report,"cross_model_reference":cross_model,"fixed_scenario_comparison":fixed_comparison,"discovery":discovery,"frozen":frozen,
        **({"playability_policy":policy,"playability_parameters":{"accuracy_threshold":POLICIES[policy][0],"minimum_observed_share":POLICIES[policy][1],"minimum_witnesses":POLICIES[policy][2]}} if playability is not None else {}),
        **({"research":research,"allocation":{"preliminary":pre_allocation,"final":final_allocation}} if research else {}),
        "notes":("Round 22 research: empirical SSR ranking proxy, not a rating delta; optional local accuracy mixture, not independently calibrated. " if research else "")+("Experimental full-vector observed support gate; diverse shortlist and five-scenario native preliminary ranking; observed eligible score share is not a calibrated attempt probability. " if playability is not None else "Rating-first bounded shortlist with optimistic native screening, ")+ "not exhaustive. Expected gain is conditional on eligible observed scores; where unresolved domain mass exists the ranking uses only its known weighted contribution, not a full expectation. PB exceedance is not calibrated next-attempt success. Adaptive and preliminary selection are heuristics; 19 is not ground truth."}

def recommend_expected(dbpath,db,a):
    mode=a.get("expected_distribution","logit");depth=a.get("expected_depth","adaptive")
    coverage=coverage_path(dbpath)
    if not coverage.is_file():raise ValueError("Expected Gain requires current execution coverage: "+str(coverage))
    with exclusive(update_lock(dbpath)):
        report=run_locked(dbpath,db,a,coverage,(mode,),depth,24 if a.get("gain_depth")!="deep" else 48,seconds=240 if a.get("expected_accuracy")=="continuous" or a.get("expected_playability","unrestricted")!="unrestricted" else 55)
    items=[]
    for e in report["candidates"]:
        m=e["models"][mode];n=m["adaptive_level"]
        if not n or m["errors"]:continue
        v=m["levels"][str(n)]
        if v["expected_gain"]<=0:continue
        items.append({"chart":e["chart"],"difficulty":e["chart"]["msd"],"anchor":None,"delta":None,
            "estimate":None if e.get("accuracy_source")=="continuous" else e["estimate"],"reason":"expected_gain","target_accuracy":e["goal"],"pb":None,
            "rating_gain":v["expected_gain"],"rating_before":report["baseline"]["Overall"],
            "rating_after":report["baseline"]["Overall"]+v["expected_gain"] if v["complete_domain"] else None,"expected":{
                "mode":mode,"scenarios":n,**({"playability":e["playability"]} if "playability" in e else {}),**({"accuracy_source":e["accuracy_source"],"support_maps":e["estimate"]["maps"]} if "accuracy_source" in e else {}),"p10":m["p10"],"p90":m["p90"],"pb_accuracy":e["pb"],"pb_mass":m["pb_mass"],
                "positive_gain_mass":v["positive_gain_mass"],"negative_gain_mass":v["negative_gain_mass"],
                "min_gain":v["min_sampled_gain"],"max_gain":v["max_sampled_gain"],"unsupported_mass":m["unsupported_mass"]}})
    items.sort(key=lambda e:(-e["rating_gain"],e["chart"]["chart_id"],e["chart"]["analysis_rate"]))
    if a.get("expected_group",False):items=best_rate(items)
    return {"policy":POLICY,"items":items[a["offset"]:a["offset"]+a["limit"]],"total":len(items),"limit":a["limit"],"offset":a["offset"],
        "anchor":None,"anchor_maps":0,"pool_maps":report["calibration_keys"],"as_of":report["history_cutoff"],
        "reason":None if items else "No positive expected gain in the supported bounded shortlist.",
        "cap":report["candidate_budget"],"capped":True,"requested_rates":list(range(a["min_rate"],a["max_rate"]+1,5)),
        "available_rates":list(range(a["min_rate"],a["max_rate"]+1,5)) if report["grid_charts"] else [],
        "gain_engine":"native527","gain_axis":"Overall","gain_baseline":report["baseline"]["Overall"],
        "gain_saved":report["baseline_proof"]["saved"]["Overall"],"gain_baseline_proof":report["baseline_proof"],
        "gain_grid_charts":report["grid_charts"],"gain_inventory_charts":report["inventory_charts"],
        "gain_geometry_state":report["geometry_state"],"gain_grid_diagnostics":report["grid_diagnostics"],
        "gain_candidates":sum(v for k,v in report["shortlist_diagnostics"].items() if k.startswith("supported:")),
        "gain_evaluated":len(report["rankings"][mode]),"gain_skipped":len(report["candidates"])-len(report["rankings"][mode]),
        "gain_truncated":True,"gain_time_truncated":report["time_truncated"],"gain_preliminary_evaluated":report["preliminary_evaluated"],"gain_elapsed_seconds":report["elapsed_seconds"],"gain_warning":report["notes"]+
        (" Continuous Fallback uses independent Logit residuals; existing v3 forecasts unchanged." if "accuracy_support" in report else "")+(" Time budget reached." if report["time_truncated"] else ""),"gain_diagnostics":{**report["shortlist_diagnostics"],
            **{"seconds:"+k:round(v,6) for k,v in report["phase_seconds"].items()},
            **{"projection:"+k:round(v,6) for k,v in report["projection_metrics"].items()},
            **{"prepared:"+k:round(v,6) for k,v in report["prepared_metrics"].items()},
            **{"engine_cache:"+k:round(v,6) for k,v in (report["engine_cache_metrics"] or {}).items()},
            "baseline_session_hit":int(report["baseline_proof"].get("session_hit",False)),
            "calibration_session_hit":int(report["calibration_cache_hit"])}}

def benchmark_summary(report):
    # Compare exact outputs, not times, cache hits or timestamps. The
    # fingerprint covers ordered identities, distributions and sampled gains.
    outputs=[]
    for e in report["candidates"]:
        modes={}
        for mode,m in e["models"].items():
            n=m["adaptive_level"]
            v=m["levels"].get(str(n),{})
            modes[mode]={"level":n,"distribution":m["distribution"],"errors":m["errors"],
                "gain":v.get("expected_gain"),"mass":v.get("unresolved_mass"),
                "scenarios":v.get("scenarios")}
        outputs.append([e["chart"]["chart_id"],e["chart"]["analysis_rate"],modes])
    return {"passed":report["passed"],"time_truncated":report["time_truncated"],
        "elapsed_seconds":report["elapsed_seconds"],"phase_seconds":report["phase_seconds"],
        "projection_metrics":report["projection_metrics"],"engine_cache_metrics":report["engine_cache_metrics"],
        "prepared_metrics":report.get("prepared_metrics",{}),
        "calibration_cache_hit":report["calibration_cache_hit"],
        "baseline_session_hit":report["baseline_proof"].get("session_hit",False),
        "output_sha256":digest(lib.encode([report["rankings"],outputs]))}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("db","coverage","output"):p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--budget",type=int,choices=(12,24,48,96),default=24)
    p.add_argument("--played",choices=("all","played","unplayed"),default="all")
    p.add_argument("--query",default="");p.add_argument("--min-rate",type=int,default=95);p.add_argument("--max-rate",type=int,default=105)
    p.add_argument("--depth",choices=DEPTHS,default="adaptive")
    p.add_argument("--mode",choices=(*MODES,"compare"),default="compare")
    p.add_argument("--reference",action="store_true")
    p.add_argument("--point-control",action="store_true",help="Independent Impact v3 with the same final candidate budget")
    p.add_argument("--repeat",type=int,choices=(1,2,3,4,5),default=1,help="Same-process latency benchmark; one distribution, no reference or point control")
    a=p.parse_args()
    if a.repeat>1 and (a.reference or a.point_control or a.mode=="compare"):
        p.error("--repeat requires a single distribution and no reference or point control")
    if a.output.exists():raise FileExistsError(a.output)
    try:
        options=recommend_options({"tab":"ssr_gain","mode":"native","pool":"Overall","min_rate":a.min_rate,"max_rate":a.max_rate,"played":a.played,"query":a.query})
        with exclusive(update_lock(a.db)),readonly(a.db,check=True) as db:
            db.execute("BEGIN")
            r=run_locked(a.db,db,options,a.coverage,MODES if a.mode=="compare" else (a.mode,),a.depth,a.budget,reference=a.reference,seconds=240,freeze=True,audit_grid_identity=a.repeat>1)
            if a.repeat>1:
                runs=[benchmark_summary(r)]
                for _ in range(a.repeat-1):
                    next_run=run_locked(a.db,db,options,a.coverage,(a.mode,),a.depth,a.budget,seconds=240,audit_grid_identity=True)
                    if any(next_run[k]!=r[k] for k in ("profile_sha256","engine_sha256","coverage_sha256","baseline","grid_fingerprint","inventory_charts")):
                        raise ValueError("Benchmark evidence changed")
                    runs.append(benchmark_summary(next_run))
                r["repeat_benchmark"]={"runs":runs,"exact_output_match":len({v["output_sha256"] for v in runs})==1,
                    "all_complete":all(v["passed"] and not v["time_truncated"] for v in runs),
                    "scope":"Same process and identical grid fingerprint; includes audit hashing; first run may already have a persistent engine cache; not cold-cache or frontend wall time"}
                r["passed"]=r["passed"] and r["repeat_benchmark"]["all_complete"] and r["repeat_benchmark"]["exact_output_match"]
        if a.point_control:
            if a.budget<24 or not a.reference:raise ValueError("Point control needs --reference and at least 24 candidates")
            from .native_mina_desktop_gain import recommend
            with readonly(a.db,check=True) as db:
                db.execute("BEGIN")
                point=recommend(a.db,db,dict(options,limit=100,offset=0),candidate_budget=a.budget,multichart=True,impact_v3=True,use_live_geometry=True,audit_grids=True)
            if point.get("gain_blocked") or point.get("gain_baseline_proof",{}).get("profile_sha256")!=r["profile_sha256"] or point.get("gain_grid_charts")!=r["grid_charts"] or point.get("gain_grid_fingerprint")!=r["grid_fingerprint"]:
                raise ValueError("Point control unavailable or profile/grid count changed")
            r["point_control"]={"final_candidate_budget":a.budget,"evaluated":point.get("gain_evaluated"),"skipped":point.get("gain_skipped"),
                "elapsed_seconds":point.get("gain_elapsed_seconds"),"items":point["items"],
                "grid_fingerprint":point.get("gain_grid_fingerprint"),
                "scope":"Same final candidate budget, different shortlist, history exclusion policy and total native work; not equal computation or realized gain"}
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:
        r={"kind":POLICY,"passed":False,"reason":str(exc),"production_rating_changed":False}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in r.items() if k not in ("candidates","prior_score_keys","frozen")},indent=2))
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
