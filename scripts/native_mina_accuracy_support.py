"""Experimental accuracy support and source-specific probability audit.

Retrospective only. Preserve the existing v3 target exactly wherever supported.
No rate-band extrapolation, no invented dominant-skill observations.
"""
import argparse
from collections import Counter,defaultdict
from datetime import timedelta
import json
import math
from pathlib import Path
from statistics import mean
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_insights import clean_model_score,model_rate,timestamp,build_personal_model
from tracker.desktop_charts import local_simfile
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from . import native_mina_live_geometry as live
from . import native_mina_legacy_overlay as overlay
from .native_mina_desktop_gain import (prepare_baseline,current_grids,personal_rows,installed_token,
    verify_primary_records,session_library_rows,grid_at)
from .native_mina_execution_filter import exclusions
from .native_mina_probability_backtest import split_first,MIN_KEYS,MIN_RESIDUALS
from .native_mina_probability_v2 import forecast,measure,summary,support
from .native_mina_offset_backtest import hybrid
from .native_mina_accuracy_hybrid import target
from .native_mina_continuous_accuracy import training as continuous_training,estimate as continuous_estimate
from .native_mina_export import SKILLS,digest,write_new,f32

AXES=SKILLS[1:]
RADIUS=2.5
MAX_AXIS_GAP=4.
MIN_NEIGHBORS=6
MIN_EFFECTIVE=4.
SOURCES=("v3","continuous","multidimensional")
FOLDS=((.6,.7),(.7,.8),(.8,1.))


def vector(p):
    values=tuple(p.get("msds",{}).get(k) for k in AXES)
    if any(type(v) not in (int,float) or not math.isfinite(v) or v<0 for v in values):return None
    return values if max(values)>0 else None


def vector_training(rows):
    pools=defaultdict(list)
    for p in rows:
        band=model_rate(p.get("rate"));v=vector(p);y=p.get("wife")
        if (not clean_model_score(p) or band is None or v is None or type(y) not in (int,float)
                or not math.isfinite(y) or not 0<=y<=1):continue
        pools[band].append((v,y,p["chart_key"],p["score_key"],p.get("dominant")))
    return pools


def vector_estimate(pools,p):
    """Fixed 7-axis RMS distance, coordinate support and independent votes."""
    x=vector(p)
    if x is None:return None
    nearby={}
    for v,y,key,score,skill in pools.get(model_rate(p.get("rate")),[]):
        gaps=[abs(a-b) for a,b in zip(x,v)]
        if max(gaps)>MAX_AXIS_GAP:continue
        d2=sum(g*g for g in gaps)/len(AXES)
        if d2>=RADIUS**2:continue
        rank=(d2,score)
        if key not in nearby or rank<nearby[key][0]:
            nearby[key]=(rank,v,y,skill)
    if len(nearby)<MIN_NEIGHBORS:return None
    # Coordinate-wise envelope is a necessary, not sufficient, condition
    # for interpolation in seven dimensions; do not claim convex-hull support.
    values=list(nearby.values())
    if any(not min(v[i] for _,v,_,_ in values)<=q<=max(v[i] for _,v,_,_ in values)
           for i,q in enumerate(x)):return None
    weights=[(1-rank[0]/RADIUS**2)**2 for rank,_,_,_ in values]
    total=math.fsum(weights)
    effective=total**2/math.fsum(w*w for w in weights)
    if effective<MIN_EFFECTIVE:return None
    goal=target({"median":math.fsum(w*r[2] for w,r in zip(weights,values))/total})
    if goal is None:return None
    return {"goal":goal,"keys":len(values),"effective_keys":effective,
            "dominant_neighbors":dict(Counter(r[3] or "unknown" for r in values)),
            "nearest_rms":math.sqrt(min(r[0][0] for r in values))}


def train_models(rows):
    return build_personal_model(rows)["native"],continuous_training(rows),vector_training(rows)


def predict(models,p,*,all_models=True):
    base,continuous,multi=models
    v3=target(hybrid(base,p))
    local=continuous_estimate(continuous,p) if all_models or v3 is None else None
    estimate=vector_estimate(multi,p) if all_models or v3 is None and local is None else None
    values={"v3":v3,"continuous":local,"multidimensional":estimate["goal"] if estimate else None}
    source=next((k for k in SOURCES if values[k] is not None),None)
    return values,source,estimate


def residual(p,goal):
    return {"chart_key":p["chart_key"],"score_key":p["score_key"],"goal":goal,
            "actual":p["wife"],"when":timestamp(p["date_time"]),
            "skill":p.get("dominant"),"msd":p["msds"]["Overall"],"rate":p["rate"]}


def calibration(train,cutoff):
    pools={s:[] for s in SOURCES};seen=set();inner=[]
    for i in range(8,20):
        try:past,held,t=split_first(train,i/20,(i+1)/20)
        except ValueError:continue
        overlap=len({p["chart_key"] for p in past}&{p["chart_key"] for p in held})
        if overlap or t>=cutoff:raise ValueError("Invalid inner chronology")
        models=train_models(past);counts=Counter()
        for p in held:
            if p["score_key"] in seen:continue
            seen.add(p["score_key"])
            values,source,_=predict(models,p,all_models=False)
            if source is None:continue
            r=residual(p,values[source])
            if r["when"]>=cutoff:raise ValueError("Calibration reaches outer evaluation")
            pools[source].append(r);counts[source]+=1
        inner.append({"cutoff":t.isoformat(),"overlap":overlap,"counts":dict(counts)})
    return pools,inner


def ready(rows):
    return support(rows,MIN_RESIDUALS,MIN_KEYS)


def probability(goal,p,cal,cutoff):
    if not ready(cal):return None
    dist,_=forecast(goal,p,cal,cutoff,"logit")
    return dict(measure(dist,p["wife"],goal),mass_at_or_below_80=math.fsum(w for v,w in dist if f32(v)<=f32(.8)))


def metric(rows,k):
    pairs=[(r[k],r["actual"]) for r in rows if r[k] is not None]
    return {"n":len(pairs),"mae_pp":100*mean(abs(x-y) for x,y in pairs) if pairs else None,
            "bias_pp":100*mean(x-y for x,y in pairs) if pairs else None}


def summarize(rows):
    out={"total":len(rows),"source_counts":dict(Counter(r["source"] or "unsupported" for r in rows))}
    for k in (*SOURCES,"fallback","cascade"):out[k]=metric(rows,k)
    out["paired"]={}
    for other in ("continuous","multidimensional"):
        paired=[r for r in rows if r["v3"] is not None and r[other] is not None]
        out["paired"][other]={"v3":metric(paired,"v3"),other:metric(paired,other)}
    out["new_support"]={s:metric([r for r in rows if r["source"]==s],s) for s in SOURCES[1:]}
    out["probability_by_source"]={}
    for s in SOURCES:
        group=[r for r in rows if r["source"]==s]
        paired=[r for r in group if "source_logit" in r["models"] and "v3_residual_control" in r["models"]]
        out["probability_by_source"][s]={
            "point_supported":len(group),
            "source_calibrated":summary([r for r in group if "source_logit" in r["models"]],"source_logit"),
            "paired_source":summary(paired,"source_logit"),
            "paired_v3_residual_control":summary(paired,"v3_residual_control"),
            "paired_point":summary(paired,"point")}
    return out


def evaluate(rows,a,b):
    train,test,cutoff=split_first(rows,a,b)
    cal,inner=calibration(train,cutoff)
    models=train_models(train);out=[]
    for p in test:
        values,source,diag=predict(models,p)
        g=values[source] if source else None
        r={"score_key":p["score_key"],"chart_key":p["chart_key"],"skill":p.get("dominant"),
           "actual":p["wife"],"rate":p["rate"],"msds":p["msds"],**values,
           "source":source,"fallback":values["v3"] if values["v3"] is not None else values["continuous"],
           "cascade":g,"vector_support":diag,"models":{}}
        if source:
            r["models"]["point"]=measure([(g,1.)],p["wife"],g)
            own=probability(g,p,cal[source],cutoff)
            control=probability(g,p,cal["v3"],cutoff)
            if own is not None:r["models"]["source_logit"]=own
            if control is not None:r["models"]["v3_residual_control"]=control
        out.append(r)
    groups=defaultdict(list)
    for r in out:groups[r["skill"] or "unknown"].append(r)
    overlap=len({p["chart_key"] for p in train}&{p["chart_key"] for p in test})
    if overlap:raise ValueError("Outer ChartKey overlap")
    return {"window":[a,b],"cutoff":cutoff.isoformat(),"overlap":overlap,
            "inner":inner,"calibration":{k:{"rows":len(v),"keys":len({r["chart_key"] for r in v}),
            "ready":ready(v)} for k,v in cal.items()},
            "summary":summarize(out),"groups":{k:summarize(v) for k,v in groups.items()},"rows":out}


def library_support(db,grids,equivalent,models,cal,key,min_rate,max_rate):
    rows,_=session_library_rows(db,key)
    counts=defaultdict(Counter);seen=set();jack=[]
    for chart,source,_,_ in rows:
        g=grids.get(chart["chart_id"])
        if not g or g[0][0]!=source:continue
        ck=chart["chart_key"]
        if ck in equivalent:
            if ck in seen:continue
            seen.add(ck)
        for r in range(min_rate,max_rate+1,5):
            rate=r/100;msds=grid_at(g[1],rate)
            if not msds:continue
            skill=max(AXES,key=msds.__getitem__)
            if msds[skill]<=0:counts["no_positive_dominant"]["unsupported"]+=1;continue
            p={"msds":msds,"rate":rate,"dominant":skill}
            values,src,diag=predict(models,p,all_models=False)
            counts[skill][src or "unsupported"]+=1
            if src and ready(cal[src]):counts[skill]["probability_ready"]+=1
            if skill=="JackSpeed" and src in SOURCES[1:]:
                jack.append({"chart_id":chart["chart_id"],"chart_key":ck,"title":chart.get("title"),
                    "rate":rate,"msds":msds,"source":src,"goal":values[src],
                    "probability_ready":ready(cal[src]),"vector_support":diag})
    return {"by_dominant":{k:dict(v) for k,v in counts.items()},"new_jackspeed_support":jack}


def audit(dbpath,coverage,min_rate,max_rate):
    before=file_hash(dbpath)
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=lib.config_root(dbpath);token=installed_token(root);native=cache_metadata(root)
        scores,_,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token)
        excluded,h=exclusions(db,root,path,proof["profile_sha256"],scores,coverage)
        snap={}
        grids,inventory,equivalent,_=current_grids(dbpath,root,config,sha,native=native,snapshot=snap,use_live_geometry=True)
        rows=[p for p in personal_rows(db,grids,scores) if p["score_key"] not in excluded]
        folds=[]
        for a,b in FOLDS:
            print(f"Accuracy audit fold {a}-{b}",flush=True)
            folds.append(evaluate(rows,a,b))
        all_rows=[r for f in folds for r in f["rows"]]
        if len({r["score_key"] for r in all_rows})!=len(all_rows):raise ValueError("Repeated outer outcome")
        cut=max(t for p in rows if (t:=timestamp(p.get("date_time"))) is not None)+timedelta(microseconds=1)
        models=train_models(rows);cal,inner=calibration(rows,cut)
        print("Library support scan",flush=True)
        library=library_support(db,grids,equivalent,models,cal,(str(Path(dbpath).resolve()),sha,proof["profile_sha256"]),min_rate,max_rate)
        # Re-scan current sources, not just the cached record count.
        fingerprint=digest(lib.encode(sorted((cid,v) for cid,(_,v) in grids.items())))
        end_grids,end_inventory,_,_=current_grids(dbpath,root,config,sha,native=native,use_live_geometry=True)
        if end_inventory!=inventory or digest(lib.encode(sorted((cid,v) for cid,(_,v) in end_grids.items())))!=fingerprint:
            raise ValueError("Current grid identity changed during accuracy audit")
        verify_primary_records(snap["path"],snap["ns"],snap["primary"],snap["token"])
        if overlay.load(dbpath,root,config,sha)!=snap["recovered"] or live.load(dbpath,root,config,sha)!=snap["live"]:raise ValueError("Geometry evidence changed")
        for x in excluded.values():
            if file_hash(Path(x["source_identity"]["source"]))!=x["source_identity"]["source_sha256"]:raise ValueError("Execution source changed")
        if installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"] or file_hash(coverage)!=h or file_hash(dbpath)!=before:raise ValueError("Profile or evidence changed")
        groups=defaultdict(list)
        for r in all_rows:groups[r["skill"] or "unknown"].append(r)
        return {"kind":"native527_accuracy_support_v1","passed":bool(all_rows),"model_changed":False,
            "production_rating_changed":False,"profile_sha256":proof["profile_sha256"],
            "engine_sha256":sha,"coverage_sha256":h,"grid_charts":len(grids),"inventory_charts":inventory,
            "grid_fingerprint":fingerprint,
            "parameters":{"radius":RADIUS,"max_axis_gap":MAX_AXIS_GAP,"min_keys":MIN_NEIGHBORS,
                "min_effective_keys":MIN_EFFECTIVE,"calibration_min_rows":MIN_RESIDUALS,"calibration_min_keys":MIN_KEYS},
            "folds":folds,"summary":summarize(all_rows),"groups":{k:summarize(v) for k,v in groups.items()},
            "full_calibration":{k:{"rows":len(v),"keys":len({r["chart_key"] for r in v}),"ready":ready(v)} for k,v in cal.items()},
            "library":library,"notes":"Previously examined chronological folds; conditional on eligible recorded scores, not all attempts. Source-specific residuals from first available estimator only. No calibration borrowing for deployment. Vector envelope is not proof of convex hull. Library support counts are not accuracy validation; no production promotion."}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","coverage","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--min-rate",type=int,default=95);p.add_argument("--max-rate",type=int,default=105)
    a=p.parse_args()
    if not 70<=a.min_rate<=a.max_rate<=200 or a.min_rate%5 or a.max_rate%5:p.error("Invalid rate range")
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a.db,a.coverage,a.min_rate,a.max_rate)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:
        r={"kind":"native527_accuracy_support_v1","passed":False,"reason":str(exc),"model_changed":False}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in r.items() if k not in ("folds","library","groups")},indent=2))
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
