"""Read-only diagnostics for the existing seven-axis support gate."""
import argparse
from collections import Counter,defaultdict
from pathlib import Path
import json
import math
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_insights import model_rate
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from . import native_mina_live_geometry as live
from . import native_mina_legacy_overlay as overlay
from .native_mina_desktop_gain import prepare_baseline,current_grids,personal_rows,installed_token,verify_primary_records,session_library_rows,grid_at
from .native_mina_execution_filter import exclusions
from .native_mina_accuracy_support import AXES,RADIUS,MAX_AXIS_GAP,MIN_NEIGHBORS,MIN_EFFECTIVE,vector,train_models,predict
from .native_mina_accuracy_hybrid import target
from .native_mina_export import digest,write_new

def diagnose(pools,p):
    x=vector(p)
    if x is None:return {"reason":"invalid_vector"}
    rows=pools.get(model_rate(p.get("rate")),[])
    if not rows:return {"reason":"no_rate_band","band_keys":0}
    nearest=None;nearby={};rms_keys=set();axis_keys=set();axis_fail=Counter()
    for v,y,key,score,skill in rows:
        gaps=[abs(a-b) for a,b in zip(x,v)];d2=sum(g*g for g in gaps)/len(AXES)
        nearest=d2 if nearest is None else min(nearest,d2)
        if d2<RADIUS**2:
            rms_keys.add(key)
            axis_fail.update(k for k,g in zip(AXES,gaps) if g>MAX_AXIS_GAP)
        if max(gaps)<=MAX_AXIS_GAP:
            axis_keys.add(key)
            if d2<RADIUS**2 and (key not in nearby or (d2,score)<nearby[key][0]):
                nearby[key]=((d2,score),v,y,skill)
    values=list(nearby.values())
    envelope=[k for i,k in enumerate(AXES) if values and not min(v[i] for _,v,_,_ in values)<=x[i]<=max(v[i] for _,v,_,_ in values)]
    weights=[(1-rank[0]/RADIUS**2)**2 for rank,_,_,_ in values]
    total=math.fsum(weights);effective=total**2/math.fsum(w*w for w in weights) if weights else 0.
    goal=target({"median":math.fsum(w*r[2] for w,r in zip(weights,values))/total}) if weights else None
    reason=("too_few_independent_keys" if len(values)<MIN_NEIGHBORS else "outside_axis_envelope" if envelope
            else "low_effective_sample" if effective<MIN_EFFECTIVE else "target_gate" if goal is None else "supported")
    return {"reason":reason,"nearest_rms":math.sqrt(nearest),"band_keys":len({r[2] for r in rows}),
        "rms_keys":len(rms_keys),"axis_gap_keys":len(axis_keys),"joint_keys":len(values),
        "axis_gap_violations_among_rms_rows":dict(axis_fail),"envelope_axes":envelope,
        "effective_keys":effective,"ungated_target":goal}

def audit(dbpath,coverage):
    before=file_hash(dbpath)
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=lib.config_root(dbpath);token=installed_token(root);native=cache_metadata(root)
        scores,_,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token)
        excluded,h=exclusions(db,root,path,proof["profile_sha256"],scores,coverage)
        snap={};grids,inventory,equivalent,_=current_grids(dbpath,root,config,sha,native=native,snapshot=snap,use_live_geometry=True)
        history=[p for p in personal_rows(db,grids,scores) if p["score_key"] not in excluded]
        models=train_models(history);rows,_=session_library_rows(db,(str(Path(dbpath).resolve()),sha,proof["profile_sha256"]))
        seen=set();groups=defaultdict(Counter);jack=[]
        for chart,source,_,_ in rows:
            g=grids.get(chart["chart_id"]);ck=chart["chart_key"]
            if not g or g[0][0]!=source:continue
            if ck in equivalent:
                if ck in seen:continue
                seen.add(ck)
            for r in (95,100,105):
                msds=grid_at(g[1],r/100)
                if not msds:continue
                skill=max(AXES,key=msds.__getitem__)
                if msds[skill]<=0:continue
                p={"msds":msds,"rate":r/100,"dominant":skill}
                values,src,diag=predict(models,p,all_models=False)
                if src in ("v3","continuous"):
                    groups[skill][src]+=1;continue
                d=diagnose(models[2],p)
                if (d["reason"]=="supported")!=(src=="multidimensional"):raise ValueError("Diagnostic gate differs from estimator")
                groups[skill][d["reason"]]+=1
                if skill=="JackSpeed":jack.append({"chart_id":chart["chart_id"],"chart_key":ck,"title":chart.get("title"),"rate":r/100,"msds":msds,**d})
        fingerprint=digest(lib.encode(sorted((cid,v) for cid,(_,v) in grids.items())))
        end_grids,end_inventory,_,_=current_grids(dbpath,root,config,sha,native=native,use_live_geometry=True)
        if end_inventory!=inventory or digest(lib.encode(sorted((cid,v) for cid,(_,v) in end_grids.items())))!=fingerprint:raise ValueError("Grid identity changed")
        verify_primary_records(snap["path"],snap["ns"],snap["primary"],snap["token"])
        if overlay.load(dbpath,root,config,sha)!=snap["recovered"] or live.load(dbpath,root,config,sha)!=snap["live"]:raise ValueError("Geometry changed")
        for x in excluded.values():
            if file_hash(Path(x["source_identity"]["source"]))!=x["source_identity"]["source_sha256"]:raise ValueError("Execution source changed")
        if installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"] or file_hash(coverage)!=h or file_hash(dbpath)!=before:raise ValueError("Evidence changed")
    return {"kind":"native527_vector_support_diagnostics_v1","passed":True,"model_changed":False,"profile_sha256":proof["profile_sha256"],
            "engine_sha256":sha,"coverage_sha256":h,"grid_fingerprint":fingerprint,"grid_charts":len(grids),
            "by_dominant":{k:dict(v) for k,v in groups.items()},"jackspeed":jack,
            "notes":"First failing gate plus independent filter counts; axis violation counts are rows, not distinct keys. No thresholds relaxed. Only candidates lacking v3 and Continuous are diagnosed."}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","coverage","output"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a.db,a.coverage)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as e:r={"kind":"native527_vector_support_diagnostics_v1","passed":False,"reason":str(e)}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print("Audit passed:",r["passed"])
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
