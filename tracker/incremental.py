"""Phase 5 incremental update CLI, using the existing full replay pipeline.

By default every score is revalidated; the native Dan and replay workers
reuse their exact request caches. Whole-chart checkpoint reuse is opt-in
until the real-profile equivalence benchmark passes. Opt-in deferred reuse
requires bounded, corroborated group outcomes. No changes to scoring policies.
"""
import argparse
import copy
from collections import defaultdict,Counter
from functools import partial
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from .incremental_store import Store,digest,file_hash,stat_token,changes,canonical_path,io_path
from .incremental_index import discover,scan,native_hints
from .cache_namespace import backend_namespace,script_namespace
from .__main__ import import_profile
from .charts import build_index
from .profile import discover_profiles
from .dan import DanStateCache,default_dan_engine
from .replay_judge import UPSTREAM_REV
from .bundled_runtime import node_binary,reference_tree,child_flags
from .replay_parallel import worker_count,execute_profile,ReplaySession
from .replay_rice_pilot import summarize_results
from .replay_geometry import osu_lifts_disabled
from .incremental_fast import FileProof,reusable,independent_context,score_context,deferred_group,read_deferred,DEFERRED_SECONDS

def timed(fn,*args,**kwargs):
    start=time.perf_counter()
    return fn(*args,**kwargs),round(time.perf_counter()-start,6)

def optional_hash(p):
    return file_hash(p) if io_path(p).is_file() else None

def dependencies(a):
    # Global cache changes conservatively invalidate checkpoints. Raw
    # request caches still hit when inputs to the engines are unchanged.
    cache=a.cache
    node=Path(shutil.which(a.node) or a.node).resolve(strict=True)
    upstream=reference_tree(a.upstream)
    theory=getattr(a,"theory",os.environ.get("MANIAHUB_THEORETICAL_RATE_ENGINE"))
    theory=Path(theory).resolve() if theory else None
    return {"root":str(a.root),"code":backend_namespace(),"scripts":script_namespace(),
            "python":sys.version,"upstream":upstream,"engine":file_hash(a.engine),
            "node":file_hash(node),"node_version":subprocess.check_output([str(node),"--version"],**child_flags()).decode().strip(),
            "cache":file_hash(cache),"cache_wal":optional_hash(Path(str(cache)+"-wal")),
            "prefs":optional_hash(a.root/"Save/Preferences.ini"),
            "theoretical":None if theory is None else [str(theory),optional_hash(theory),optional_hash(theory.with_suffix(theory.suffix+".json"))],
            "manifest":optional_hash(a.manifest) if a.manifest else None}

def group_signatures(report,root,*,proof=None,contexts=None,source_hashes=None):
    root=canonical_path(root)
    save=canonical_path(root/"Save",strict=False)
    grouped=defaultdict(list)
    for p in report["scores"]:grouped[p["chart_key"]].append(p)
    # Hash actual replay/source bytes once in this audit, not once per score.
    hashes={};resolved={}
    def resolve(p):
        if p not in resolved:resolved[p]=canonical_path(p,strict=False)
        return resolved[p]
    def check(p):
        p=resolve(p)
        if p not in hashes:hashes[p]=proof.hash_resolved(p) if proof is not None else optional_hash(p)
        return hashes[p]
    keys={};rows={}
    for ck,plays in grouped.items():
        chart=report["charts"].get(ck)
        candidates=report.get("replay_candidates",{}).get(ck,[])
        paths={}
        for c in ([chart] if chart else [])+list(candidates):
            p=c.get("path")
            if p:
                sha=check(p)
                if sha!=c.get("file_sha256"):raise ValueError("source changed since import: "+str(p))
                paths[p]=sha
        if source_hashes is not None:source_hashes[ck]=paths
        if contexts is not None:contexts[ck]=score_context(report,ck,plays,paths)
        for play in plays:
            sk=play["score_key"]
            # Include absent files as well: later arrivals invalidate the key.
            if not sk or Path(sk).name!=sk or "/" in sk or chr(92) in sk or sk in (".",".."):
                raise ValueError("unsafe score key")
            inputs={}
            for name in ("Replays","ReplaysV2","InputData"):
                p=root/"Save"/name/sk
                if not resolve(p).is_relative_to(save):raise ValueError("replay outside Save")
                inputs[name]=check(p)
            compressed=root/"Save/InputData"/(sk+"z")
            if not resolve(compressed).is_relative_to(save):raise ValueError("compressed replay outside Save")
            inputs["InputDataCompressed"]=check(compressed)
            rows[sk]=(digest([play,inputs]),{"chart_key":ck,"inputs":inputs})
        keys[ck]=digest([plays,chart,candidates,report.get("chart_issues",{}).get(ck,[]),
                         paths,[(p["score_key"],rows[p["score_key"]][0]) for p in plays]])
    return grouped,keys,rows

def stable_group(rows):
    # Do not reuse partial, missing, ambiguous or diagnostic outcomes.
    return bool(rows) and all(r.get("status")=="simulated" and r.get("credit_eligible") is not False
        and r.get("simulation",{}).get("status")=="simulated" and r.get("player_dan_credit") is None
        for r in rows.values())

def run(a):
    metrics={};start=time.perf_counter()
    # Keep the original profile key stable even when all reads use a snapshot.
    profile_identity=str(a.profile)
    snapshot=getattr(a,"profile_snapshot",None)
    if snapshot is not None:
        profile_identity=str(canonical_path(a.profile,strict=False))
        a=copy.copy(a);a.profile=snapshot
    profile_before=file_hash(a.profile)
    global_dep,metrics["dependency_seconds"]=timed(dependencies,a)
    if a.index==a.state or a.output in (a.index,a.state):raise ValueError("separate paths required")
    with Store(a.index) as store,store.job("profile_update"):
        with DanStateCache(a.state) as state:
            state.db.execute("PRAGMA journal_mode=WAL")
            provider=None
            if a.discovery!="legacy":
                provider=partial(discover,store,deep=a.discovery=="deep",extra_roots=a.source_dir,workers=a.index_workers,
                                 quick=getattr(a,"fast_metadata",False) and not a.force)
            report,metrics["import_seconds"]=timed(import_profile,a.root,a.profile,a.cache,state=state,
                    replay_candidates=True,discovery_provider=provider)
            import_stats=state.summary()
        if a.manifest:
            from .replay_external_sources import add_external_osu_candidates
            report["external_source_audit"],metrics["external_sources_seconds"]=timed(add_external_osu_candidates,report,a.manifest)
        experimental=getattr(a,"reuse_scores",False) and not a.force
        diag=experimental and getattr(a,"reuse_diagnostics",False)
        deferred=diag and a.reuse_groups and getattr(a,"reuse_deferred",False)
        fast=getattr(a,"fast_metadata",False) and not a.force
        proof=FileProof(store,fast) if experimental or fast else None
        source_hashes={} if experimental else None
        signature_start=time.perf_counter()
        groups,keys,snap=group_signatures(report,a.root,proof=proof,source_hashes=source_hashes)
        metrics["signature_seconds"]=round(time.perf_counter()-signature_start,6)
        reuse_start=time.perf_counter()
        old=store.previous(profile_identity);delta=changes(old,snap)
        results={};dirty=[];cache_hits=0;individual_hits=0;individual_groups=0;stats=Counter();misses=Counter()
        individual_keys={}
        group_keys={}
        promote=set();deferred_hits=0;deferred_scores=0;deferred_written=0;deferred_expiry=None
        for ck,plays in groups.items():
            key=group_keys[ck]=digest([global_dep,keys[ck]])
            saved=store.get("validated_group",key) if a.reuse_groups and not a.force else None
            if isinstance(saved,dict) and set(saved)=={p["score_key"] for p in plays} and (
                stable_group(saved) or (diag and all(reusable(r,diagnostics=True) for r in saved.values()))):
                results.update(saved);cache_hits+=1
                continue
            if deferred:
                entry=store.get("deferred_group_r44",key)
                saved=read_deferred(entry,plays,report,time.time())
                if saved is not None:
                    results.update(saved);cache_hits+=1;deferred_hits+=1;deferred_scores+=len(saved)
                    expiry=entry["created"]+DEFERRED_SECONDS
                    deferred_expiry=expiry if deferred_expiry is None else min(deferred_expiry,expiry)
                    continue
            # A whole-group hit needs neither the per-rate context nor per-score digests.
            if experimental and independent_context(report,ck):
                context=score_context(report,ck,plays,source_hashes[ck])
                for play in plays:
                    sk=play["score_key"]
                    individual_keys[sk]=digest([global_dep,context,snap[sk][0]])
            for p in plays:
                sk=p["score_key"]
                hit=store.get("validated_score",individual_keys[sk]) if experimental and sk in individual_keys else None
                if reusable(hit,diagnostics=diag):
                    results[sk]=hit;individual_hits+=1
            if any(p["score_key"] not in results for p in plays):dirty.append(ck)
            else:
                individual_groups+=1
                if a.reuse_groups:promote.add(ck)
        metrics["individual_keys_computed"]=len(individual_keys)
        metrics["deferred_groups_reused"]=deferred_hits
        metrics["deferred_scores_reused"]=deferred_scores
        if deferred_expiry is not None:metrics["deferred_expiry"]=deferred_expiry
        metrics["groups_total"]=len(groups);metrics["groups_reused"]=cache_hits
        metrics["groups_reused_individually"]=individual_groups
        metrics["groups_dirty"]=len(dirty)
        metrics["scores_to_evaluate"]=len(report["scores"])-len(results)
        metrics["scores_reused"]=len(results)
        metrics["individual_scores_reused"]=individual_hits
        metrics["reuse_lookup_seconds"]=round(time.perf_counter()-reuse_start,6)
        evaluated_keys=set()
        pilot_start=time.perf_counter()
        # Bounded chunks give cancellation checkpoints. Each chunk keeps
        # every played rate/score of a ChartKey together for tie resolution.
        with ReplaySession(a.engine,a.upstream,a.node,a.state,workers=a.workers,replay_cache=not a.no_replay_cache) as session:
            for i in range(0,len(dirty),a.batch_groups):
                batch=dirty[i:i+a.batch_groups]
                selected={p["score_key"] for ck in batch for p in groups[ck] if p["score_key"] not in results}
                part=execute_profile(report,a.root,a.engine,a.upstream,a.node,a.state,
                             workers=a.workers,selected_keys=selected,full=True,replay_cache=not a.no_replay_cache,session=session)
                if set(part["scores"])!=selected:raise ValueError("incomplete replay chunk")
                results.update(part["scores"]);evaluated_keys.update(selected)
                for k,v in part["performance"]["cache_hits"].items():stats[k]+=v
                for k,v in part["performance"]["cache_misses"].items():misses[k]+=v
                # Check all external/global dependencies and input bytes before
                # checkpointing; avoid storing results if Etterna is writing.
                if file_hash(a.profile)!=profile_before or (proof is None and dependencies(a)!=global_dep):
                    raise ValueError("profile or execution dependencies changed during run")
                _,current,_=group_signatures({"scores":[p for ck in batch for p in groups[ck]],
                       "charts":report["charts"],"replay_candidates":report.get("replay_candidates",{}),
                       "chart_issues":report.get("chart_issues",{})},a.root,proof=proof)
                for ck in batch:
                    if current[ck]!=keys[ck]:raise ValueError("group inputs changed during replay")
                    rows={p["score_key"]:results[p["score_key"]] for p in groups[ck]}
                    if proof is None:
                        if stable_group(rows):store.put("validated_group",group_keys[ck],rows)
                    # Experimental checkpoints publish only after final dependency validation.
                print(f"Profile: {len(results)}/{len(report['scores'])} scores",flush=True)
        metrics["replay_batches"]=session.batches
        metrics["pilot_seconds"]=round(time.perf_counter()-pilot_start,6)
        metrics["evaluated_statuses"]=dict(Counter(results[k].get("status","unknown") for k in results if k in evaluated_keys))
        validation_start=time.perf_counter()
        if file_hash(a.profile)!=profile_before or dependencies(a)!=global_dep:
            raise ValueError("profile or execution dependencies changed before publication")
        if proof is not None:proof.verify(strict=not fast)
        _,final_keys,final_snap=group_signatures(report,a.root,proof=proof)
        if final_keys!=keys or final_snap!=snap:raise ValueError("group inputs changed before publication")
        if proof is not None:
            proof.publish()
            metrics["file_proof"]=dict(proof.stats)
            with store.db:
                promoted=0
                for ck in [*dirty,*sorted(promote)]:
                    if ck not in promote:
                        store.db.execute("DELETE FROM artifacts WHERE kind=? AND key=?",("deferred_group_r44",group_keys[ck]))
                    rows={p["score_key"]:results[p["score_key"]] for p in groups[ck]}
                    if stable_group(rows) or (diag and all(reusable(r,diagnostics=True) for r in rows.values())):
                        store.db.execute("INSERT OR REPLACE INTO artifacts VALUES(?,?,?)",
                            ("validated_group",group_keys[ck],json.dumps(rows,allow_nan=False,separators=(",",":"))))
                        if ck in promote:promoted+=1
                    elif deferred and ck in dirty and set(rows)<=evaluated_keys and deferred_group(rows,groups[ck],report):
                        # All results freshly evaluated together; do not extend
                        # expiry on a hit or change existing credit policy.
                        created=time.time()
                        expiry=created+DEFERRED_SECONDS
                        deferred_expiry=expiry if deferred_expiry is None else min(deferred_expiry,expiry)
                        store.db.execute("INSERT OR REPLACE INTO artifacts VALUES(?,?,?)",
                            ("deferred_group_r44",group_keys[ck],json.dumps(
                                {"schema":1,"created":created,"rows":rows},allow_nan=False,separators=(",",":"))))
                        deferred_written+=1
                    if experimental and ck not in promote:
                        for sk,row in rows.items():
                            if sk in individual_keys and reusable(row,diagnostics=diag):
                                store.db.execute("INSERT OR REPLACE INTO artifacts VALUES(?,?,?)",
                                    ("validated_score",individual_keys[sk],json.dumps(row,allow_nan=False,separators=(",",":"))))
            metrics["groups_promoted"]=promoted
        if deferred_expiry is not None:metrics["deferred_expiry"]=deferred_expiry
        metrics["deferred_groups_written"]=deferred_written
        metrics["checkpoint_validation_seconds"]=round(time.perf_counter()-validation_start,6)
        ordered={p["score_key"]:results[p["score_key"]] for p in report["scores"]}
        result=summarize_results(ordered,full=True,lifts_disabled=osu_lifts_disabled(a.root))
        result["discovery_audit"]=report.get("discovery_audit")
        if a.manifest:result["external_source_audit"]=report["external_source_audit"]
        result["performance"]={"workers":a.workers,"cache_hits":dict(stats),"cache_misses":dict(misses),
            "import_cache":import_stats,**metrics,"elapsed_seconds_before_write":round(time.perf_counter()-start,6)}
        result["incremental"]={"policy":"incremental_profile_v1","delta":{k:len(v) for k,v in delta.items()},
            "changed_scores":delta,"profile_sha256":profile_before,"dependencies":global_dep,
            "ordinary_rating_policy_changed":False,"group_reuse_enabled":a.reuse_groups and not a.force,
            "individual_reuse_enabled":experimental,"diagnostic_reuse_enabled":diag,"deferred_reuse_enabled":deferred,"metadata_trust_enabled":fast}
        if snapshot is not None:result["incremental"]["profile_identity"]=profile_identity
        # Only a completely validated current report can feed credentials.
        from .player_dan import aggregate
        from .profile_view import make_view
        from .incremental_credentials import evaluate_credentials
        print("Stage: Aggregating Dan ratings",flush=True)
        aggregation,metrics["aggregation_seconds"]=timed(aggregate,result)
        print("Stage: Auditing course references",flush=True)
        (reform,registry),metrics["credential_seconds"]=timed(evaluate_credentials,a,result,store,timings=metrics)
        final_start=time.perf_counter()
        if file_hash(a.profile)!=profile_before or dependencies(a)!=global_dep:
            raise ValueError("profile or dependencies changed during credential evaluation")
        if proof is not None:proof.verify()
        result["profile_view"]=make_view(result,aggregation,reform,registry)
        if reform is not None:result["reform_audit"]=reform
        if registry is not None:result["mania_hub_audit"]=registry
        metrics["final_validation_seconds"]=round(time.perf_counter()-final_start,6)
        result["performance"].update(metrics)
        result["performance"]["elapsed_seconds_before_write"]=round(time.perf_counter()-start,6)
        print("Stage: Publishing validated backend report",flush=True)
        # Publish complete output first; retain checkpoint rows if cancelled.
        temp=a.output.with_name(a.output.name+".tmp")
        with temp.open("x",encoding="utf-8") as f:json.dump(result,f,ensure_ascii=True,allow_nan=False,separators=(",",":"))
        if a.output.exists():raise ValueError("output already exists")
        temp.replace(a.output)
        store.replace_snapshot(profile_identity,snap,view=result["profile_view"])
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--profile",type=Path)
    p.add_argument("--profile-snapshot",type=Path,help="read immutable XML copy; retain --profile as publication identity")
    p.add_argument("--cache",type=Path);p.add_argument("--index",type=Path,required=True)
    p.add_argument("--state",type=Path,required=True);p.add_argument("--output",type=Path,required=True)
    p.add_argument("--engine",type=Path,default=default_dan_engine());p.add_argument("--upstream",type=Path,required=True)
    p.add_argument("--node",default="node");p.add_argument("--workers",default="auto")
    p.add_argument("--index-workers",type=int,default=2);p.add_argument("--batch-groups",type=int,default=256)
    p.add_argument("--discovery",choices=("legacy","pack","deep"),default="legacy")
    p.add_argument("--source-dir",type=Path,action="append",default=[]);p.add_argument("--manifest",type=Path)
    p.add_argument("--reuse-groups",action="store_true",help="experimental strict whole-chart checkpoints")
    p.add_argument("--reuse-scores",action="store_true",help="experimental independent score checkpoints")
    p.add_argument("--reuse-diagnostics",action="store_true",help="reuse completed no-credit diagnostics with --reuse-scores")
    p.add_argument("--reuse-deferred",action="store_true",help="bounded whole-group retry cache for corroborated outcomes")
    p.add_argument("--fast-metadata",action="store_true",help="opt-in trust of unchanged file metadata for hash reuse")
    p.add_argument("--force",action="store_true");p.add_argument("--no-replay-cache",action="store_true")
    p.add_argument("--reform-catalog",type=Path);p.add_argument("--reform-sha256")
    p.add_argument("--verified-references",type=Path);p.add_argument("--verified-practice",action="store_true")
    p.add_argument("--inventory-only",action="store_true")
    a=p.parse_args();a.root=a.root.resolve(strict=True)
    if not a.profile:
        profiles=discover_profiles(a.root)
        if len(profiles)!=1:p.error("specify --profile")
        a.profile=profiles[0]
    # The native profile may be between atomic renames after capture.
    a.profile=a.profile.resolve(strict=a.profile_snapshot is None);a.cache=(a.cache or a.root/"Cache/cache.db").resolve(strict=True)
    a.upstream=a.upstream.resolve(strict=True);a.engine=a.engine.resolve(strict=True)
    a.node=node_binary(a.node)
    a.workers=worker_count(a.workers)
    a.index=a.index.resolve();a.state=a.state.resolve();a.output=a.output.resolve()
    protected={a.profile,a.cache,a.engine}
    if a.profile_snapshot is not None:
        a.profile_snapshot=a.profile_snapshot.resolve(strict=True)
        if a.profile_snapshot in protected or a.profile_snapshot.is_relative_to(a.root) or a.profile_snapshot.is_relative_to(a.upstream):p.error("snapshot must be separate and outside protected installations")
        if a.inventory_only:p.error("snapshot is for profile updates only")
        protected.add(a.profile_snapshot)
    if bool(a.reform_catalog)!=bool(a.reform_sha256):p.error("Reform catalog requires explicit trusted SHA256")
    if a.reform_catalog:a.reform_catalog=a.reform_catalog.resolve(strict=True);protected.add(a.reform_catalog)
    if a.verified_references:
        a.verified_references=a.verified_references.resolve(strict=True)
        if not a.verified_references.is_dir():p.error("verified reference directory required")
        if any(x.is_relative_to(a.verified_references) for x in (a.index,a.state,a.output)):p.error("output/cache must be outside references")
    if a.manifest:a.manifest=a.manifest.resolve(strict=True);protected.add(a.manifest)
    if os.environ.get("MANIAHUB_THEORETICAL_RATE_ENGINE"):
        theory=Path(os.environ["MANIAHUB_THEORETICAL_RATE_ENGINE"]).resolve()
        protected.update((theory,theory.with_suffix(theory.suffix+".json")))
    if len({a.index,a.state,a.output})!=3 or any(x in protected or x.is_relative_to(a.root) or x.is_relative_to(a.upstream)
            for x in (a.index,a.state,a.output)) or a.output.exists():p.error("use separate new output and cache paths outside protected installations")
    if a.batch_groups<1 or not 1<=a.index_workers<=4:p.error("invalid worker/batch count")
    if a.inventory_only:
        native=build_index(a.root,a.cache)
        with Store(a.index) as store:
            out=[scan(store,d,native=native_hints(native),workers=a.index_workers,strict=a.force)
                 for d in [a.root/"Songs",*a.source_dir]]
        with a.output.open("x",encoding="utf-8") as f:json.dump(out,f,indent=2)
        print(json.dumps(out,indent=2));return 0 if all(x["complete"] for x in out) else 1
    result=run(a)
    print(json.dumps({"summary":result["summary"],"performance":result["performance"],
        "delta":result["incremental"]["delta"]},indent=2))
    return 0

if __name__=="__main__":raise SystemExit(main())
