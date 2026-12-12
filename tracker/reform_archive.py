"""Permanent read-only Reform V1/V2 archive audit.

Use an explicitly trusted catalog ZIP and a validated Phase 3 closure.
No personal paths, frozen profile hashes, partial charts or Dan aggregation.
"""
import argparse
from collections import Counter,defaultdict
from contextlib import nullcontext,ExitStack
import hashlib
import json
import math
from pathlib import Path
import zipfile
import zlib

from .verified_clears import (Shape,osu_shape,canonical_notes,fingerprint,find_sources,
    validate_native,installed_audited_noteskins,rejudge,credit)
from .player_dan import load_report,validate_trial
from .profile import read_profile
from .replay_clock import sm_timing_clock
from .replay_geometry import simfile_objects
from .vendor import chart_loader as loader
from .replay_judge import ReplayJudge,CachedReplayJudge
from .reform_timing import signature,fixed_rate_proof,two_stage_diagnostic
from .reform_credentials import unify,regression,evidence_digest,identity

ERRORS=(OSError,ValueError,TypeError,KeyError,ArithmeticError,StopIteration,EOFError,zlib.error)


def sha(b):return hashlib.sha256(b).hexdigest()


def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024**2),b""):h.update(block)
    return h.hexdigest()


def read_catalog(path,expected_sha):
    """Catalog identity is explicitly approved by caller, not inferred from ZIP name."""
    actual=digest(path)
    if actual!=expected_sha.lower():raise ValueError("catalog SHA256 differs from trusted manifest")
    by_fp=defaultdict(list);by_pattern=defaultdict(list);shapes={};ids=set()
    with zipfile.ZipFile(path) as z:
        if len(z.namelist())!=len(set(z.namelist())) or z.testzip() is not None:
            raise ValueError("catalog duplicate names or CRC error")
        catalog=json.loads(z.read("catalog-v2.json"))
        if (catalog["schema"]!="reform-local-catalog-v2" or
            catalog.get("ordinary_ratings_modified") is not False or
            catalog.get("registry_membership_inferred") is not False):
            raise ValueError("unsupported archive catalog")
        if sha(z.read("sources/songlist.txt"))!=catalog["songlist_sha256"]:
            raise ValueError("songlist hash mismatch")
        for e in catalog["entries"]:
            if not e["can_scan_direct"]:continue
            key=e["file_sha256"]
            if e["reference_id"] in ids:raise ValueError("duplicate reference identity")
            ids.add(e["reference_id"])
            if e["archive_version"] in ("V1","V2") and e.get("course_subtype")!="intro":
                identity(e)
            if key not in shapes:
                raw=z.read(e["blob"])
                if sha(raw)!=key:raise ValueError("reference hash mismatch")
                shapes[key]=osu_shape(raw)
            ref=shapes[key]
            if (fingerprint(ref,with_od=False)!=e["note_fingerprint"] or
                fingerprint(ref)!=e["note_od_fingerprint"] or ref.hp!=e["hp"] or ref.od!=e["od"]):
                raise ValueError("reference fingerprint/OD/HP mismatch")
            by_fp[e["note_fingerprint"]].append((e,ref))
            if e["original_full_chart_policy"]=="candidate_requires_full_geometry" and e.get("original_rate_evidence"):
                rate=e["original_rate_evidence"]["rate"]
                if type(rate) not in (int,float) or not math.isfinite(rate) or rate<=0:
                    raise ValueError("invalid documented rate")
                by_pattern[signature(ref.notes)].append((e,ref))
    if digest(path)!=actual:raise ValueError("catalog changed during read")
    return by_fp,by_pattern,actual,catalog["original_archive_sha256"]


def source_shape(path,index):
    if path.suffix.casefold()==".osu":
        if index!="single":raise ValueError("invalid OSU selector")
        return osu_shape(path.read_bytes()),0
    data=loader.load_chart_file(path)
    choices=[c for c in data["charts"] if c["index"]==int(index)]
    if len(choices)!=1:raise ValueError("unresolved difficulty")
    c=choices[0];clock=sm_timing_clock(data,c)
    rows=list(loader._parse_sm_rows(c["note_data"]))
    if any(len(s)!=4 or any(x not in "0123M" for x in s.upper()) for _,s in rows):
        raise ValueError("special notes other than mines")
    if any(not clock.is_judgable(beat) for beat,s in rows if any(x in "123" for x in s)):
        raise ValueError("unjudgeable playable row")
    _,mines,rolls,holds,objects,lifts=simfile_objects(rows,clock)
    if rolls or lifts:raise ValueError("unsupported roll/lift")
    shape=Shape(tuple((c,h,t if kind=="hold" else None) for c,h,t,kind in objects),None,None,data["format"])
    canonical_notes(shape.notes)
    return shape,len(mines)


def evaluate(a,*,live_report=None):
    root=a.root.resolve(strict=True);profile=a.profile.resolve(strict=True)
    cache=Path(getattr(a,"cache",None) or root/"Cache/cache.db")
    before=(digest(profile),digest(cache))
    if live_report is None:
        # Standalone CLI retains its strict validated closure requirement.
        if not zipfile.is_zipfile(a.report):raise ValueError("validated closure ZIP required")
        report,report_sha=load_report(a.report)
        with zipfile.ZipFile(a.report) as z:meta=json.loads(z.read("run-metadata.json"))
        if before!=(meta["profile_before"],meta["cache_before"]):
            raise ValueError("profile/cache differs from closure snapshot")
    else:
        # Internal path only: caller has just validated the complete current
        # replay report. No new standalone raw-report bypass is exposed.
        report=live_report
        info=report.get("incremental",{})
        if (report.get("schema")!="replay-profile-pilot-v12" or
            report.get("summary",{}).get("considered")!=len(report.get("scores",{})) or
            info.get("ordinary_rating_policy_changed") is not False or
            before!=(info.get("profile_sha256"),info.get("dependencies",{}).get("cache"))):
            raise ValueError("current incremental report differs from native profile/cache")
        report_sha=sha(json.dumps(report["scores"],sort_keys=True,separators=(",",":"),allow_nan=False).encode())
    by_fp,by_pattern,cat_sha,archive_sha=read_catalog(a.catalog,a.catalog_sha256)
    native,issues=read_profile(profile);scores={s.score_key:s for s in native}
    if live_report is not None and set(scores)!=set(report['scores']):
        raise ValueError('current report score inventory differs')
    noteskins=installed_audited_noteskins(root)
    eligible={k:t for k,t in report["scores"].items() if t.get("status")=="simulated" and
              t.get("credit_eligible") is not False and .4<t.get("rate",0)<2.5}
    roots=a.source_dir or [root/"Songs"]
    if any(not p.is_dir() for p in roots):raise ValueError("invalid source directory")
    inventory=getattr(a,"inventory_store",None)
    wanted={t["file_sha256"] for t in eligible.values()}
    if inventory is not None:
        from .incremental_index import indexed_sources
        from .cache_namespace import credential_namespace
        from .incremental_store import digest as key_digest
        source_provider=getattr(a,"source_provider",None)
        if source_provider is not None:
            found,scan=source_provider(roots,wanted)
        else:
            found,scan=indexed_sources(inventory,roots,wanted,
                workers=getattr(a,"index_workers",2),quick=getattr(a,"quick_inventory",False))
        matcher_namespace=credential_namespace()
        refs_by_id={e["reference_id"]:(e,ref) for group in by_fp.values() for e,ref in group}
    else:
        found,scan=find_sources(roots,wanted)
    negative=None
    if inventory is not None and getattr(a,"cache_negative_matches",False):
        from .credential_no_match import NoMatchCache
        negative=NoMatchCache(inventory,matcher_namespace,"reform",cat_sha)
    grouped=defaultdict(list)
    for k,t in eligible.items():grouped[t["variant_key"]].append((k,t))
    counts=Counter();matches=[];pending=[];attempts=[];below=[];precision=[]
    sim_cache={}
    positive=getattr(a,"positive_evidence",None)
    judge_state=getattr(a,"judge_state",None)
    with (nullcontext(None) if a.audit_only else ReplayJudge(a.upstream.resolve(strict=True))) as raw_judge:
        judge=CachedReplayJudge(raw_judge,judge_state) if raw_judge is not None and judge_state is not None else raw_judge
        for i,(variant,plays) in enumerate(sorted(grouped.items()),1):
            _,t=plays[0];path=found.get(t["file_sha256"]);index=variant.split(":")[-1]
            try:
                if path is None:raise ValueError("source_missing")
                if digest(path)!=t["file_sha256"]:raise ValueError("source_hash_changed")
                negative_key=None
                if negative is not None:
                    # The old gate checks all plays of the variant. Include
                    # their distinct inventory signatures, not the score keys.
                    signatures=sorted({(p["note_count"],p.get("source_mines",0),p.get("source_rolls",0)) for _,p in plays})
                    negative_key=negative.key(path,t["file_sha256"],index,signatures)
                    if negative.contains(negative_key):
                        counts["no_match"]+=len(plays);continue
                shape,mine_count=source_shape(path,index)
                if digest(path)!=t["file_sha256"]:raise ValueError("source_hash_changed_during_parse")
                if any(len(shape.notes)!=p["note_count"] or mine_count!=p.get("source_mines",0)
                       or p.get("source_rolls",0) for _,p in plays):
                    raise ValueError("source inventory differs")
                # Cache only geometry correspondence, not score credit.
                # Source bytes and normalized shape are still validated.
                cached=None
                if inventory is not None:
                    match_key=key_digest([matcher_namespace,cat_sha,variant,shape.notes,shape.od,shape.hp,mine_count])
                    cached=inventory.get("reform_matches",match_key)
                if cached is not None:
                    mapped=[(*refs_by_id[rid],relation,proof) for rid,relation,proof in cached]
                    counts["match_cache_hits"]+=1
                else:
                    exact=by_fp.get(fingerprint(shape,with_od=False),[])
                    mapped=[(e,ref,"exact_playable_geometry_mines_present" if mine_count else "exact_geometry",None) for e,ref in exact]
                    if not mapped:
                        for e,ref in by_pattern.get(signature(shape.notes),[]):
                            rate=e["original_rate_evidence"]["rate"]
                            proof=fixed_rate_proof(shape.notes,ref.notes,rate)
                            if proof:
                                mapped.append((e,ref,"documented_rate_compatible" if proof["rounding_compatible"] else "timing_diagnostic_only",proof))
                    if inventory is not None:
                        inventory.put("reform_matches",match_key,[(e["reference_id"],relation,proof) for e,ref,relation,proof in mapped])
                        counts["match_cache_misses"]+=1
                for e,ref,relation,proof in mapped:
                    if proof and not proof["rounding_compatible"]:
                        rate=proof["required_rate"]
                        models=two_stage_diagnostic(shape.notes,ref.notes,rate)
                        precision.append({"variant_key":variant,"song":t.get("song"),
                            "reference_id":e["reference_id"],"archive_version":e["archive_version"],
                            "strict_proof":proof,"candidate_converters":models,
                            "eligible_rate_scores":[sk for sk,p in plays if p["rate"]+1e-9>=rate],
                            "credit_eligible":False})
                if not mapped:
                    if negative is not None:negative.remember(negative_key)
                    counts["no_match"]+=len(plays);continue
                counts["matched_variants"]+=1;counts["matched_scores"]+=len(plays)
                if mine_count:counts["matched_scores_with_mines"]+=len(plays)
                for e,ref,relation,proof in mapped:
                    rec={"variant_key":variant,"song":t.get("song"),"pack":t.get("pack"),"source_mines":mine_count,
                         "reference_id":e["reference_id"],"archive_version":e["archive_version"],"archive_path":e["archive_path"],
                         "kind":e["kind"],"skillset":e["skillset"],"level":e["level"],"reference_od":e["od"],
                         "reference_hp":e["hp"],"reference_sha256":e["file_sha256"],"relationship":relation,"rate_evidence":proof}
                    rec["scores"]=[]
                    matches.append(rec)
                    for sk,t in plays:
                        required=proof["required_rate"] if proof else 1.
                        item={"score_key":sk,"played_rate":t["rate"],"required_rate":required,
                              "relative_rate":t["rate"]/required,"ordinary_od":t["od"],
                              "ordinary_accuracy_v1":t["simulation"]["accuracy_v1_percent"]}
                        rec["scores"].append(item)
                        if t["rate"]+1e-9<required:
                            item["status"]="below_required_rate";continue
                        if proof and not proof["rounding_compatible"]:
                            item["status"]="timing_diagnostic_only";continue
                        if shape.format=="osu" and (shape.hp<ref.hp or (e["kind"]=="course" and (shape.hp!=ref.hp or shape.od!=ref.od))):
                            item["status"]="OD_HP_mismatch";continue
                        if e["archive_version"] not in ("V1","V2") or e.get("course_subtype")=="intro":
                            item["status"]="historical_reference_only";continue
                        if a.audit_only:
                            item["status"]="awaiting_rejudge";continue
                        try:
                            validate_trial(t)
                            score=scores[sk]
                            if digest(path)!=t["file_sha256"]:raise ValueError("source changed before rejudge")
                            timeline,inp_sha=validate_native(score,t,root,noteskins=noteskins)
                            cache_key=(sk,ref.od)
                            if cache_key not in sim_cache:
                                entry={"reference_od":ref.od,"side":"rc"}
                                if positive is None:
                                    sim,clock=rejudge(path,index,shape,entry,t,score,timeline,judge,root=root)
                                else:
                                    sim,clock=positive.run(rejudge,path,index,shape,entry,t,score,timeline,judge,root=root,input_sha=inp_sha)
                                sim_cache[cache_key]=(sim,clock,inp_sha)
                            sim,clock,previous_input_sha=sim_cache[cache_key]
                            if inp_sha!=previous_input_sha:raise ValueError("input changed between archive references")
                            result=credit({"kind":e["kind"],"side":"rc","level":e["level"]},sim["accuracy_v1_percent"]/100)
                            if result is None:
                                item["status"]="below_credit_window";below.append({"score_key":sk,"reference_id":e["reference_id"]});continue
                            item["status"]="local_archive_clear" if result["status"]=="verified_clear" else "local_archive_near_clear"
                            attempts.append({k:v for k,v in rec.items() if k!="scores"}|item|{
                                "accuracy":result["accuracy"],"bar":result["bar"],"course_raw_dan":result["course_raw_dan"],
                                "input_sha256":inp_sha,"simulation":sim,"clock":clock,"ordinary_simulation_reproduced":True,
                                "registry_membership_inferred":False,"player_dan_credit":None})
                        except ERRORS as exc:
                            item["status"]="pending";pending.append({"score_key":sk,"reference_id":e["reference_id"],"reason":str(exc)})
            except ERRORS as exc:
                counts[str(exc)]+=len(plays)
            if i%100==0:print("Variants:",i,"/",len(grouped),flush=True)
    if (digest(profile),digest(cache))!=before:raise ValueError("profile/cache changed during audit")
    return {"schema":"local-reform-audit-v2","source_catalog_sha256":cat_sha,"original_archive_sha256":archive_sha,
            "phase3_report_sha256":report_sha,"profile_hash":before[0],"cache_hash":before[1],
            "eligible_scores":len(eligible),"scan":scan,"counts":dict(counts),"matches":matches,
            **({"negative_match_cache":negative.metrics()} if negative is not None else {}),
            "local_attempts":attempts,"evidence_sha256":evidence_digest(attempts),
            "unified_reform":unify(attempts),"timing_diagnostics":precision,
            "below_credit_window":below,"pending":pending,"profile_issues":issues,"audit_only":a.audit_only,
            "ordinary_ratings_modified":False,"registry_membership_inferred":False,
            "partial_replays_supported":False,"player_dan_credit":None}


def read_baseline(path):
    with zipfile.ZipFile(path) as z:
        if z.testzip() is not None:raise ValueError("baseline CRC error")
        return json.loads(z.read("reform-local-audit.json"))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--catalog",type=Path,required=True)
    p.add_argument("--catalog-sha256",required=True)
    p.add_argument("--report",type=Path,required=True)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--profile",type=Path,required=True)
    p.add_argument("--upstream",type=Path,required=True)
    p.add_argument("--source-dir",type=Path,action="append")
    p.add_argument("--baseline",type=Path,help="Optional previously validated archive audit ZIP")
    p.add_argument("--audit-only",action="store_true")
    p.add_argument("--inventory-db",type=Path,help="Optional persistent index and correspondence cache")
    p.add_argument("--state-cache",type=Path,help="Optional exact replay request cache")
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.audit_only and a.baseline:p.error("baseline comparison requires rejudging")
    from .incremental_store import Store
    from .dan import DanStateCache
    protected={a.catalog.resolve(),a.report.resolve(),a.profile.resolve(),a.output.resolve()}
    if a.baseline:protected.add(a.baseline.resolve())
    caches=[p.resolve() for p in (a.inventory_db,a.state_cache) if p is not None]
    if len(caches)!=len(set(caches)) or any(p in protected or p.is_relative_to(a.root.resolve()) or p.is_relative_to(a.upstream.resolve()) for p in caches):
        p.error("caches must be separate from inputs and installations")
    with ExitStack() as stack:
        a.inventory_store=stack.enter_context(Store(a.inventory_db)) if a.inventory_db else None
        a.judge_state=stack.enter_context(DanStateCache(a.state_cache)) if a.state_cache else None
        data=evaluate(a)
        if a.judge_state is not None:data["replay_cache"]=a.judge_state.summary()
    if a.baseline:
        old=read_baseline(a.baseline)
        for k in ("source_catalog_sha256","phase3_report_sha256","profile_hash","cache_hash"):
            if old.get(k)!=data[k]:raise ValueError("baseline input differs: "+k)
        data["regression"]=regression(old["local_attempts"],data["local_attempts"])
    with zipfile.ZipFile(a.output,"x",compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("reform-local-audit.json",json.dumps(data,indent=2,ensure_ascii=True,allow_nan=False))
    u=data["unified_reform"]
    print(json.dumps({"evidence_rows":u["evidence_rows"],"unique_scores":u["unique_scores"],
        "clear_credentials":u["clear_credentials"],"near_only_credentials":u["near_only_credentials"],
        "timing_diagnostics":len(data["timing_diagnostics"]),"pending":len(data["pending"]),
        "regression":data.get("regression")},indent=2))
    return 1 if data.get("regression",{}).get("passed") is False else 0


if __name__=="__main__":raise SystemExit(main())
