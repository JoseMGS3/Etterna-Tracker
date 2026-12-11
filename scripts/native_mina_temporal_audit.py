"""R25 temporal history extraction and matched-cohort retrospective research.

Separate immutable feature snapshot; source verification remains mandatory on
cache hits. Live rating evidence is explicit and scoped to this audit only.
"""
import argparse
from collections import Counter,defaultdict
import json
from pathlib import Path
from time import perf_counter
from statistics import mean
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_insights import clean_model_score,timestamp
from tracker.desktop_charts import local_simfile
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from . import native_mina_live_geometry as live
from . import native_mina_legacy_overlay as overlay
from .native_mina_desktop_gain import (prepare_baseline,personal_rows,read_baseline_scores,current_grids,
    installed_token,verify_primary_records)
from .native_mina_reconciled_baseline import reconcile
from .native_mina_execution_filter import exclusions
from .native_mina_gain_batch import prepare_group
from .native_mina_pattern_features import analyze,ETHAN_REV
from .native_mina_pattern_audit import raw_mapping,replay_features
from .native_mina_temporal_model import fatigue,backtest
from .native_mina_rating import rate_key
from .native_mina_export import digest,write_new
from tracker.replay_evidence import safe_path

POLICY="native527_temporal_history_v1"

def canonical(x):
    return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def feature_identity():
    import numpy as np
    base=Path(__file__).resolve().parent
    paths=[base/"native_mina_pattern_features.py",base/"native_mina_pattern_audit.py",
           base/"native_mina_temporal_model.py",Path(__file__).resolve(),base/"ethan_reference/algorithm.py",base/"ethan_reference/osu_file_parser.py"]
    return digest(canonical([POLICY,ETHAN_REV,np.__version__,[(p.name,file_hash(p)) for p in paths]]))

def cache_key(cid,v,rate,engine,policy):
    return digest(canonical([policy,engine,cid,v["variant_key"],v["rows_sha256"],v["row_count"],v["source_digest"],
        v.get("timing_binding"),rate]))

def load_cache(path,expected_sha,policy):
    if path is None:return {}
    if expected_sha is None or file_hash(path)!=expected_sha:raise ValueError("Explicit prior feature cache SHA-256 required")
    data=json.loads(path.read_text(encoding="utf-8"))
    if data.get("kind")!=POLICY or data.get("feature_identity")!=policy or not data.get("passed"):
        raise ValueError("Prior feature cache policy differs")
    for k,e in data["cells"].items():
        if e["payload_sha256"]!=digest(canonical(e["features"])):raise ValueError("Feature payload changed")
    return data["cells"]

def summarize_replays(rows):
    ok=[r for r in rows if r["status"]=="exact_current_heads_and_recorded_totals"]
    quartiles=[]
    for i in range(1,5):
        groups=[q for r in ok for q in r["quartiles"] if q["strain_rank_quartile"]==i]
        heads=sum(q["heads"] for q in groups);misses=sum(q["misses"] for q in groups)
        quartiles.append({"quartile":i,"heads":heads,"misses":misses,"pooled_miss_share":misses/heads if heads else None,
            "mean_per_score_miss_share":mean(q["miss_share"] for q in groups) if groups else None})
    groups=defaultdict(list);time_groups=defaultdict(list)
    for r in ok:
        for q in r.get("structural_bpm_errors",[]):groups[(q["pattern"],q["bpm_bin"])].append(q)
        for q in r.get("time_quartiles",[]):time_groups[q["quartile"]].append(q)
    def pooled(g):
        n=sum(q["heads"] for q in g);m=sum(q["misses"] for q in g)
        return {"scores":len(g),"heads":n,"misses":m,"pooled_miss_share":m/n if n else None}
    return {"counts":dict(Counter(r["status"] for r in rows)),"quartiles":quartiles,
            "structural_bpm":[dict(pooled(g),pattern=k[0],bpm_bin=k[1]) for k,g in sorted(groups.items())],
            "time_quartiles":[dict(pooled(g),quartile=k) for k,g in sorted(time_groups.items())],
            "scores":len(ok),"notes":"Descriptive stratification by within-chart strain rank, not causal or independent-note inference."}

def audit(dbpath,coverage,rating_folder,prior_cache,prior_sha,replays):
    tick=perf_counter();before=file_hash(dbpath);policy=feature_identity();old=load_cache(prior_cache,prior_sha,policy)
    out={"kind":POLICY,"passed":False,"feature_identity":policy,"production_rating_changed":False,
         "default_model_changed":False,"replays":[]}
    cache={};features={};counts=Counter();failures=[];checks=[];replay_hashes={}
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN");config,root,engine,sha=lib.config_root(dbpath);token=installed_token(root);native=cache_metadata(root)
        verify_rating=lambda:None
        if rating_folder is None:
            scores,prepared,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token)
        else:scores,prepared,proof,path,token,verify_rating=reconcile(db,root,config,sha,rating_folder,native=native,inventory_token=token)
        excluded,ch=exclusions(db,root,path,proof["profile_sha256"],scores,coverage)
        snap={};grids,_,_,_=current_grids(dbpath,root,config,sha,native=native,snapshot=snap,use_live_geometry=True)
        xml,_=read_baseline_scores(path);bykey={s.score_key:s for s in xml}
        history=[p for p in personal_rows(db,grids,scores) if p["score_key"] not in excluded and clean_model_score(p)
                 and timestamp(p.get("date_time")) is not None and 0<=p["wife"]<=1]
        groups=defaultdict(list)
        for p in history:groups[(p["library_id"],rate_key(p["rate"]))].append(p)
        out.update(rating=proof,coverage_sha256=ch,grid_charts=len(grids),history_rows=len(history),
                   history_keys=len({p["chart_key"] for p in history}),requested_cells=len(groups),excluded_execution=len(excluded),
                   grid_fingerprint=digest(lib.encode(sorted((cid,v) for cid,(_,v) in grids.items()))))
        for i,((cid,key),plays) in enumerate(sorted(groups.items()),1):
            rate=key/10000;item,v=grids[cid];start=perf_counter();ck=None
            try:
                commands,check=prepare_group(root,item,v,[({"analysis_rate":rate},.93)])
                rows=commands[0]["rows"];check();ck=cache_key(cid,v,rate,sha,policy)
                cached=old.get(ck);series=None
                # Reuse feature data only if not computing replay series.
                if cached is not None and not replays:
                    f=cached["features"];counts["cache_hit"]+=1
                else:
                    f,series,transitions=analyze(rows,rate);f["fatigue"]=fatigue(rows,rate,series);f.pop("seconds",None)
                    counts["computed"]+=1
                    if cached is not None and f!=cached["features"]:raise ValueError("Repeated feature calculation differs")
                cache[ck]={"chart_id":cid,"chart_key":plays[0]["chart_key"],"rate":rate,"geometry_sha256":v["rows_sha256"],
                           "payload_sha256":digest(canonical(f)),"features":f}
                for p in plays:features[p["score_key"]]=f
                checks.append(check);counts["ok_cells"]+=1
                if replays:
                    try:anchors=raw_mapping(root,item,v,rows)
                    except (OSError,ValueError,KeyError,TypeError,ArithmeticError,NotImplementedError) as e:
                        anchors=None;mapping_reason=str(e)
                    for p in plays:
                        sk=p["score_key"]
                        try:
                            if anchors is None:raise ValueError(mapping_reason)
                            if "mirror" in p.get("modifiers","").casefold():raise ValueError("Mirrored replay not aligned in pilot")
                            result,rp=replay_features(root,bykey[sk],anchors,series,rate,transitions=transitions)
                            replay_hashes[rp]=result["replay_sha256"];out["replays"].append(result)
                        except (OSError,ValueError,KeyError,TypeError,ArithmeticError,NotImplementedError) as e:
                            out["replays"].append({"score_key":sk,"status":"unavailable","reason":str(e)})
                check()
            except (OSError,ValueError,KeyError,TypeError,ArithmeticError,NotImplementedError,IndexError) as e:
                # Do not let a failed recheck leave usable data in the cohort.
                if ck in cache:cache.pop(ck,None)
                for p in plays:features.pop(p["score_key"],None)
                failures.append({"chart_id":cid,"rate":rate,"reason":str(e),"scores":len(plays)})
                counts["unavailable_cells"]+=1
            if i%100==0 or i==len(groups):print("Temporal cells",i,"/",len(groups),"ok",len(cache),flush=True)
        out["backtest"]=backtest(history,features);out["replay_summary"]=summarize_replays(out["replays"])
        for check in checks:check()
        verify_primary_records(snap["path"],snap["ns"],snap["primary"],snap["token"])
        if overlay.load(dbpath,root,config,sha)!=snap["recovered"] or live.load(dbpath,root,config,sha)!=snap["live"]:raise ValueError("Geometry changed")
        for x in excluded.values():
            if file_hash(Path(x["source_identity"]["source"]))!=x["source_identity"]["source_sha256"]:raise ValueError("Execution source changed")
        if any(file_hash(p)!=h for p,h in replay_hashes.items()):raise ValueError("Replay changed")
        verify_rating()
        if (installed_token(root)!=token or file_hash(path)!=proof["profile_sha256"] or file_hash(dbpath)!=before or file_hash(coverage)!=ch
            or (prior_cache is not None and file_hash(prior_cache)!=prior_sha)):raise ValueError("Evidence changed")
    out.update(passed=bool(out["backtest"]["rows"]),counts=dict(counts),feature_complete_scores=len(features),feature_cells=len(cache),
               failures=failures,seconds=perf_counter()-tick,
               notes="Structural BPM only, not Mania Hub equivalence. Recorded scores only; unrecorded attempts remain unobserved. Fixed temporal burden features are hypotheses. No production recommendation or rating activation.")
    return out,{"kind":POLICY,"passed":out["passed"],"feature_identity":policy,"cells":cache}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","coverage","output","feature-cache"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--rating-folder",type=Path);p.add_argument("--reuse-cache",type=Path);p.add_argument("--reuse-sha256")
    p.add_argument("--replays",action="store_true");a=p.parse_args()
    if a.output.exists() or a.feature_cache.exists() or a.output.resolve()==a.feature_cache.resolve():raise FileExistsError("Use new distinct output paths")
    try:
        r,c=audit(a.db,a.coverage,a.rating_folder,a.reuse_cache,a.reuse_sha256,a.replays)
        write_new(a.feature_cache,canonical(c));r["feature_cache_sha256"]=file_hash(a.feature_cache)
    except (ImportError,OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as e:r={"kind":POLICY,"passed":False,"reason":str(e)}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode());print("Temporal history:",r["passed"],flush=True)
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
