"""R24-B/D pilot on original R23 recommendations (no rating or model writes).

Verified native geometry -> Ethan + structural BPM -> exact replay-head
coordinates when available. This is a case study, not a trained classifier.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from time import perf_counter
from statistics import mean
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_charts import local_simfile
from tracker.desktop_judgments import parse_v2,native_summary
from tracker.replay_audit import read_text
from tracker.replay_evidence import safe_path,replay_counts_j4,compare_totals
from tracker.replay_rice_pilot import geometry_modifiers
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from . import native_mina_live_geometry as live
from . import native_mina_legacy_overlay as overlay
from .native_mina_desktop_gain import metadata,read_baseline_scores,installed_token,current_grids,verify_primary_records,grid_at
from .native_mina_gain_batch import prepare_group
from .native_mina_normalizer_audit import ordinal
from .native_mina_timing_provider import prepare as native_prepare
from .native_mina_perf import encode
from .native_mina_export import digest,write_new
from .native_mina_rating import rate_key
from .native_mina_pattern_features import analyze,ETHAN_REV

def raw_mapping(root,item,v,rows):
    # Legacy recovery can differ from the ordinary normalizer. Only accept
    # an independently reconstructed identical serialized sequence.
    source=local_simfile(root,item[0]);tokens,proof,hashes=lib.source_snapshot(root,source,strict=True)
    if v.get("source_evidence")==live.EVIDENCE:
        n,e,verify=native_prepare(root,item[0],item[2],v["variant_key"])
        if e["source_digest"]!=proof:raise ValueError("Native mapping dependency differs")
        verify()
    else:n=lib.normalize(source,ordinal({"variant_key":v["variant_key"],"source_sha256":hashes[str(source)]}),emulate_cache=True,use_lifts=False)
    raw=[(r,m,t) for r,m,t in n["raw_rows"] if m]
    if n["rows"]!=rows or len(raw)!=len(rows) or any(m!=x[0] for (_,m,_),x in zip(raw,rows)):
        raise ValueError("Raw row mapping not proven for this geometry")
    if lib.source_snapshot(root,source,strict=True)[:2]!=(tokens,proof):raise ValueError("Source changed")
    return {(int(r),lane):x[1] for (r,m,_),x in zip(raw,rows) for lane in range(4) if m&(1<<lane)}

def replay_features(root,s,anchors,series,rate,*,transitions=None):
    import numpy as np
    if not s.valid or not s.no_chord_cohesion or s.calc_version!=527 or (s.grade or "").casefold().endswith("failed"):
        raise ValueError("Saved score not eligible")
    if not isinstance(s.modifiers,str) or geometry_modifiers(s.modifiers):raise ValueError("Transformed or unknown geometry")
    path=safe_path(root,"ReplaysV2",s.score_key);sha=file_hash(path)
    raw=read_text(path);events,_,drops,mines=parse_v2(raw)
    counts,boundary=replay_counts_j4(raw)
    cmp=compare_totals(native_summary(s),counts,drops,mines,boundary=boundary)
    heads={(e[0],e[2]):e for e in events if e[3]<=5}
    if not cmp["complete"] or set(heads)!=set(anchors):raise ValueError("Replay totals or complete head geometry differ")
    # Compare misses and recorded offsets, NOT independently reconstructed
    # Wife score. Raw strain is sampled at scheduled note times, not hits.
    t,d,raw_strain=series
    data=[]
    for k,e in heads.items():
        when=anchors[k]*1000/rate
        data.append((when,float(np.interp(when,t,raw_strain)),e[3]==5,e[1]))
    data.sort(key=lambda x:x[1]);bins=[]
    for i in range(4):
        group=data[len(data)*i//4:len(data)*(i+1)//4]
        if not group:continue
        offsets=[abs(x[3]) for x in group if x[3] is not None]
        bins.append({"strain_rank_quartile":i+1,"heads":len(group),"strain_min":group[0][1],"strain_max":group[-1][1],
                     "misses":sum(x[2] for x in group),"miss_share":mean(x[2] for x in group),
                     "mean_abs_recorded_offset_ms":mean(offsets) if offsets else None})
    if file_hash(path)!=sha:raise ValueError("Replay changed")
    result={"score_key":s.score_key,"replay_sha256":sha,"heads":len(heads),"hold_drops":drops,"mines":mines,
            "quartiles":bins,"same_strain_ties_may_cross_bins":True,"status":"exact_current_heads_and_recorded_totals"}
    if transitions is not None:
        import math
        from collections import defaultdict
        # A structural transition is attached to its destination row. Each
        # head at that row contributes once; no transition crosses a gap.
        dest={u:(kind,math.floor(bpm/20+.5)*20) for _,u,kind,bpm in transitions}
        if len(dest)!=len(transitions):raise ValueError("Duplicate transition destinations")
        groups=defaultdict(list);unassigned=0
        for x in data:
            k=dest.get(x[0])
            if k is None:unassigned+=1
            else:groups[k].append(x)
        def stats(g):
            offsets=[abs(x[3]) for x in g if x[3] is not None]
            return {"heads":len(g),"misses":sum(x[2] for x in g),"mean_abs_recorded_offset_ms":mean(offsets) if offsets else None}
        result["structural_bpm_errors"]=[dict(stats(g),pattern=k[0],bpm_bin=k[1]) for k,g in sorted(groups.items())]
        result["unassigned_heads"]=unassigned
        if sum(x["heads"] for x in result["structural_bpm_errors"])+unassigned!=len(heads):raise ValueError("Replay transition coverage differs")
        # Chronological quartiles by elapsed time (not note count).
        span=t[-1]-t[0];time_groups=defaultdict(list)
        for x in data:time_groups[min(3,int(4*(x[0]-t[0])/span))].append(x)
        result["time_quartiles"]=[dict(stats(g),quartile=i+1) for i,g in sorted(time_groups.items())]
    return result,path

def audit(dbpath,report_path,observed_path):
    import numpy as np
    tick=perf_counter();before=file_hash(dbpath);rh=file_hash(report_path);oh=file_hash(observed_path)
    report=json.loads(report_path.read_text(encoding="utf-8"));obs=json.loads(observed_path.read_text(encoding="utf-8"))
    if (report.get("kind")!="native527_allocation_audit_v1" or not report.get("passed") or
        obs.get("kind")!="native527_saved_observations_v1" or not obs.get("passed") or obs.get("original_report_sha256")!=rh):
        raise ValueError("Original R23 report and observation binding required")
    ev=report["evidence"];feedback={"Houkago Stride":"very_difficult","We Luv Lama":"very_difficult","We Hate Lama":"very_difficult","Mousou Express":"far_above_skill"}
    out={"kind":"native527_pattern_pilot_v1","passed":False,"engine":ETHAN_REV,"numpy_version":np.__version__,
         "production_rating_changed":False,"recommendation_model_changed":False,"rows":[]}
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN");config,root,engine,sha=lib.config_root(dbpath);token=installed_token(root)
        p=metadata(db,"profile");path=Path(p["native_profile"]).resolve(strict=True)
        if path!=Path(config["profile"]).resolve(strict=True) or file_hash(path)!=p["profile_sha256"] or sha!=ev["engine_sha256"]:
            raise ValueError("Published profile or engine differs")
        xml,_=read_baseline_scores(path);bykey={s.score_key:s for s in xml}
        snap={};grids,_,_,_=current_grids(dbpath,root,config,sha,native=cache_metadata(root),snapshot=snap,use_live_geometry=True)
        out["grid_charts"]=len(grids);out["grid_fingerprint_matches_r23"]=digest(lib.encode(sorted((cid,v) for cid,(_,v) in grids.items())))==ev["grid_fingerprint"]
        by_chart={r["chart_id"]:r for r in report["cases"]["hybrid_both"]["recommendations"]}
        samples={}
        for cid,r in by_chart.items():
            samples[(cid,rate_key(r["rate"]))]=r
            if r["title"] in feedback:
                for rate in (.85,.90):
                    if rate<r["rate"]:samples[(cid,rate_key(rate))]=dict(r,rate=rate,lower_rate_control=True)
        for r in obs["rows"]:
            for match in r["matches"]:
                if match["model"]=="hybrid_both" and match["chart_id_matches"]:
                    cid=r["chart_id"];key=(cid,rate_key(r["rate"]))
                    if key not in samples:
                        samples[key]=next(x for x in report["cases"]["hybrid_both"]["rows"] if x["chart_id"]==cid and rate_key(x["rate"])==key[1])
        checks=[];replays={}
        for (cid,key),r in samples.items():
            rate=key/10000
            row={"chart_id":cid,"chart_key":r["chart_key"],"title":r["title"],"pack":r["pack"],"rate":rate,
                 "feedback":feedback.get(r["title"]) if not r.get("lower_rate_control") else None,
                 "lower_rate_control":bool(r.get("lower_rate_control")),"status":"unavailable","replays":[]}
            start=perf_counter()
            try:
                item,v=grids[cid];msds=grid_at(v,rate)
                if not row["lower_rate_control"] and msds!=r["msds"]:raise ValueError("MSD differs from original R23")
                commands,check=prepare_group(root,item,v,[(dict(r,analysis_rate=rate),.93)])
                rows=commands[0]["rows"];check()
                row.update(msds=msds,geometry_sha256=v["rows_sha256"])
                features,series,_=analyze(rows,rate)
                row.update(status="ok",features=features);checks.append(check)
                for o in obs["rows"]:
                    if o["chart_id"]!=cid or rate_key(o["rate"])!=key:continue
                    try:
                        anchors=raw_mapping(root,item,v,rows);result,rp=replay_features(root,bykey[o["score_key"]],anchors,series,rate)
                        replays[rp]=result["replay_sha256"];row["replays"].append(result)
                    except (OSError,ValueError,KeyError,TypeError,ArithmeticError,NotImplementedError) as e:
                        row["replays"].append({"score_key":o["score_key"],"status":"unavailable","reason":str(e)})
                check()
            except (OSError,ValueError,KeyError,TypeError,ArithmeticError,NotImplementedError,IndexError) as e:row.update(status="unavailable",reason=str(e))
            row["seconds"]=perf_counter()-start;out["rows"].append(row)
            print(row["title"],rate,row["status"],flush=True)
        for check in checks:check()
        verify_primary_records(snap["path"],snap["ns"],snap["primary"],snap["token"])
        if overlay.load(dbpath,root,config,sha)!=snap["recovered"] or live.load(dbpath,root,config,sha)!=snap["live"]:raise ValueError("Geometry changed")
        if any(file_hash(p)!=h for p,h in replays.items()):raise ValueError("Replay changed")
        if (installed_token(root)!=token or file_hash(path)!=p["profile_sha256"] or file_hash(dbpath)!=before
            or file_hash(report_path)!=rh or file_hash(observed_path)!=oh):raise ValueError("Evidence changed")
    out.update(passed=any(r["status"]=="ok" for r in out["rows"]),counts=dict(Counter(r["status"] for r in out["rows"])),
               elapsed_seconds=perf_counter()-tick,notes="Case study only. Feedback refers to original recommended rates; lower rates are unplayed counterfactual feature comparisons. Structural BPM is not Mania Hub classification. Ethan uses OD9 and integer-ms tap/hold heads; replay bins require current exact head mapping and exact recorded totals, not historical geometry proof or full execution coverage. No rating authorization.")
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","report","observed","output"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a.db,a.report,a.observed)
    except (ImportError,OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as e:r={"kind":"native527_pattern_pilot_v1","passed":False,"reason":str(e)}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print("Pattern pilot:",r["passed"]);return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
