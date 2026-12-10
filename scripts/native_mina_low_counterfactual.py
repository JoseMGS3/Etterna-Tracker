"""Experimental lower-domain counterfactual audit; no production gate change.

Validate the prepared rating calculation against a fresh full score inventory
reconstruction. This is not a proof of new-score eligibility in the game.
"""
import argparse
from collections import Counter
from pathlib import Path
import json
from time import perf_counter
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from . import native_mina_live_geometry as live
from . import native_mina_legacy_overlay as overlay
from .native_mina_desktop_gain import prepare_baseline,current_grids,personal_rows,installed_token,verify_primary_records,session_library_rows,grid_at
from .native_mina_execution_filter import exclusions
from .native_mina_low_accuracy import probe
from .native_mina_gain_batch import prepare_group
from .native_mina_service import NativeMinaService
from .native_mina_gain import counterfactual
from .native_mina_rating import select_chart,selection_variants,invariant_ratings,rate_key
from .native_mina_export import SKILLS,f32,numbers,digest,write_new

SYNTHETIC="~native-hypothetical"

def hypothetical(key,rate,goal,values):
    rate=f32(rate);goal=f32(goal);numbers(values)
    if not .7-1e-7<=rate<=2 or not f32(.5)<=goal<=1:
        raise ValueError("Outside experimental audit range")
    if any(v>100 for v in values.values()):raise ValueError("SSR outside rating bounds")
    return {"score_key":SYNTHETIC,"chart_key":key,"rate":rate,"goal":goal,
            "calc_version":527,"valid":True,"no_cc":True,"failed":False,"pb":True,"values":values}

def local_update(prepared,key,rate,goal,values):
    s=hypothetical(key,rate,goal,values)
    group=[dict(x) for x in prepared.groups.get(key,[])]
    same=[x for x in group if rate_key(x["rate"])==rate_key(s["rate"]) and x["pb"]]
    if len(same)>1:raise ValueError("Ambiguous PB")
    if same and s["goal"]<=same[0]["goal"]:
        return {"status":"not_pb_improvement","after":prepared.before,"selected":False}
    if same:same[0]["pb"]=False
    group.append(s)
    selected=select_chart(group,strict_identity=True)
    return {"status":"projected","after":prepared.after(key,selected),"selected":any(x["score_key"]==SYNTHETIC for x in selected)}

def reference_update(scores,key,rate,goal,values):
    s=hypothetical(key,rate,goal,values)
    if any(x["score_key"]==SYNTHETIC for x in scores):raise ValueError("Synthetic key collision")
    rows=[dict(x) for x in scores]
    slot=[x for x in rows if x["chart_key"]==key and rate_key(x["rate"])==rate_key(s["rate"])]
    improves=not slot or s["goal"]>max(x["goal"] for x in slot)
    if improves:
        for x in slot:x["pb"]=False
        rows.append(s)
    variants=selection_variants(rows)
    after=invariant_ratings(variants)
    choices={any(x["score_key"]==SYNTHETIC for x in v.get(key,[])) for v in variants}
    if len(choices)!=1:raise NotImplementedError("Ambiguous hypothetical selection")
    return {"status":"projected" if improves else "not_pb_improvement","after":after,"selected":choices.pop(),
            "variants":len(variants),"selected_keys":[[x["score_key"] for x in v.get(key,[])] for v in variants]}

def compare(scores,prepared,key,rate,goal,values):
    a=local_update(prepared,key,rate,goal,values)
    b=reference_update(scores,key,rate,goal,values)
    passed=all(a[k]==b[k] for k in ("status","after","selected"))
    control=None
    if f32(goal)>f32(.8):
        old=counterfactual([],prepared.variants[0],key,rate,goal,values,prepared=prepared)
        control=old["status"]==a["status"] and (old["status"]!="projected" or old["after"]==a["after"] and old["selected"]==a["selected"])
        passed=passed and control
    return {"passed":passed,"goal":f32(goal),"local":a,"reference":b,"above_80_control":control,
            "delta":{k:a["after"][k]-prepared.before[k] for k in SKILLS}}

def scenarios(db,grids,prepared,history,key):
    rows,_=session_library_rows(db,key)
    by_chart={}
    for c,source,_,_ in rows:
        g=grids.get(c["chart_id"])
        if g and g[0][0]==source:by_chart.setdefault(c["chart_key"],c)
    out=[]
    def add(label,c,rate,goals):
        out.extend((label,c,rate,g) for g in goals)
    unplayed=next((c for ck,c in by_chart.items() if ck not in prepared.groups),None)
    if unplayed:add("new_chart",unplayed,1.,(.5,.79,.8,.8001))
    lows=sorted((s for group in prepared.groups.values() for s in group if s["pb"] and s["valid"] and not s["failed"] and s["no_cc"] and s["calc_version"]==527
                 and f32(.5)<s["goal"]<f32(.8) and s["chart_key"] in by_chart and .7-1e-7<=s["rate"]<=2),
                key=lambda s:(s["goal"],s["score_key"]))
    for s in lows[:3]:
        add("low_pb",by_chart[s["chart_key"]],s["rate"],(s["goal"]-.0001,s["goal"],.8,.8001))
    for p in sorted(history,key=lambda p:(abs(p["wife"]-.93),p["score_key"])):
        ck=p["chart_key"]
        if ck not in by_chart:continue
        group=prepared.groups.get(ck,[])
        if not all(len(v.get(ck,[]))==2 for v in prepared.variants):continue
        used={rate_key(s["rate"]) for s in group}
        new=next((r for r in (1.05,1.,.95,1.1,.9) if rate_key(r) not in used),None)
        if new is not None:
            add("two_selected_new_rate",by_chart[ck],new,(.79,.8,.8001))
            break
    return out

def effective_scenarios(db,grids,prepared,key,limit=8):
    """Bounded heuristic search for nonzero changes and actual top-two displacement."""
    rows,_=session_library_rows(db,key);pools={"effective_new_chart":[],"effective_top_two":[]}
    for c,source,_,_ in rows:
        g=grids.get(c["chart_id"]);ck=c["chart_key"]
        if not g or g[0][0]!=source:continue
        group=prepared.groups.get(ck,[])
        if not group:label="effective_new_chart"
        elif all(len(v.get(ck,[]))==2 for v in prepared.variants):label="effective_top_two"
        else:continue
        used={rate_key(s["rate"]) for s in group}
        floor=max((min(s["values"]["Overall"] for s in v[ck]) for v in prepared.variants),default=0.) if group else 0.
        for rate in (1.,1.25,1.5,1.75,2.):
            if rate_key(rate) in used:continue
            v=grid_at(g[1],rate)
            if not v:continue
            # MSD at the chosen rate is only a proxy, not the low-goal SSR.
            head=sum(max(0.,v[k]-prepared.before[k]) for k in SKILLS[1:])
            rank=(-head,-(v["Overall"]-floor),c["chart_id"],rate)
            pools[label].append((rank,c,rate))
    out=[]
    for label,pool in pools.items():
        seen=set()
        for _,c,rate in sorted(pool,key=lambda x:x[0]):
            if c["chart_key"] in seen:continue
            seen.add(c["chart_key"])
            out.extend((label,c,rate,g) for g in (.79,.8,.8001))
            if len(seen)>=limit:break
    return out

def effective_summary(results):
    low=[r for r in results if r["passed"] and r["goal"]<f32(.8)]
    nonzero=[r for r in low if any(r["delta"].values())]
    displaced=[r for r in low if r["case"]=="effective_top_two" and r["local"]["selected"]
               and all(len(set(b)-set(a))>0 for b,a in zip(r["before_selected"],r["reference"]["selected_keys"]))]
    return {"strictly_below_80_passed":len(low),"nonzero_any_axis":len(nonzero),
            "nonzero_overall":sum(r["delta"]["Overall"]!=0 for r in low),
            "top_two_displacement":len(displaced),"nonzero_displacement":sum(any(r["delta"].values()) for r in displaced),
            "coverage_ok":any(r["delta"]["Overall"]!=0 for r in nonzero) and bool(displaced)}

def audit(dbpath,coverage,*,effective=False):
    start=perf_counter();before=file_hash(dbpath);results=[]
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=lib.config_root(dbpath);token=installed_token(root);native=cache_metadata(root)
        scores,prepared,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token)
        if invariant_ratings(selection_variants(scores))!=prepared.before:raise ValueError("Independent baseline differs")
        excluded,h=exclusions(db,root,path,proof["profile_sha256"],scores,coverage)
        snap={};grids,inventory,_,_=current_grids(dbpath,root,config,sha,native=native,snapshot=snap,use_live_geometry=True)
        history=[p for p in personal_rows(db,grids,scores) if p["score_key"] not in excluded]
        cases=scenarios(db,grids,prepared,history,(str(Path(dbpath).resolve()),sha,proof["profile_sha256"]))
        if effective:cases+=effective_scenarios(db,grids,prepared,(str(Path(dbpath).resolve()),sha,proof["profile_sha256"]))
        checks=[];cache={}
        with NativeMinaService(dbpath,dict(config,mina527_cache=False),engine=engine,timeout=30) as service:
            for label,c,rate,goal in cases:
                ck=c["chart_key"];cid=c["chart_id"]
                print(label,ck,rate,goal,flush=True)
                if cid not in cache:
                    item,v=grids[cid];commands,check=prepare_group(root,item,v,[({"analysis_rate":rate},.93)],session=False)
                    cache[cid]=(commands[0]["rows"],check);checks.append(check)
                rows,check=cache[cid];check()
                response=probe(service,rows,rate,goal)
                row={"case":label,"chart_key":ck,"chart_id":cid,"title":c.get("title"),"rate":rate,"goal":f32(goal),"worker":response,
                     "before_selected":[[s["score_key"] for s in v.get(ck,[])] for v in prepared.variants]}
                if response["status"]=="computed":
                    try:row.update(compare(scores,prepared,ck,rate,goal,response["values"]))
                    except NotImplementedError as exc:row.update(passed=False,reason=str(exc),ambiguous=True)
                else:row["passed"]=False
                results.append(row)
            service._check()
        for check in checks:check()
        verify_primary_records(snap["path"],snap["ns"],snap["primary"],snap["token"])
        if overlay.load(dbpath,root,config,sha)!=snap["recovered"] or live.load(dbpath,root,config,sha)!=snap["live"]:raise ValueError("Geometry changed")
        for x in excluded.values():
            if file_hash(Path(x["source_identity"]["source"]))!=x["source_identity"]["source_sha256"]:raise ValueError("Execution source changed")
        if installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"] or file_hash(coverage)!=h or file_hash(dbpath)!=before:raise ValueError("Evidence changed")
        fingerprint=digest(lib.encode(sorted((cid,v) for cid,(_,v) in grids.items())))
    counts=Counter(r["case"] for r in results if r["passed"])
    coverage_ok=all(counts[k]>0 for k in ("new_chart","low_pb","two_selected_new_rate")) and any(r["passed"] and r["case"]=="low_pb" and r["local"]["status"]=="not_pb_improvement" for r in results) and any(r["passed"] and r["case"]=="low_pb" and r["goal"]<=f32(.8) and r["local"]["status"]=="projected" for r in results)
    effective_report=effective_summary(results) if effective else None
    return {"kind":"native527_low_counterfactual_v1","passed":bool(results) and coverage_ok and all(r["passed"] for r in results) and (not effective or effective_report["coverage_ok"]),
        "effective":effective_report,"elapsed_seconds":perf_counter()-start,
        "coverage_ok":coverage_ok,"cases_passed":dict(counts),"profile_sha256":proof["profile_sha256"],"coverage_sha256":h,
        "engine_sha256":sha,"grid_fingerprint":fingerprint,"baseline":prepared.before,"rows":results,
        "gain_gate_changed":False,"production_rating_changed":False,"live_publication_parity_proven":False,
        "notes":"Conditional on valid no-CC nonfailed new score; experimental range 50–100%. Full independent aggregation versus prepared reconstruction, same documented selection rules. Actual top-two displacement is not guaranteed. No production gate change, no publication proof."}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","coverage","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--effective",action="store_true",help="Search for actual nonzero low-domain changes and top-two displacement")
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a.db,a.coverage,effective=a.effective)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as e:r={"kind":"native527_low_counterfactual_v1","passed":False,"reason":str(e),"gain_gate_changed":False}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print("Audit passed:",r["passed"])
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
