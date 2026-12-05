"""Phase 5 incremental update CLI, using the existing full replay pipeline.

By default every score is revalidated; the native Dan and replay workers
reuse their exact request caches. Whole-chart checkpoint reuse is opt-in
until the real-profile equivalence benchmark passes. Unresolved or
diagnostic groups are always retried. No changes to scoring policies.
"""
import argparse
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
from .incremental_index import discover,scan,native_hints,namespace
from .__main__ import import_profile
from .charts import build_index
from .profile import discover_profiles
from .dan import DanStateCache,default_dan_engine
from .replay_judge import UPSTREAM_REV
from .replay_parallel import worker_count,execute_profile
from .replay_rice_pilot import summarize_results
from .replay_geometry import osu_lifts_disabled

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
    upstream=subprocess.check_output(["git","-C",str(a.upstream),"rev-parse",UPSTREAM_REV+"^{tree}"]).decode().strip()
    theory=os.environ.get("MANIAHUB_THEORETICAL_RATE_ENGINE")
    theory=Path(theory).resolve() if theory else None
    scripts=Path(__file__).resolve().parents[1]/"scripts"
    return {"root":str(a.root),"code":namespace(),"scripts":digest([(p.name,file_hash(p)) for p in sorted(scripts.glob("*.mjs"))]),
            "python":sys.version,"upstream":upstream,"engine":file_hash(a.engine),
            "node":file_hash(node),"node_version":subprocess.check_output([str(node),"--version"]).decode().strip(),
            "cache":file_hash(cache),"cache_wal":optional_hash(Path(str(cache)+"-wal")),
            "prefs":optional_hash(a.root/"Save/Preferences.ini"),
            "theoretical":None if theory is None else [str(theory),optional_hash(theory),optional_hash(theory.with_suffix(theory.suffix+".json"))],
            "manifest":optional_hash(a.manifest) if a.manifest else None}

def group_signatures(report,root):
    root=canonical_path(root)
    save=canonical_path(root/"Save",strict=False)
    grouped=defaultdict(list)
    for p in report["scores"]:grouped[p["chart_key"]].append(p)
    # Hash actual replay/source bytes once in this audit, not once per score.
    hashes={}
    def check(p):
        p=canonical_path(p,strict=False)
        if p not in hashes:hashes[p]=optional_hash(p)
        return hashes[p]
    keys={};rows={};sources={}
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
        sources[ck]=paths
        for play in plays:
            sk=play["score_key"]
            # Include absent files as well: later arrivals invalidate the key.
            if not sk or Path(sk).name!=sk or "/" in sk or chr(92) in sk or sk in (".",".."):
                raise ValueError("unsafe score key")
            inputs={}
            for name in ("Replays","ReplaysV2","InputData"):
                p=root/"Save"/name/sk
                if not canonical_path(p,strict=False).is_relative_to(save):raise ValueError("replay outside Save")
                inputs[name]=check(p)
            compressed=root/"Save/InputData"/(sk+"z")
            if not canonical_path(compressed,strict=False).is_relative_to(save):raise ValueError("compressed replay outside Save")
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
    profile_before=file_hash(a.profile)
    global_dep,metrics["dependency_seconds"]=timed(dependencies,a)
    if a.index==a.state or a.output in (a.index,a.state):raise ValueError("separate paths required")
    with Store(a.index) as store,store.job("profile_update"):
        with DanStateCache(a.state) as state:
            state.db.execute("PRAGMA journal_mode=WAL")
            provider=None
            if a.discovery!="legacy":
                provider=partial(discover,store,deep=a.discovery=="deep",extra_roots=a.source_dir,workers=a.index_workers)
            report,metrics["import_seconds"]=timed(import_profile,a.root,a.profile,a.cache,state=state,
                    replay_candidates=True,discovery_provider=provider)
            import_stats=state.summary()
        if a.manifest:
            from .replay_external_sources import add_external_osu_candidates
            report["external_source_audit"]=add_external_osu_candidates(report,a.manifest)
        groups,keys,snap=group_signatures(report,a.root)
        old=store.previous(str(a.profile));delta=changes(old,snap)
        results={};dirty=[];cache_hits=0;stats=Counter();misses=Counter()
        for ck,plays in groups.items():
            key=digest([global_dep,keys[ck]])
            saved=store.get("validated_group",key) if a.reuse_groups and not a.force else None
            if isinstance(saved,dict) and set(saved)=={p["score_key"] for p in plays} and stable_group(saved):
                results.update(saved);cache_hits+=1
            else:dirty.append(ck)
        metrics["groups_total"]=len(groups);metrics["groups_reused"]=cache_hits
        metrics["scores_reused"]=len(results)
        pilot_start=time.perf_counter()
        # Bounded chunks give cancellation checkpoints. Each chunk keeps
        # every played rate/score of a ChartKey together for tie resolution.
        for i in range(0,len(dirty),a.batch_groups):
            batch=dirty[i:i+a.batch_groups]
            selected={p["score_key"] for ck in batch for p in groups[ck]}
            part=execute_profile(report,a.root,a.engine,a.upstream,a.node,a.state,
                         workers=a.workers,selected_keys=selected,full=True,replay_cache=not a.no_replay_cache)
            if set(part["scores"])!=selected:raise ValueError("incomplete replay chunk")
            results.update(part["scores"])
            for k,v in part["performance"]["cache_hits"].items():stats[k]+=v
            for k,v in part["performance"]["cache_misses"].items():misses[k]+=v
            # Check all external/global dependencies and input bytes before
            # checkpointing; avoid storing results if Etterna is writing.
            if file_hash(a.profile)!=profile_before or dependencies(a)!=global_dep:
                raise ValueError("profile or execution dependencies changed during run")
            _,current,_=group_signatures({"scores":[p for ck in batch for p in groups[ck]],
                   "charts":report["charts"],"replay_candidates":report.get("replay_candidates",{}),
                   "chart_issues":report.get("chart_issues",{})},a.root)
            for ck in batch:
                if current[ck]!=keys[ck]:raise ValueError("group inputs changed during replay")
                rows={p["score_key"]:results[p["score_key"]] for p in groups[ck]}
                if stable_group(rows):store.put("validated_group",digest([global_dep,keys[ck]]),rows)
            print(f"Profile: {len(results)}/{len(report['scores'])} scores",flush=True)
        metrics["pilot_seconds"]=round(time.perf_counter()-pilot_start,6)
        if file_hash(a.profile)!=profile_before or dependencies(a)!=global_dep:
            raise ValueError("profile or execution dependencies changed before publication")
        _,final_keys,final_snap=group_signatures(report,a.root)
        if final_keys!=keys or final_snap!=snap:raise ValueError("group inputs changed before publication")
        ordered={p["score_key"]:results[p["score_key"]] for p in report["scores"]}
        result=summarize_results(ordered,full=True,lifts_disabled=osu_lifts_disabled(a.root))
        result["discovery_audit"]=report.get("discovery_audit")
        if a.manifest:result["external_source_audit"]=report["external_source_audit"]
        result["performance"]={"workers":a.workers,"cache_hits":dict(stats),"cache_misses":dict(misses),
            "import_cache":import_stats,**metrics,"elapsed_seconds_before_write":round(time.perf_counter()-start,6)}
        result["incremental"]={"policy":"incremental_profile_v1","delta":{k:len(v) for k,v in delta.items()},
            "changed_scores":delta,"profile_sha256":profile_before,"dependencies":global_dep,
            "ordinary_rating_policy_changed":False,"group_reuse_enabled":a.reuse_groups and not a.force}
        # Publish complete output first; retain checkpoint rows if cancelled.
        temp=a.output.with_name(a.output.name+".tmp")
        with temp.open("x",encoding="utf-8") as f:json.dump(result,f,ensure_ascii=True,allow_nan=False,separators=(",",":"))
        if a.output.exists():raise ValueError("output already exists")
        temp.replace(a.output)
        store.replace_snapshot(str(a.profile),snap)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--profile",type=Path)
    p.add_argument("--cache",type=Path);p.add_argument("--index",type=Path,required=True)
    p.add_argument("--state",type=Path,required=True);p.add_argument("--output",type=Path,required=True)
    p.add_argument("--engine",type=Path,default=default_dan_engine());p.add_argument("--upstream",type=Path,required=True)
    p.add_argument("--node",default="node");p.add_argument("--workers",default="auto")
    p.add_argument("--index-workers",type=int,default=2);p.add_argument("--batch-groups",type=int,default=256)
    p.add_argument("--discovery",choices=("legacy","pack","deep"),default="legacy")
    p.add_argument("--source-dir",type=Path,action="append",default=[]);p.add_argument("--manifest",type=Path)
    p.add_argument("--reuse-groups",action="store_true",help="experimental strict whole-chart checkpoints")
    p.add_argument("--force",action="store_true");p.add_argument("--no-replay-cache",action="store_true")
    p.add_argument("--inventory-only",action="store_true")
    a=p.parse_args();a.root=a.root.resolve(strict=True)
    if not a.profile:
        profiles=discover_profiles(a.root)
        if len(profiles)!=1:p.error("specify --profile")
        a.profile=profiles[0]
    a.profile=a.profile.resolve(strict=True);a.cache=(a.cache or a.root/"Cache/cache.db").resolve(strict=True)
    a.upstream=a.upstream.resolve(strict=True);a.engine=a.engine.resolve(strict=True)
    a.workers=worker_count(a.workers)
    a.index=a.index.resolve();a.state=a.state.resolve();a.output=a.output.resolve()
    protected={a.profile,a.cache,a.engine}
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
