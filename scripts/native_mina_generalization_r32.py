"""R32A: immutable historical cohort, geometry families, session and attempt audit."""
import argparse,gzip,json
from collections import Counter,defaultdict
from pathlib import Path
from statistics import mean
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_insights import clean_model_score,timestamp
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from . import native_mina_prospective_r30 as r30
from . import native_mina_playability_r31 as r31
from .native_mina_reconciled_baseline import reconcile
from .native_mina_desktop_gain import current_grids,personal_rows
from .native_mina_gain_batch import prepare_group
from .native_mina_temporal_audit import feature_identity
from .native_mina_leoblack_features import load_r25
from .native_mina_leoblack_audit import bound_json
from .native_mina_leoblack import Analyzer
from .native_mina_local_execution import decode_counts
from .native_mina_supported_gain_audit import R28_SHA,R28_CACHE_SHA
from .native_mina_rating import rate_key
from .native_mina_playability_r31_model import completion_scenario
from .native_mina_generalization_r32_model import families,backtest,signature
from .native_mina_perf import encode as geometry_encode

KIND="native527_generalization_r32a_v1"
R25_SHA="56f1c349e2d963e5dcf1a867b1cbce1aed2074cf158dd3d36954d5752fac0b7f"
R31_SHA="e911bbaa79cfce57673e07622bc2e8992699357862fa31aa68c6093bbab08a42"

def r25_cache_binding(report):
    # Caller has already verified the immutable R25 report against R25_SHA.
    # Its own recorded feature-cache hash is the authoritative binding.
    h=report["feature_cache_sha256"]
    if report["kind"]!="native527_temporal_history_v1" or report["passed"] is not True or not isinstance(h,str) or len(h)!=64 or any(c not in "0123456789abcdef" for c in h):
        raise ValueError("Invalid original R25 feature cache binding")
    return h

def attempt_analysis(attempts,family):
    # All attempts remain observations, even if two are equivalent charts.
    # Exclude entire target family; train on earliest attempt per other family.
    loo=[]
    for x in attempts:
        past={}
        for y in attempts:
            if family[y["chart_key"]]==family[x["chart_key"]]:continue
            k=family[y["chart_key"]]
            past.setdefault(k,dict(y,chart_key=k))
        p=completion_scenario(dict(x,chart_key=family[x["chart_key"]]),list(past.values()))
        loo.append({"round":x["round"],"chart_key":x["chart_key"],"family":family[x["chart_key"]],"outcome":x["outcome"],"scenario":p})
    # Descriptive LOO, not a future forecast; original R31 remains prospective.
    return {"n":len(attempts),"completed":sum(x["outcome"]=="completed" for x in attempts),
            "families":len({family[x["chart_key"]] for x in attempts}),
            "loo_brier":{k:mean((x["scenario"][k]-(x["outcome"]=="completed"))**2 for x in loo) for k in ("global_scenario","local_scenario")},
            "rows":loo,"notes":"First recorded attempt per other family, leave-family-out descriptive, both rounds used. No comfort labels."}

def run(a,*,reuse=None,search_fn=None):
    if (reuse is None)!=(search_fn is None):raise ValueError('Family reuse requires a search callback')
    r25=bound_json(a.r25_report,R25_SHA);r28=bound_json(a.r28_report,R28_SHA)
    r29=bound_json(a.r29_report,r30.R29_SHA);r31r=bound_json(a.r31_report,R31_SHA)
    if not all(r["passed"] for r in (r25,r28,r29,r31r)):raise ValueError("Prior audit failed")
    m30,h30=r30.load(a.r30_folder);m31,h31=r31.load(a.r31_folder)
    r30r=bound_json(a.r30_report,r31.R30_SHA)
    if not r30r["passed"] or r30r["manifest_sha256"]!=h30 or r31r["manifest_sha256"]!=h31:raise ValueError("Frozen attempt manifest differs")
    for m,h,folder,r in ((m30,h30,a.r30_folder,r30r),(m31,h31,a.r31_folder,r31r)):
        events,jh,started,finished=r30.journal(folder,m,h)
        if jh!=r["journal_sha256"] or started is not None or finished!=len(m["entries"]):raise ValueError("Attempt journal differs")
    if file_hash(a.local_cache)!=R28_CACHE_SHA or r28["local_cache_sha256"]!=R28_CACHE_SHA or r29["local_cache_sha256"]!=R28_CACHE_SHA:raise ValueError("R28 local cache differs")
    for name,h in r28["implementation_sha256"].items():
        if file_hash(Path(__file__).resolve().parent/name)!=h:raise ValueError("Original R28 implementation differs")
    cache_sha=r25_cache_binding(r25)
    pid=feature_identity();cached,_=load_r25(a.r25_cache,cache_sha,pid)
    local={}
    with gzip.open(a.local_cache,"rt",encoding="utf-8") as f:
        header=json.loads(next(f))
        if header["kind"]!=r28["kind"] or header["temporal_feature_identity"]!=pid or header["implementation_sha256"]!=r28["implementation_sha256"]:raise ValueError("Local cache header differs")
        for line in f:
            e=json.loads(line)
            if e["cell"] in local:raise ValueError("Duplicate local cell")
            local[e["cell"]]=e
    if set(local)!=set(cached) or len(local)!=r28["verified_cells"]:raise ValueError("Original cell inventory differs")
    analyzer=Analyzer(a.analyzer)
    if analyzer.proof!=header["analyzer"]:raise ValueError("Analyzer differs")
    expected={p["score_key"] for p in r25["replays"]}
    if len(expected)!=r25["history_rows"]:raise ValueError("Original history key inventory differs")
    bycell={(e["chart_id"],rate_key(e["rate"])):k for k,e in cached.items()}
    if len(bycell)!=len(cached):raise ValueError("Ambiguous historical cells")
    features={};bins_by_score={};replays={};geometries={};geometry_hashes={};checks=[];attempts=[];errors=[]
    dbhash=file_hash(a.db)
    with exclusive(update_lock(a.db)),readonly(a.db,check=True) as db:
        db.execute("BEGIN");config,root,engine,sha=lib.config_root(a.db);native=cache_metadata(root)
        scores,prepared,proof,path,token,verify=reconcile(db,root,config,sha,a.rating_folder,native=native)
        if str(root)!=m30["root"] or str(path)!=m30["profile_path"] or sha!=m30["engine_sha256"] or sorted(native)!=m30["installed_keys"]:raise ValueError("Installation differs from historical experiment")
        grids,_,_,_=current_grids(a.db,root,config,sha,native=native,use_live_geometry=True)
        grid=r30.digest(lib.encode(sorted((cid,v) for cid,(_,v) in grids.items())))
        # Recover original eligibility and SSR labels from immutable R30
        # prior rows, not the present-day valid flags. The DB supplies
        # timestamps and chart links; original outer labels checked below.
        history=[p for p in personal_rows(db,grids,m30["prior_rows"]) if p["score_key"] in expected and clean_model_score(p) and timestamp(p.get("date_time")) is not None]
        missing=expected-{p["score_key"] for p in history}
        if missing or len(history)!=len(expected):raise ValueError("Historical cohort unavailable: "+str(len(missing))+" missing; recover geometry first")
        groups=defaultdict(list)
        for p in history:groups[(p["library_id"],rate_key(p["rate"]))].append(p)
        for (cid,rate),ps in sorted(groups.items()):
            k=bycell[(cid,rate)];e=cached[k];ce=local[k];item,v=grids[cid]
            if e["geometry_sha256"]!=v["rows_sha256"] or ce["geometry_sha256"]!=v["rows_sha256"] or e["chart_key"]!=item[2] or ce["chart_id"]!=cid or rate_key(ce["rate"])!=rate:raise ValueError("Historical geometry differs")
            bins=decode_counts(ce["bins"]);keys=list(bins)
            if keys!=sorted(keys) or any(m for n,m in bins.values()) or sum(n for n,m in bins.values())!=ce["heads"]:raise ValueError("Local bins differ")
            rs={r["score_key"]:r for r in ce["replays"]}
            if len(rs)!=len(ce["replays"]) or not set(rs)<={p["score_key"] for p in ps}:raise ValueError("Local replay membership differs")
            for p in ps:
                sk=p["score_key"];features[sk]=e["features"];bins_by_score[sk]=bins
                if sk in rs:
                    misses={}
                    for j,m in rs[sk]["misses"]:
                        if type(j) is not int or j in misses or not 0<=j<len(keys) or not 0<m<=bins[keys[j]][0]:raise ValueError("Invalid local replay count")
                        misses[j]=m
                    replays[sk]={key:(bins[key][0],misses.get(j,0)) for j,key in enumerate(keys)}
        if len(groups)!=len(cached) or len(replays)!=r28["replay_rows"] or sum(n for rs in replays.values() for n,m in rs.values())!=r28["replay_heads"] or sum(m for rs in replays.values() for n,m in rs.values())!=r28["replay_misses"]:raise ValueError("Historical local cache totals differ")
        if reuse is None:
            # Inspect every currently admitted chart, not only candidates.
            # A failed geometry is listed and cannot count as family evidence.
            for i,(cid,(item,v)) in enumerate(sorted(grids.items()),1):
                try:
                    commands,check=prepare_group(root,item,v,[({"analysis_rate":1.},.93)])
                    rows=commands[0]["rows"];key=item[2]
                    if key in geometry_hashes and geometry_hashes[key]!=v["rows_sha256"]:raise ValueError("Conflicting geometry for same ChartKey")
                    geometries[key]=signature(rows);geometry_hashes[key]=v["rows_sha256"];checks.append(check)
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError,RuntimeError,NotImplementedError) as exc:
                    errors.append({"chart_id":cid,"chart_key":item[2],"reason":str(exc)})
                if i%500==0:print("Family geometry",i,"/",len(grids),flush=True)
            bad={e["chart_key"] for e in errors}
            for key in bad:geometries.pop(key,None);geometry_hashes.pop(key,None)
            for m,r,roundno in ((m30,r30r,30),(m31,r31r,31)):
                for e,row in zip(m["entries"],r["rows"]):
                    c=e["queue"]
                    if c!=row["queue"]:raise ValueError("Attempt row differs")
                    geom,anchors,check,gproof=r30.prepare_frozen_geometry(root,tuple(e["item"]),e["geometry"],e,sha)
                    key=c["chart_key"]
                    gh=r30.digest(geometry_encode(geom))
                    if key in geometry_hashes and geometry_hashes[key]!=gh:raise ValueError("Attempt and library geometry differ")
                    geometries[key]=signature(geom);geometry_hashes[key]=gh;checks.append(check)
                    attempts.append({"round":roundno,"chart_key":key,"title":c["title"],"rate":c["rate"],"outcome":row["outcome"],"exposure":r31.extract(analyzer,geom,c["rate"])})
            if not {p["chart_key"] for p in history}<=geometries.keys():raise ValueError("Missing historical family geometry")
            family,edges=families(geometries,presigned=True)
            print("Family backtest",len(history),"scores",len(set(family.values())),"families",flush=True)
            result=backtest(history,features,bins_by_score,replays,family,r29)
        else:
            if reuse["kind"]!=KIND or not reuse["passed"] or reuse["grid_fingerprint"]!=grid or reuse["rating"]!=proof:
                raise ValueError("R32A grid or rating binding differs; rerun R32A on current snapshot")
            family=reuse["family_by_key"]
            if not {p["chart_key"] for p in history}<=family.keys():raise ValueError("Missing history family")
            attempts=reuse["attempts"]
            if len(attempts)!=24 or [(x["chart_key"],x["rate"],x["outcome"]) for x in attempts]!=[(x["queue"]["chart_key"],x["queue"]["rate"],x["outcome"]) for rr in (r30r,r31r) for x in rr["rows"]]:
                raise ValueError("R32A attempt evidence differs")
            result=search_fn(a,db,root,config,engine,sha,grids,prepared,scores,path,proof,native,history,features,bins_by_score,replays,family,attempts,analyzer,checks,grid)
        for check in checks:check()
        analyzer.verify();verify()
        final,_,_,_=current_grids(a.db,root,config,sha,native=native,use_live_geometry=True)
        if r30.digest(lib.encode(sorted((cid,v) for cid,(_,v) in final.items())))!=grid or file_hash(a.db)!=dbhash:raise ValueError("Current geometry or DB changed")
        for m,h,folder,r in ((m30,h30,a.r30_folder,r30r),(m31,h31,a.r31_folder,r31r)):
            if file_hash(folder/"frozen.json")!=h or r30.journal(folder,m,h)[1]!=r["journal_sha256"]:raise ValueError("Attempt evidence changed")
    for p,h in ((a.r25_report,R25_SHA),(a.r25_cache,cache_sha),(a.r28_report,R28_SHA),(a.local_cache,R28_CACHE_SHA),(a.r29_report,r30.R29_SHA),(a.r30_report,r31.R30_SHA),(a.r31_report,R31_SHA)):
        if file_hash(p)!=h:raise ValueError("Original evidence changed")
    if reuse is not None:return result
    members=defaultdict(list)
    for k,v in family.items():members[v].append(k)
    return {"kind":KIND,"passed":True,"rating":proof,"grid_charts":len(grids),"grid_fingerprint":grid,
            "family_keys":len(family),"families":len(members),"duplicate_families":{k:sorted(v) for k,v in members.items() if len(v)>1},
            "family_by_key":family,"edges":edges,"geometry_failures":errors,"backtest":result,
            "attempts":attempts,"completion":attempt_analysis(attempts,family),"r31_prospective_attempt_gain":r31r["attempt_gain_metrics"],
            "r31_prospective_completion":r31r["completion_metrics"],
            "notes":"Research only. Equal-mask timing tolerance 25ms max/5ms RMS, no edit-distance or time-scale detection. Cached historical features/replay counts pinned, not current replay bytes re-audited. Historical dates and links from current DB; original outer label/cohort parity checked. No global gain search yet."}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","rating-folder","r25-report","r25-cache","r28-report","local-cache","r29-report","r30-report","r30-folder","r31-report","r31-folder","analyzer","output"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:r=run(a)
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError,RuntimeError,NotImplementedError,IndexError) as exc:r={"kind":KIND,"passed":False,"reason":str(exc)}
    r30.dump(a.output,r);print("R32A:",r["passed"],r.get("reason",""),flush=True);return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
