"""R28 bounded native gain screening across the entire admitted library.

All admitted ChartKeys and requested rates receive a cheap MSD opportunity
screen. Expensive local analysis and native projections use a fixed budget.
Neither screening nor final ranking is a proof of global optimality.
"""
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
from .native_mina_local_execution import local_bins,LocalRisk
from .native_mina_local_accuracy import fit_base,calibration,predict
from .native_mina_execution_envelope_audit import gain
from .native_mina_service import NativeMinaService
from .native_mina_temporal_audit import cache_key

RATES=(.70,.75,.80,.85,.90,.95,1.,1.05)

def screen(db,grids,baseline,scores,base,*,budget=96):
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
            c.update(proxy=c["headroom"]*improve*quality/(1+nearest),screen_p90=quality,
                     screen_pb_mass=improve,screen_distance=nearest)
    ranked=sorted(candidates,key=lambda c:(-c["proxy"],c["chart_key"],c["rate"],c["chart_id"]))
    # Half global, quarter distinct skill round-robin, remaining alternate
    # rates. Bounded budget is explicit; no fixed MSD/BPM exclusions.
    selected=[];seen_cells=set();seen_keys=set()
    def add(c,distinct):
        k=(c["chart_key"],rate_key(c["rate"]))
        if k in seen_cells or (distinct and k[0] in seen_keys):return False
        selected.append(c);seen_cells.add(k);seen_keys.add(k[0]);return True
    for c in ranked:
        add(c,True)
        if len(selected)>=budget//2:break
    pools={k:[c for c in ranked if c["dominant"]==k] for k in SKILLS[1:]}
    offsets=Counter()
    while len(selected)<3*budget//4:
        changed=False
        for k,rs in pools.items():
            while offsets[k]<len(rs):
                c=rs[offsets[k]];offsets[k]+=1
                if add(c,True):changed=True;break
            if len(selected)>=3*budget//4:break
        if not changed:break
    for c in ranked:
        if c["chart_key"] in seen_keys:add(c,False)
        if len(selected)>=budget:break
    for c in ranked:
        if len(selected)>=budget:break
        add(c,True)
    return selected,{"counts":dict(counts),"admitted_keys":len(bykey),"grid_charts":len(grids),"rates":list(RATES),
                     "budget":budget,"selected":len(selected),"selected_keys":len(seen_keys),
                     "screen_by_skill":dict(Counter(c["dominant"] for c in candidates)),
                     "selected_by_skill":dict(Counter(c["dominant"] for c in selected))}

def search(a,db,root,config,engine,sha,grids,prepared,scores,history,features,cells,replays,
           analyzer,old,leo,pid,checks,r23):
    base=fit_base(history,features);risk=LocalRisk(history,replays);cal=calibration(history,features,cells,replays)
    candidates,stats=screen(db,grids,prepared.before,scores,base,budget=a.budget)
    # Revisit R23 difficult examples separately, even if screen omits them.
    # Their entire ChartKeys are held out from the case-study models.
    r23rows=r23["cases"]["hybrid_both"]["recommendations"];held={r["chart_key"] for r in r23rows}
    train=[p for p in history if p["chart_key"] not in held]
    cb=fit_base(train,features);cr=LocalRisk(train,replays);cc=calibration(train,features,cells,replays)
    pbs={(s["chart_key"],rate_key(s["rate"])):s["goal"] for s in scores if s["pb"]}
    cases=[]
    for r in r23rows:
        cid=r["chart_id"]
        for rate in sorted(set(RATES)|{rate_key(r["rate"])/10000}):
            v=grid_at(grids[cid][1],rate)
            if v is None:raise ValueError("Case MSD unavailable")
            if rate_key(rate)==rate_key(r["rate"]) and v!=r["msds"]:raise ValueError("R23 case MSD changed")
            cases.append({"chart_id":cid,"chart_key":r["chart_key"],"title":r["title"],"rate":rate,"msds":v,
                          "dominant":max(SKILLS[1:],key=v.get),"pb":pbs.get((r["chart_key"],rate_key(rate)))})
    outputs={};cache={};computed={}
    with NativeMinaService(a.db,dict(config,mina527_cache=False),engine=engine,timeout=60) as service:
        for cohort,rs,b,c,risk_model in (("library",candidates,base,cal,risk),("r23_cases",cases,cb,cc,cr)):
            out=[]
            for i,p in enumerate(rs,1):
                row=dict(p,status="unavailable")
                try:
                    cid=p["chart_id"];rate=p["rate"];item,v=grids[cid]
                    commands,check=prepare_group(root,item,v,[({"analysis_rate":rate},.93)])
                    geometry=commands[0]["rows"];check();ck=cache_key(cid,v,rate,sha,pid)
                    if ck in computed:f,bins=computed[ck]
                    else:
                        if ck in old:
                            f=old[ck]["features"]
                        else:f=None
                        # Local bin extraction needs Ethan's actual time
                        # series even when chart summaries are cached.
                        temporal,series,_=analyze(geometry,rate)
                        temporal["fatigue"]=fatigue(geometry,rate,series);temporal.pop("seconds",None)
                        if f is None:f=temporal
                        elif f!=json.loads(json.dumps(temporal)):raise ValueError("Cached temporal features differ")
                        if ck in leo:iv=leo[ck]["payload"]["interval_groups"]
                        else:
                            _,groups,_=analyze_cell(analyzer,geometry,rate)
                            iv=[{"pattern":k[0],"bpm_bin":k[1],"mixed":k[2],"intervals":xs} for k,xs in groups.items()]
                        _,counts=local_bins(geometry,rate,series,iv);bins={k:(n,0) for k,n in counts.items()}
                        computed[ck]=(f,bins)
                    pred,r=predict(b,c,risk_model,p,f,bins)
                    chart={"chart_id":cid,"chart_key":p["chart_key"],"analysis_rate":rate}
                    gains={}
                    for arm,m in pred.items():
                        gains[arm]=gain(service,root,grids,prepared,chart,p["pb"],m["distribution"],cache,checks)
                    # Continuous risk prioritization, not a probability or
                    # modified rating formula; no hard risk threshold.
                    priorities={}
                    for arm,m in pred.items():
                        g=gains[arm]["expected_gain"]
                        q=m["probabilities"]["0.9"];support=1/(1+m["nearest_distance"]/max(c["distance_p95"],1e-12))
                        priorities[arm]=None if g is None else max(0.,g)*q*support
                    priorities["local_risk_weighted"]=None if priorities["local_calibrated"] is None else priorities["local_calibrated"]*r["continuous_weight"]
                    check();checks.append(check);row.update(status="ok",models=pred,risk=r,gains=gains,priorities=priorities)
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError,RuntimeError,NotImplementedError,IndexError) as e:
                    row["reason"]=str(e)
                out.append(row)
                if i%20==0 or i==len(rs):print("R28",cohort,i,"/",len(rs),flush=True)
            rankings={}
            for arm in ("msd_strain","calibrated","local_calibrated","local_risk_weighted"):
                ready=[x for x in out if x["status"]=="ok" and x["priorities"][arm] is not None and x["priorities"][arm]>0]
                ready.sort(key=lambda x:(-x["priorities"][arm],x["chart_key"],x["rate"]))
                best=[];seen=set()
                for x in ready:
                    if x["chart_key"] in seen:continue
                    seen.add(x["chart_key"]);best.append({"chart_key":x["chart_key"],"title":x["title"],"rate":x["rate"],"msd":x["msds"]["Overall"],
                        "priority":x["priorities"][arm],"gain":x["gains"]["local_calibrated" if arm=="local_risk_weighted" else arm]["expected_gain"],
                        "unresolved_mass":x["gains"]["local_calibrated" if arm=="local_risk_weighted" else arm]["unresolved_mass"],
                        "p90":x["models"]["local_calibrated" if arm=="local_risk_weighted" else arm]["probabilities"]["0.9"],
                        "risk":x["risk"]["risk"]["local_fatigue"]})
                rankings[arm]=best
            outputs[cohort]={"counts":dict(Counter(x["status"] for x in out)),"rankings":rankings,"rows":out}
    return {"screen":stats,"cohorts":outputs,"notes":"All eligible library keys scanned on eight rates, bounded expensive shortlist. No global optimum claim. R23 case keys excluded from case-study training. Gain is known contribution when unresolved mass >0. Priority is heuristic, not expected completion-adjusted gain."}
