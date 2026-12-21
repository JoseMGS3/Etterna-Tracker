"""R29 support-first screening and paired budget Pareto comparison."""
from collections import Counter,defaultdict
import math
import json
from statistics import mean
from .native_mina_export import SKILLS,f32
from .native_mina_desktop_gain import grid_at,session_library_rows
from .native_mina_rating import rate_key
from .native_mina_gain_batch import prepare_group
from .native_mina_pattern_features import analyze
from .native_mina_temporal_model import fatigue
from .native_mina_leoblack_audit import analyze_cell
from .native_mina_local_execution import local_bins
from .native_mina_supported_model import fit,predict,msd_distance
from .native_mina_execution_envelope_audit import gain
from .native_mina_service import NativeMinaService
from .native_mina_temporal_audit import cache_key

RATES=(.70,.75,.80,.85,.90,.95,1.,1.05)

def screen(db,grids,baseline,scores,base,policy,*,budget=384):
    import numpy as np
    rows,mats,scales=base;center,scale=scales["msd"]
    known={s["chart_key"] for s in scores}
    pbs={(s["chart_key"],rate_key(s["rate"])):s["goal"] for s in scores if s["pb"]}
    # One deterministic source per identical chart+rate only after grid
    # admission; duplicate keys with unequal MSD are excluded explicitly.
    librows,_=session_library_rows(db,("r28-local-search",))
    bykey=defaultdict(list);represented=set()
    for c,source,_,_ in librows:
        cid=c["chart_id"];g=grids.get(cid)
        if g and g[0][0]==source:
            bykey[c["chart_key"]].append(c);represented.add(cid)
    if represented!=set(grids):raise ValueError("Admitted grid/library inventory differs")
    candidates=[];counts=Counter()
    for key,cs in sorted(bykey.items()):
        cs.sort(key=lambda c:c["chart_id"])
        for rate in RATES:
            vectors=[grid_at(grids[c["chart_id"]][1],rate) for c in cs]
            if any(v is None for v in vectors):counts["no_grid"]+=1;continue
            if any(v!=vectors[0] for v in vectors[1:]):counts["ambiguous_duplicate"]+=1;continue
            v=vectors[0];c=cs[0]
            if not all(math.isfinite(v[k]) and v[k]>=0 for k in SKILLS):raise ValueError("Invalid MSD")
            if v["Overall"]<=0:counts["zero_grid"]+=1;continue
            # Optimistic headroom proxy, not an upper bound. Rating and
            # MSD are not directly interchangeable; this is screening only.
            h=sum(max(0.,v[k]*1.05-baseline[k]) for k in SKILLS[1:])
            candidates.append({"chart_id":c["chart_id"],"chart_key":key,"title":c.get("title",""),"rate":rate,
                "msds":v,"dominant":max(SKILLS[1:],key=v.get),"pb":pbs.get((key,rate_key(rate))),"headroom":h,"played":key in known})
    counts["screened"]=len(candidates)
    # Batch distances, then best 24 distinct ChartKeys per cell; the
    # candidate key is excluded even if it has previously been played.
    keys=np.asarray([p["chart_key"] for p in rows]);y=np.asarray([p["wife"] for p in rows])
    # Stable input order for deterministic distance ties.
    order=sorted(range(len(rows)),key=lambda i:rows[i]["score_key"])
    x=mats["msd"][order];keys=keys[order];y=y[order]
    history_axes=np.asarray([[rows[i]["msds"][k] for k in SKILLS] for i in order])
    history_rates=np.asarray([rows[i]["rate"] for i in order])
    for start in range(0,len(candidates),128):
        batch=candidates[start:start+128]
        a=(np.asarray([[c["msds"][k] for k in SKILLS]+[c["rate"]] for c in batch])-center)/scale
        dist=np.mean((a[:,None,:]-x[None,:,:])**2,axis=2)
        # Argpartition would be faster, but full stable ordering preserves
        # the exact first 24 unique keys under duplicates and ties.
        for c,d,ix in zip(batch,dist,np.argsort(dist,axis=1,kind="stable")):
            chosen=[];seen={c["chart_key"]}
            for i in ix:
                key=keys[i]
                if key in seen:continue
                seen.add(key);chosen.append(i)
                if len(chosen)==24:break
            if len(chosen)!=24:raise ValueError("Insufficient MSD screen neighbors")
            w=1/(1+d[chosen]);w=w/w.sum();actual=y[chosen]
            improve=1. if c["pb"] is None else float(np.dot(w,actual>c["pb"]))
            quality=float(np.dot(w,actual>=.90));nearest=float(d[chosen[0]])
            # Require actual >=90% witness in similar rate and within
            # 0.5 MSD on EVERY axis, independently of neighbor distance.
            axes=np.asarray([c["msds"][k] for k in SKILLS])
            witness=bool(np.any((keys!=c["chart_key"]) & (y>=.90) &
                                (np.abs(history_rates-c["rate"])<=.100001) &
                                np.all(history_axes>=axes-.5,axis=1)))
            supported=nearest<=policy["msd_p95"] and nearest<=2*policy["distance_p95"]
            c.update(proxy=c["headroom"]*improve*quality/(1+nearest),screen_p90=quality,
                     screen_pb_mass=improve,screen_distance=nearest,witness=witness,screen_supported=supported)
    admitted=[c for c in candidates if c["screen_supported"] and c["witness"] and c["proxy"]>0]
    counts["screen_supported"]=sum(c["screen_supported"] for c in candidates)
    counts["screen_witness"]=sum(c["witness"] for c in candidates)
    counts["screen_admitted"]=len(admitted)
    ranked=sorted(admitted,key=lambda c:(-c["proxy"],c["chart_key"],c["rate"],c["chart_id"]))
    # Nested budgets: 96 and 192 are exact prefixes of the 384 cohort.
    selected=[];seen_cells=set();seen_keys=set()
    pools={k:[c for c in ranked if c["dominant"]==k] for k in SKILLS[1:]}
    offsets=Counter()
    def add(c,distinct):
        k=(c["chart_key"],rate_key(c["rate"]))
        if k in seen_cells or (distinct and k[0] in seen_keys):return False
        selected.append(c);seen_cells.add(k);seen_keys.add(k[0]);return True
    def take(rs,distinct,repeat_only=False):
        for c in rs:
            if repeat_only and c["chart_key"] not in seen_keys:continue
            if add(c,distinct):return True
        return False
    while len(selected)<budget:
        phase=len(selected)%4
        if phase==2:
            k=SKILLS[1+(len(selected)//4)%7]
            ok=take(pools[k],True)
        elif phase==3:ok=take(ranked,False,True)
        else:ok=take(ranked,True)
        if not ok and not take(ranked,True) and not take(ranked,False):break
    return selected,{"counts":dict(counts),"admitted_keys":len(bykey),"grid_charts":len(grids),"rates":list(RATES),
                     "budget":budget,"selected":len(selected),"selected_keys":len(seen_keys),
                     "screen_by_skill":dict(Counter(c["dominant"] for c in candidates)),
                     "selected_by_skill":dict(Counter(c["dominant"] for c in selected))}


from .native_mina_leoblack_audit import FEEDBACK

BUDGETS=(96,192,384)
def pareto(rows):
    # Higher expected gain, robust P90 and lower empirical error radius,
    # additive miss risk and unsupported fraction are preferred.
    def v(r):
        m=r["models"]["supported"];g=r["gain"];a=r["additive"]
        return (g["expected_gain"],m["robust_p90"],-m["error_radius"],-a["risk"],-r["risk"]["unsupported_label_share"])
    out=[]
    for r in rows:
        x=v(r)
        if not any(all(a>=b for a,b in zip(v(q),x)) and any(a>b for a,b in zip(v(q),x)) for q in rows if q is not r):
            out.append(r)
    return sorted(out,key=lambda r:(-r["gain"]["expected_gain"],r["chart_key"],r["rate"]))

def compact(r):
    m=r["models"]["supported"]
    return {"chart_id":r["chart_id"],"chart_key":r["chart_key"],"title":r["title"],"rate":r["rate"],
            "msd":r["msds"]["Overall"],"dominant":r["dominant"],"gain":r["gain"]["expected_gain"],
            "point":m["point"],"robust_p90":m["robust_p90"],"robust_p93":m["robust_p93"],
            "distance":m["nearest_distance"],"error_interval":m["error_interval"],
            "risk":r["additive"]["risk"],"unsupported_share":r["risk"]["unsupported_label_share"],
            "unresolved_mass":r["gain"]["unresolved_mass"]}

def queue(front,limit=12):
    # Fixed alternating objectives, unique ChartKeys; no label access.
    orders=[sorted(front,key=lambda r:(-r["gain"]["expected_gain"],r["chart_key"],r["rate"])),
            sorted(front,key=lambda r:(-r["models"]["supported"]["robust_p90"],-r["gain"]["expected_gain"],r["chart_key"],r["rate"])),
            sorted(front,key=lambda r:(r["additive"]["risk"],r["risk"]["unsupported_label_share"],-r["gain"]["expected_gain"],r["chart_key"],r["rate"]))]
    seen=set();out=[]
    while len(out)<limit:
        changed=False
        for rs in orders:
            for r in rs:
                if r["chart_key"] in seen:continue
                seen.add(r["chart_key"]);out.append(compact(r));changed=True;break
            if len(out)>=limit:break
        if not changed:break
    return out

def search(a,db,root,config,engine,sha,grids,prepared,scores,history,features,cells,replays,
           analyzer,old,leo,pid,checks,r23,local_by_cell):
    model=fit(history,features,cells,replays)
    candidates,stats=screen(db,grids,prepared.before,scores,model[0],model[4],budget=max(BUDGETS))
    r23rows=r23["cases"]["hybrid_both"]["recommendations"]
    held={r["chart_key"] for r in r23rows}
    blocked={r["chart_key"]:r["rate"] for r in r23rows if r["title"] in FEEDBACK}
    if len(blocked)!=4:raise ValueError("Four known difficult charts required")
    train=[p for p in history if p["chart_key"] not in held]
    case_model=fit(train,features,cells,replays)
    pbs={(s["chart_key"],rate_key(s["rate"])):s["goal"] for s in scores if s["pb"]}
    cases=[]
    for r in r23rows:
        cid=r["chart_id"]
        for rate in sorted(set(RATES)|{rate_key(r["rate"])/10000}):
            v=grid_at(grids[cid][1],rate)
            if v is None:raise ValueError("Case MSD unavailable")
            cases.append({"chart_id":cid,"chart_key":r["chart_key"],"title":r["title"],"rate":rate,"msds":v,
                          "dominant":max(SKILLS[1:],key=v.get),"pb":pbs.get((r["chart_key"],rate_key(rate)))})
    outputs={};cache={};computed={}
    with NativeMinaService(a.db,dict(config,mina527_cache=False),engine=engine,timeout=60) as service:
        for cohort,rs,m in (("library",candidates,model),("r23_cases",cases,case_model)):
            out=[]
            for i,p in enumerate(rs,1):
                row=dict(p,status="unavailable")
                try:
                    cid=p["chart_id"];rate=p["rate"];item,v=grids[cid]
                    commands,check=prepare_group(root,item,v,[({"analysis_rate":rate},.93)])
                    geometry=commands[0]["rows"];check();ck=cache_key(cid,v,rate,sha,pid)
                    if ck in computed:f,bins=computed[ck]
                    elif ck in local_by_cell:f,bins=old[ck]["features"],local_by_cell[ck]
                    else:
                        f,series,_=analyze(geometry,rate);f["fatigue"]=fatigue(geometry,rate,series);f.pop("seconds",None)
                        if ck in leo:iv=leo[ck]["payload"]["interval_groups"]
                        else:
                            _,groups,_=analyze_cell(analyzer,geometry,rate)
                            iv=[{"pattern":k[0],"bpm_bin":k[1],"mixed":k[2],"intervals":xs} for k,xs in groups.items()]
                        _,counts=local_bins(geometry,rate,series,iv);bins={k:(n,0) for k,n in counts.items()}
                        computed[ck]=(f,bins)
                    pred,r,add=predict(m,p,f,bins);v=pred["supported"]
                    reasons=[]
                    if not v["supported"]:reasons.append("outside_full_support")
                    if cohort=="r23_cases":
                        d=msd_distance(m[0],p,f)
                        witness=any(h["chart_key"]!=p["chart_key"] and h["wife"]>=.90 and abs(h["rate"]-rate)<=.100001
                                    and all(h["msds"][k]>=p["msds"][k]-.5 for k in SKILLS) for h in m[0][0])
                        row.update(screen_distance=d,witness=witness)
                        if d>m[4]["msd_p95"]:reasons.append("outside_msd_support")
                        if not witness:reasons.append("no_comparable_witness")
                    if v["robust_p90"]<.7 or v["robust_p93"]<.5:reasons.append("weak_quality")
                    if p["chart_key"] in blocked and rate_key(rate)>=rate_key(blocked[p["chart_key"]]):reasons.append("reported_difficult_at_or_above_rate")
                    chart={"chart_id":cid,"chart_key":p["chart_key"],"analysis_rate":rate}
                    g=None
                    # Project only support-admitted cells; cases retain
                    # forecasts even when not projected.
                    if not reasons:
                        g=gain(service,root,grids,prepared,chart,p["pb"],v["distribution"],cache,checks)
                        if not g["complete_domain"]:reasons.append("unresolved_gain_domain")
                        if g["expected_gain"] is None or g["expected_gain"]<=0:reasons.append("nonpositive_gain")
                    check();checks.append(check)
                    row.update(status="ok",models=pred,risk=r,additive=add,gain=g,reasons=reasons,admitted=not reasons)
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError,RuntimeError,NotImplementedError,IndexError) as e:
                    row["reason"]=str(e)
                out.append(row)
                if i%24==0 or i==len(rs):print("R29",cohort,i,"/",len(rs),flush=True)
            outputs[cohort]={"counts":dict(Counter(x["status"] for x in out)),"rows":out,
                              "reasons":dict(Counter(k for r in out for k in r.get("reasons",[])))}
    comparisons={}
    for n in BUDGETS:
        rs=outputs["library"]["rows"][:n];ready=[r for r in rs if r.get("admitted")]
        front=pareto(ready);q=queue(front)
        comparisons[str(n)]={"evaluated":len(rs),"admitted":len(ready),"admitted_keys":len({r["chart_key"] for r in ready}),
                            "pareto_cells":len(front),"front":[compact(r) for r in front],"queue":q,
                            "max_gain":max((r["gain"]["expected_gain"] for r in ready),default=None)}
    return {"screen":stats,"support_policy":model[4],"case_support_policy":case_model[4],"cohorts":outputs,
            "budgets":comparisons,"prospective":{"status":"proposed_not_started","queue":comparisons["384"]["queue"],
            "protocol":"Freeze report SHA and exact chart/rate before play. One first attempt per chart, record all starts including aborts and unsaved attempts; report normalized accuracy and subjective difficulty separately. No selective retries; no model updates during test."},
            "notes":"Nested 96/192/384 prefixes. Empirical support plus all-axis witness; not fixed MSD ceiling. Quality thresholds are experimental conditional score criteria, not completion probabilities. Pareto is only among evaluated admitted cells."}
