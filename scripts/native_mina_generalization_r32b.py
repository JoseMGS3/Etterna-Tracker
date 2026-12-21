"""R32B: paired family-aware library search, research only."""
import argparse
from collections import Counter
from pathlib import Path
from statistics import mean
from tracker.incremental_store import file_hash
from . import native_mina_generalization_r32 as r32
from . import native_mina_prospective_r30 as r30
from .native_mina_leoblack_audit import bound_json,analyze_cell
from .native_mina_supported_gain_audit import R23_SHA
from .native_mina_generalization_r32_model import grouped_rows
from .native_mina_supported_search import screen
from .native_mina_supported_model import fit,predict
from .native_mina_playability_r31_model import exposure,completion_scenario
from .native_mina_pattern_features import analyze
from .native_mina_temporal_model import fatigue
from .native_mina_local_execution import local_bins
from .native_mina_gain_batch import prepare_group
from .native_mina_pattern_audit import raw_mapping
from .native_mina_execution_envelope_audit import gain
from .native_mina_service import NativeMinaService
from .native_mina_desktop_gain import read_baseline_scores
from .native_mina_export import write_new
from .native_mina_rating import rate_key

KIND="native527_generalization_r32b_v1"
R32A_SHA="85d43674032315d29dbb38dfb054755c8cf4cff0593e15101dd342168c4080ff"
ARMS={"A":"msd_strain","B":"msd_strain","C":"local_calibrated","D":"supported"}
BUDGETS=(96,192,384)

def excluded_families(family,played,attempts,prior_cases):
    keys=set(played)|{r["chart_key"] for r in attempts}|{r["chart_key"] for r in prior_cases}
    return {family[k] for k in keys if k in family}

def attempt_evidence(attempts,family):
    out={}
    for r in attempts:
        if r["outcome"] not in ("completed","abandoned","failed"):continue
        k=family[r["chart_key"]]
        out.setdefault(k,dict(r,chart_key=k))
    return list(out.values())

def ranked(rows,arm,limit=12):
    ready=[r for r in rows if r.get("admitted") and r["strategy_gain"][arm]>0]
    ready.sort(key=lambda r:(-r["strategy_gain"][arm],-r["models"]["supported"]["robust_p90"],r["chart_key"],r["rate"]))
    out=[];seen=set()
    for r in ready:
        if r["family"] in seen:continue
        seen.add(r["family"]);out.append(r)
        if len(out)==limit:break
    return out

def compact(r,arm):
    return {"chart_id":r["chart_id"],"chart_key":r["chart_key"],"family":r["family"],"title":r["title"],"rate":r["rate"],
            "msd":r["msds"]["Overall"],"dominant":r["dominant"],"strategy":arm,"predictor":ARMS[arm],
            "point":r["models"][ARMS[arm]]["point"],"robust_p90":r["models"]["supported"]["robust_p90"],
            "robust_p93":r["models"]["supported"]["robust_p93"],"completion":r["completion"],
            "strategy_gain":r["strategy_gain"],"global_gain":r["global_gain"],
            "conditional_gain":{k:v["expected_gain"] for k,v in r["gains"].items()},
            "gain":r["strategy_gain"][arm]}

def queue(rows):
    orders={a:ranked(rows,a,limit=len(rows)) for a in ARMS}
    seen=set();out=[]
    # Three picks per strategy at most. Rotate first strategy in each block.
    for j in range(3):
        arms=list(ARMS)
        for a in arms[j:]+arms[:j]:
            for r in orders[a]:
                if r["family"] in seen:continue
                seen.add(r["family"]);out.append(compact(r,a));break
    return out

def comparisons(rows):
    out={}
    for n in BUDGETS:
        rs=rows[:n];ready=[r for r in rs if r.get("admitted")]
        top={a:ranked(rs,a) for a in ARMS}
        out[str(n)]={"evaluated":len(rs),"admitted":len(ready),"admitted_families":len({r["family"] for r in ready}),
            "reasons":dict(Counter(k for r in rs for k in r.get("reasons",[]))),
            "strategies":{a:{"top":[compact(r,a) for r in v],"mean_projected_gain":mean(r["strategy_gain"][a] for r in v) if v else None,
                            "max_projected_gain":v[0]["strategy_gain"][a] if v else None} for a,v in top.items()},
            "top_family_overlap":{a:{b:len({r["family"] for r in top[a]}&{r["family"] for r in top[b]}) for b in ARMS} for a in ARMS}}
    return out

def search(a,db,root,config,engine,sha,grids,prepared,scores,path,proof,native,history,features,cells,replays,family,attempts,analyzer,checks,grid):
    r23=bound_json(a.recommendations,R23_SHA)
    if not r23["passed"]:raise ValueError("Invalid R23 evidence")
    xml,_=read_baseline_scores(path)
    blocked=excluded_families(family,{s.chart_key for s in xml},attempts,r23["cases"]["hybrid_both"]["recommendations"])
    eligible={cid:(item,v) for cid,(item,v) in grids.items() if item[2] in family and family[item[2]] not in blocked}
    evidence=attempt_evidence(attempts,family)
    tr=grouped_rows(history,family);model=fit(tr,features,cells,replays)
    print("R32B screen",len(eligible),"charts, training",len(tr),"historical scores",flush=True)
    candidates,stats=screen(db,eligible,prepared.before,scores,model[0],model[4],budget=max(BUDGETS))
    rows=[];cache={};geometry={}
    with NativeMinaService(a.db,dict(config,mina527_cache=False),engine=engine,timeout=60) as service:
        for i,p in enumerate(candidates,1):
            key=p["chart_key"];fid=family[key];cid=p["chart_id"];rate=p["rate"]
            row=dict(p,family=fid,admitted=False,status="unavailable")
            try:
                if fid in blocked or p["played"] or p["pb"] is not None:raise ValueError("Previously played family entered search")
                item,v=eligible[cid];commands,check=prepare_group(root,item,v,[({"analysis_rate":rate},.93)])
                geom=commands[0]["rows"];check()
                f,series,_=analyze(geom,rate);f["fatigue"]=fatigue(geom,rate,series);f.pop("seconds",None)
                report,groups,vec=analyze_cell(analyzer,geom,rate)
                iv=[{"pattern":k[0],"bpm_bin":k[1],"mixed":k[2],"intervals":xs} for k,xs in groups.items()]
                ex=exposure(f,{"report":report,"interval_groups":iv})
                _,counts=local_bins(geom,rate,series,iv);bins={k:(n,0) for k,n in counts.items()}
                pred,r,add=predict(model,dict(p,chart_key=fid),f,bins);sup=pred["supported"]
                completion=completion_scenario({"chart_key":fid,"exposure":ex},evidence)
                reasons=[];gains={};values={};global_values={}
                if not sup["supported"]:reasons.append("outside_full_support")
                if sup["robust_p90"]<.7 or sup["robust_p93"]<.5:reasons.append("weak_quality")
                if not reasons:
                    chart={"chart_id":cid,"chart_key":key,"analysis_rate":rate}
                    for arm in sorted(set(ARMS.values())):
                        g=gain(service,root,grids,prepared,chart,None,pred[arm]["distribution"],cache,checks)
                        gains[arm]=g
                        if not g["complete_domain"] or g["expected_gain"] is None:reasons.append("unresolved_gain_domain:"+arm)
                    if not reasons:
                        values={a:gains[arm]["expected_gain"]*(1 if a=="A" else completion["local_scenario"]) for a,arm in ARMS.items()}
                        global_values={a:gains[arm]["expected_gain"]*completion["global_scenario"] for a,arm in ARMS.items()}
                        if max(values.values())<=0:reasons.append("nonpositive_all_arms")
                check();checks.append(check)
                row.update(status="ok",models=pred,risk=r,additive=add,exposure=ex,completion=completion,
                           gains=gains,strategy_gain=values,global_gain=global_values,reasons=reasons,admitted=not reasons)
                if row["admitted"]:
                    anchors=raw_mapping(root,item,v,geom)
                    heads=sum(m.bit_count() for m,t in geom)
                    if heads!=len(anchors) or heads!=r["heads"]:raise ValueError("Candidate head inventory differs")
                    geometry[(key,rate_key(rate))]=(item,v,heads,r30.digest(r30.encode(sorted((x,y,t) for (x,y),t in anchors.items()))))
            except (OSError,ValueError,KeyError,TypeError,ArithmeticError,RuntimeError,NotImplementedError,IndexError) as exc:
                row.update(status="unavailable",admitted=False,reason=str(exc))
            rows.append(row)
            if i%24==0 or i==len(candidates):print("R32B detailed",i,"/",len(candidates),flush=True)
    q=queue(rows);meta=r30.library_index(db);lookup={(r["chart_key"],rate_key(r["rate"])):r for r in rows}
    # Optional desktop preview. Save the verified anchors for each admissible
    # rate so replacements never inherit another chart's geometry.
    if getattr(a, "preview_pool", None) is not None:
        for r in rows:
            if not r["admitted"]:continue
            item,v,heads,anchor=geometry[(r["chart_key"],rate_key(r["rate"]))]
            a.preview_pool.append({"chart_id":r["chart_id"],"rate":r["rate"],"item":list(item),"geometry":v,
                "heads":heads,"anchor_sha256":anchor,"library_metadata":{k:meta[r["chart_id"]].get(k)
                for k in ("title","pack","difficulty","description","variant_key","chart_key","chart_id")}})
    entries=[]
    for i,c in enumerate(q,1):
        k=(c["chart_key"],rate_key(c["rate"]));r=lookup[k];item,v,heads,anchor=geometry[k]
        # R30 audit interface expects a single conditional gain field; keep
        # all three distributions and all four strategy scores as well.
        forecast=dict(r,gain=r["gains"][ARMS[c["strategy"]]])
        entries.append({"index":i,"queue":c,"forecast":forecast,"item":list(item),"geometry":v,
                        "heads":heads,"anchor_sha256":anchor,"library_metadata":{k:meta[c["chart_id"]].get(k) for k in ("title","pack","difficulty","description","variant_key","chart_key","chart_id")}})
    prior={s.score_key:r30.score_hash(s) for s in xml}
    if len(prior)!=len(xml):raise ValueError("Duplicate score keys")
    if file_hash(a.recommendations)!=R23_SHA:raise ValueError("R23 evidence changed")
    manifest={"kind":KIND,"r32a_sha256":R32A_SHA,"frozen_at":r30.now(),"root":str(root),"profile_path":str(path),
              "engine_sha256":sha,"installed_keys":sorted(native),"rating":proof,"grid_fingerprint":grid,
              "prior_score_hashes":prior,"prior_rows":scores,"entries":entries,"pareto_comparison":{}}
    return {"kind":KIND,"passed":bool(q) and all(r["status"]=="ok" for r in rows),
            "r32a_sha256":R32A_SHA,"rating":proof,"grid_fingerprint":grid,"grid_charts":len(grids),
            "eligible_grid_charts":len(eligible),"excluded_families":len(blocked),
            "unmapped_grid_charts":sum(item[2] not in family for item,v in grids.values()),
            "training_scores":len(tr),"completion_training_families":len(evidence),"screen":stats,"support_policy":model[4],
            "rows":rows,"budgets":comparisons(rows),"queue":q,
            "notes":"Full eligible library MSD screen, nested 96/192/384 detailed cells, shared support and complete gain domain for all arms. Historical cohort frozen at R29; exact current rating. Earliest attempt per family; completion scenario not calibrated. No comfort labels, no session context optimization. Selection comparison is projected, not observed strategy superiority."},manifest

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","rating-folder","r25-report","r25-cache","r28-report","local-cache","r29-report","r30-report","r30-folder","r31-report","r31-folder","analyzer","r32a-report","recommendations","folder","output"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if a.output.exists() or a.folder.exists():raise FileExistsError("New output and folder required")
    try:
        prior=bound_json(a.r32a_report,R32A_SHA)
        result,m=r32.run(a,reuse=prior,search_fn=search)
        if file_hash(a.r32a_report)!=R32A_SHA:raise ValueError("R32A report changed")
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError,RuntimeError,NotImplementedError,IndexError) as e:
        result={"kind":KIND,"passed":False,"reason":str(e)}
    r30.dump(a.output,result)
    if result["passed"]:
        m["report_sha256"]=file_hash(a.output);a.folder.mkdir(parents=True,exist_ok=False)
        r30.dump(a.folder/"frozen.json",m);write_new(a.folder/"frozen.sha256",file_hash(a.folder/"frozen.json").encode("ascii"))
        for e in m["entries"]:print(e["index"],e["queue"]["title"],e["queue"]["rate"],e["queue"]["strategy"],e["library_metadata"])
    print("R32B:",result["passed"],result.get("reason",""));return 0 if result["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
