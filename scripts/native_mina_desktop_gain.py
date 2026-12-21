"""6O.8.4: native527 desktop gain candidate, no rating publication.

Saved-profile reconstruction is not a live SCOREMAN snapshot. Require
all eight saved axes to match and reject ambiguous PB evidence. Source
MSD agreement is a prerequisite, not independent SSR geometry proof.
"""
import argparse
from collections import Counter,defaultdict,OrderedDict
from copy import deepcopy
from functools import lru_cache
from contextlib import closing
import json
import math
from pathlib import Path
import sqlite3
import time

from tracker.desktop_api import cache_metadata,readonly,native_summary
from tracker.desktop_charts import LibraryResolver,local_simfile
from tracker.desktop_insights import build_personal_model
from tracker.desktop_charts import recommendation_difficulty
from tracker.desktop_contributions import gain_candidate,SSR_GAIN_LIMIT
from tracker.incremental_store import file_hash,stat_token
from tracker.profile import read_profile,_load_xml
from tracker.desktop_runtime import exclusive,update_lock
from . import native_mina_library as library
from .native_mina_audit import SKILLS,numbers
from .native_mina_export import f32,digest,write_new
from .native_mina_rating import rate_key,selection_variants
from .native_mina_prepared_rating import PreparedGain
from .native_mina_gain import counterfactual
from .native_mina_service import NativeMinaService
from .native_mina_gain_batch import prepare_group,run_commands,chunks
from . import native_mina_legacy_overlay as overlay
from .native_mina_gain_scan import SourceScan
from .native_mina_accuracy_hybrid import blend,target as hybrid_target
from . import native_mina_live_geometry as live_geometry
from .native_mina_matrix import GRID,msd_interpolate,add,sub,mul

POLICY="native527_saved_profile_candidate_v1"
BASELINE_TOLERANCE=.0001
BUDGET_SECONDS=45
MAX_SCORES=200000
_BASELINE_SESSION=None
_GRID_SESSION=None

def metadata(db,key):
    r=db.execute("SELECT value FROM meta WHERE key=?",(key,)).fetchone()
    if r is None:raise ValueError("Missing published "+key)
    return json.loads(r[0])

def installed_token(root):
    paths=[root/"Cache/cache.db",root/"Cache/cache.db-wal",root/"Save/Preferences.ini"]
    return tuple(stat_token(p) if p.exists() else None for p in paths)

# Etterna 0.75.1 ScoreManager::AddScore, LoadFromNode and HandleNoCCPB
# compare SSRNormPercent directly, independently of the display preference.
# Keep Preferences.ini in installed_token for concurrent-change detection.

def reconstruct(scores,installed):
    """Keep all PB competitors, including invalid/old-version/CC scores.
    A tied overall PB is only interchangeable if every selection-relevant
    field agrees. Never choose by the expected rating.
    """
    rows=[];slots=defaultdict(list);seen=set()
    if len(scores)>MAX_SCORES:raise ValueError("Native score inventory exceeds bound")
    for s in scores:
        if s.score_key in seen:raise ValueError("Duplicate saved ScoreKey")
        seen.add(s.score_key)
        if s.chart_key not in installed:continue
        if (type(s.calc_version) is not int or type(s.valid) is not bool or type(s.no_chord_cohesion) is not bool
            or not isinstance(s.grade,str) or not s.grade or "\ufffd" in s.grade or type(s.ssr_norm_percent) not in (int,float)
            or not math.isfinite(s.ssr_norm_percent) or s.ssr_norm_percent>1 or not math.isfinite(s.rate) or s.rate<=0):
            raise ValueError("Incomplete saved score eligibility/accuracy: "+s.score_key)
        # HighScoreImpl initializes all eight axes to zero. CreateEttNode
        # omits SkillsetSSRs for nonpositive Wife/Overall or failed scores.
        # LoadFromEttNode leaves that zero array intact when the block is
        # absent. This is saved-load reconstruction, not a computed SSR.
        defaulted=not s.stored_ssrs
        if defaulted:values={k:0. for k in SKILLS}
        else:
            try:
                # Validate saved values before Float32 conversion: struct.pack
                # raises struct.error on None, not TypeError.
                raw=numbers({k:s.stored_ssrs[k] for k in SKILLS})
                if any(v>100 for v in raw.values()):raise ValueError("Saved SSR exceeds native rating bounds")
                values=numbers({k:f32(v) for k,v in raw.items()})
            except (KeyError,TypeError,ValueError,OverflowError) as exc:
                missing=[k for k in SKILLS if k not in s.stored_ssrs or s.stored_ssrs[k] is None]
                raise ValueError("Incomplete saved SSR vector: "+s.score_key+
                                 f"; missing/null axes={missing}; calc_version={s.calc_version}; valid={s.valid}; grade={s.grade}; no_cc={s.no_chord_cohesion}") from exc
        if any(v>100 for v in values.values()):raise ValueError("Saved SSR vector exceeds native rating bounds")
        row={"score_key":s.score_key,"chart_key":s.chart_key,"rate":f32(s.rate),"goal":f32(s.ssr_norm_percent),
             "calc_version":s.calc_version,"valid":s.valid,"no_cc":s.no_chord_cohesion,
             "failed":s.grade.casefold().endswith("failed"),"pb":False,"values":values,
             "ssr_source":"xml_loader_default_zero" if defaulted else "saved_xml"}
        rows.append(row);slots[(row["chart_key"],rate_key(row["rate"]))].append(row)
    ties=0
    for group in slots.values():
        high=max(s["goal"] for s in group);top=[s for s in group if s["goal"]==high]
        if len(top)>1:
            sig={(s["calc_version"],s["valid"],s["no_cc"],s["failed"],tuple(s["values"][k] for k in SKILLS)) for s in top}
            if len(sig)!=1:raise NotImplementedError("Ambiguous saved overall PB: "+top[0]["chart_key"])
            ties+=1
        min(top,key=lambda s:s["score_key"])["pb"]=True
    if not rows:raise ValueError("No installed saved scores")
    if not any(s["calc_version"]==527 and s["valid"] and s["no_cc"] and not s["failed"] for s in rows):raise ValueError("No eligible CalcVersion 527 scores")
    return rows,ties

def read_baseline_scores(path):
    scores,issues=read_profile(path)
    recovery=[i for i in issues if i.startswith("XML character recovery:")]
    blocked=[i for i in issues if not i.startswith("XML character recovery:")]
    if blocked:
        raise ValueError("Saved score inventory has blocking parser diagnostics: "+
                         " | ".join(i[:300] for i in blocked[:3])+
                         f" ({len(blocked)} blocking diagnostic(s))")
    if recovery:
        # The importer only substitutes illegal literal characters in memory.
        # Verify that no replacement character entered rating-relevant XML
        # names, identifiers, rates, eligibility or numerical fields.
        root=_load_xml(Path(path),[])
        critical={"SSRNormPercent","SSRCalcVersion","EtternaValid","NoChordCohesion",
                  "Grade","SkillsetSSRs","PlayerSkillsets","PlayerRating"}
        for section in (root.find("PlayerScores"),root.find("GeneralData")):
            if section is None:raise ValueError("Missing rating XML section after character recovery")
            for node in section.iter():
                if "\ufffd" in node.tag or any("\ufffd" in k for k in node.attrib):
                    raise ValueError("XML character recovery affected a structural rating field")
                for k in ("Key","Rate"):
                    if "\ufffd" in node.get(k,""):
                        raise ValueError("XML character recovery affected a score identity or rate")
                if node.tag in critical:
                    for field in node.iter():
                        if "\ufffd" in (field.text or "") or any("\ufffd" in v for v in field.attrib.values()):
                            raise ValueError("XML character recovery affected rating field: "+node.tag)
    return scores,recovery

def validate_published_inventory(db,scores,installed,profile,config):
    """The desktop view intentionally omits proven non-4K scores.
    Only allow omissions documented in the matching publication report,
    never scores that could participate in the current native 4K pool.
    """
    saved={s.score_key:s for s in scores}
    published={r[0] for r in db.execute("SELECT score_key FROM plays")}
    missing=set(saved)-published;extra=published-set(saved)
    in_scope={k for k in missing if saved[k].chart_key in installed}
    detail=f"saved={len(saved)}, published={len(published)}, missing={len(missing)}, extra={len(extra)}, missing_installed_4k={len(in_scope)}"
    if extra or in_scope:
        raise ValueError("Saved and published score inventories differ: "+detail)
    if not missing:return 0
    report_path=config.get("last_report")
    if not report_path or not Path(report_path).is_file():
        raise ValueError("Saved and published score inventories differ; matching publication report required: "+detail)
    report=json.loads(Path(report_path).read_text(encoding="utf-8"))
    view=report.get("profile_view") or {};inc=report.get("incremental") or {}
    if (not profile.get("published_at") or view.get("published_at")!=profile["published_at"]
        or view.get("profile_sha256")!=profile.get("profile_sha256")
        or inc.get("profile_sha256")!=profile.get("profile_sha256")
        or any(view.get(k)!=profile.get(k) for k in ("calculated_ratings","final_ratings"))):
        raise ValueError("Saved and published score inventories differ; publication report identity mismatch: "+detail)
    records=report.get("scores") or {}
    if set(records)!=set(saved):
        raise ValueError("Saved and published score inventories differ; backend report inventory mismatch: "+detail)
    for k,row in records.items():
        if row.get("chart_key")!=saved[k].chart_key or row.get("rate")!=saved[k].rate:
            raise ValueError("Saved and published score inventories differ; backend score identity mismatch: "+detail)
    ignored={k for k,row in records.items() if row.get("status")=="ignored_non_4k" and row.get("scope_evidence")}
    if missing!=ignored:
        raise ValueError("Saved and published score inventories differ; unproven omissions="+str(len(missing-ignored))+", unexpected published exclusions="+str(len(ignored-missing))+"; "+detail)
    return len(missing)

def prepare_baseline(db,root,config,*,native=None,inventory_token=None,session_key=None):
    global _BASELINE_SESSION
    profile=metadata(db,"profile")
    path=Path(profile.get("native_profile") or "").resolve(strict=True)
    if path!=Path(config["profile"]).resolve(strict=True) or not path.is_relative_to((root/"Save/LocalProfiles").resolve()):
        raise ValueError("Published profile differs from selected installation")
    sha=profile.get("profile_sha256")
    if file_hash(path)!=sha:raise ValueError("Saved profile changed; Reload before SSR Gain")
    token=installed_token(root) if inventory_token is None else inventory_token
    if installed_token(root)!=token:raise ValueError("Native inventory changed before baseline")
    installed=set(cache_metadata(root) if native is None else native)
    key=(session_key,str(root),str(path),sha,token,frozenset(installed))
    cached=_BASELINE_SESSION
    if session_key is not None and cached is not None and cached[0]==key:
        scores,rows,prepared,proof=cached[1:]
        excluded=validate_published_inventory(db,scores,installed,profile,config)
        if proof["saved"]!=profile.get("ratings") or excluded!=proof["published_non4k_exclusions"]:
            raise ValueError("Published saved baseline differs from cached proof")
        if file_hash(path)!=sha or installed_token(root)!=token:raise ValueError("Profile or native inventory changed during baseline")
        return rows,prepared,dict(proof,session_hit=True),path,token
    scores,recovery=read_baseline_scores(path)
    excluded_non4k=validate_published_inventory(db,scores,installed,profile,config)
    rows,ties=reconstruct(scores,installed)
    defaults=[r for r in rows if r["ssr_source"]=="xml_loader_default_zero"]
    default_counts={"total":len(defaults),"failed":sum(r["failed"] for r in defaults),
                    "invalid":sum(not r["valid"] for r in defaults),
                    "other_version":sum(r["calc_version"]!=527 for r in defaults),
                    "eligible":sum(r["calc_version"]==527 and r["valid"] and not r["failed"] for r in defaults),
                    "sample_score_keys":[r["score_key"] for r in defaults[:10]]}
    variants=selection_variants(rows)
    prepared=PreparedGain(rows,variants)
    saved=native_summary(path)["ratings"]
    if saved!=profile.get("ratings"):raise ValueError("Published saved rating differs from profile")
    if set(saved)!=set(SKILLS) or any(type(saved[k]) not in (int,float) or not math.isfinite(saved[k]) for k in SKILLS):
        raise ValueError("Missing saved rating axes")
    errors={k:prepared.before[k]-saved[k] for k in SKILLS}
    if any(abs(x)>BASELINE_TOLERANCE for x in errors.values()):
        raise ValueError("Native527 saved baseline mismatch (max abs %.8f); live PB evidence or profile migration required"%max(map(abs,errors.values())))
    if file_hash(path)!=sha or installed_token(root)!=token:raise ValueError("Profile or native inventory changed during baseline")
    proof={"saved":saved,"reconstructed":prepared.before,"errors":errors,
                          "max_abs_error":max(map(abs,errors.values())),"tolerance":BASELINE_TOLERANCE,
                          "scores":len(rows),"saved_scores":len(scores),"excluded_not_installed":len(scores)-len(rows),
                          "published_non4k_exclusions":excluded_non4k,"xml_default_ssrs":default_counts,
                          "pb_accuracy_field":"SSRNormPercent",
                          "selection_variants":len(variants),"equivalent_pb_ties":ties,
                          "profile_sha256":sha,"source":"saved_profile_unique_or_equivalent_pb",
                          "live_pb_identity_proven":False,"profile_recovery_warnings":recovery}
    if session_key is not None:_BASELINE_SESSION=(key,scores,rows,prepared,proof)
    return rows,prepared,dict(proof,session_hit=False),path,token

def equivalent_grid_group(root,members,results):
    """All installed variants must agree in serialized inputs and both grids.
    Exact MSD alone (or the same ChartKey) is not sufficient. Strictly check
    current source bytes for every member before admitting the group.
    """
    first=None;accepted={}
    for cid,item in members:
        v=results.get(cid)
        if not v or v.get("comparison")!="exact_cache_match":return None
        if not isinstance(v.get("rows_sha256"),str) or len(v["rows_sha256"])!=64 or not v.get("row_count"):
            return None
        sig=(v["rows_sha256"],v["row_count"],v.get("timing"),v.get("engine_sha256"),v.get("grid"),v.get("full_grid"))
        if sig[2]!=library.TIMING or not sig[3] or sig[4] is None or sig[5] is None:return None
        if first is not None and sig!=first:return None
        first=sig
        path=local_simfile(root,item[0])
        if not path or not library.valid_result(root,path,item,v,strict=True):return None
        accepted[cid]=(item,v)
    return accepted if len(accepted)>1 else None

def inventory_from_metadata(root,native,resolver,*,source_paths=None):
    # Same identity/collision rules as legacy.inventory; share its read snapshot.
    out={}
    for group in native.values():
        for row in group:
            ident=resolver.identity(row)
            if ident:
                cid,rel=ident
                item=(rel,row.get("msd"),row["key"],row.get("name"),row.get("description"))
                out[cid]=None if cid in out and out[cid]!=item else item
                if source_paths is not None:source_paths[cid]=resolver.source(row.get("path"))
    return {k:v for k,v in out.items() if v is not None}


def library_token(path):
    # Ignore SHM (readers may update it); include journal and WAL content tokens.
    paths=[path,Path(str(path)+"-wal"),Path(str(path)+"-journal")]
    return tuple(stat_token(p) if p.exists() else None for p in paths)


def read_grid_records(path,ns):
    with closing(library.open_db(path)) as conn:
        conn.execute("BEGIN")
        return library.load(conn,ns)


def verify_primary_records(path,ns,records,token):
    # Physical file tokens are a fast invalidation signal, not a verdict.
    # If SQLite checkpoints or creates/removes a WAL, compare the actual
    # checksum-verified record snapshot instead of ignoring all changes.
    now=library_token(path)
    if now!=token:
        for _ in range(3):
            current=read_grid_records(path,ns)
            if current!=records:
                raise ValueError("Native primary library records changed")
            after=library_token(path)
            if after==now:return after
            now=after
        raise ValueError("Native primary library snapshot did not stabilize")
    return now


def session_results(path,ns):
    """Reuse checksum-verified decoded records, never a stale source verdict."""
    global _GRID_SESSION
    before=library_token(path)
    key=(str(path),ns,before)
    cached=_GRID_SESSION
    hit=cached is not None and cached[0]==key
    with closing(library.open_db(path)) as conn:
        conn.execute("BEGIN")
        results=cached[1] if hit else library.load(conn,ns)
    try:after=verify_primary_records(path,ns,results,before)
    except (OSError,ValueError,sqlite3.Error):
        _GRID_SESSION=None
        raise
    _GRID_SESSION=((str(path),ns,after),results)
    return results,hit,after


def current_grids(dbpath,root,config,sha,*,native=None,session=False,scan_mode="incremental",snapshot=None,use_live_geometry=False,resolver_mode="legacy"):
    if scan_mode not in ("legacy","incremental"):raise ValueError("Invalid source scan mode")
    stages=Counter();stage=time.perf_counter()
    def finish(name):
        nonlocal stage
        now=time.perf_counter();stages[name]+=now-stage;stage=now
    if resolver_mode not in ("legacy","directory"):raise ValueError("Invalid path resolver mode")
    if resolver_mode=="directory":
        from .native_mina_directory_resolver import DirectoryResolver
        resolver=DirectoryResolver(root)
    else:resolver=LibraryResolver(root)
    source_paths={}
    rows=inventory_from_metadata(root,cache_metadata(root) if native is None else native,resolver,source_paths=source_paths)
    finish("inventory_path_resolution")
    ns=library.namespace(root,sha)
    path=library.db_path(dbpath,root,config)
    if not path.is_file():raise ValueError("Run experimental MinaCalc 527 Library Analysis first")
    if session:results,hit,dbtoken=session_results(path,ns)
    else:
        dbtoken=library_token(path);hit=False
        with closing(library.open_db(path)) as conn:results=library.load(conn,ns)
    finish("primary_records")
    primary=results
    recovered=overlay.load(dbpath,root,config,sha)
    results={**recovered,**primary} if recovered else primary
    finish("legacy_overlay")
    live=live_geometry.load(dbpath,root,config,sha) if use_live_geometry else {}
    live_state="disabled"
    if use_live_geometry:
        live_path,_=live_geometry.namespace(dbpath,root,config,sha)
        live_state="available" if live else "stale_or_empty" if live_path.exists() else "missing"
    if live:results={**results,**{cid:v for cid,v in live.items() if results.get(cid,{}).get("comparison")!="exact_cache_match"}}
    finish("live_overlay")
    groups=defaultdict(list);out={};equivalent={};diag=Counter()
    if session:diag["session_records_hit"]=int(hit)
    source_tokens={};scan=SourceScan(root,session)
    for cid,item in rows.items():groups[item[2]].append((cid,item))
    finish("group_inventory")
    for key,members in groups.items():
        check_start=time.perf_counter()
        if len(members)>1:
            admitted=equivalent_grid_group(root,members,results)
            stages["duplicate_checks"]+=time.perf_counter()-check_start
            if admitted:
                out.update(admitted);equivalent[key]=tuple(sorted(admitted))
                diag["equivalent_duplicate_groups"]+=1;diag["equivalent_duplicate_variants"]+=len(admitted)
            else:diag["blocked_duplicate_groups"]+=1;diag["blocked_duplicate_variants"]+=len(members)
            continue
        cid,item=members[0];v=results.get(cid)
        if not v or (v.get("comparison")!="exact_cache_match" and v.get("source_evidence")!=live_geometry.EVIDENCE):continue
        path=source_paths[cid]
        if path is None or v.get("inventory_identity")!=library.identity(item):continue
        stages["single_identity_checks"]+=time.perf_counter()-check_start
        if path not in source_tokens:
            source_start=time.perf_counter()
            try:
                if scan_mode=="incremental":source_tokens[path]=scan.token(path)
                else:
                    scan.checks+=1
                    source_tokens[path]=library.source_snapshot(root,path,strict=False)[0]
            except (OSError,ValueError,NotImplementedError):source_tokens[path]=None
            finally:stages["source_stat_digest"]+=time.perf_counter()-source_start
        if source_tokens[path] is not None and source_tokens[path]==v.get("stat_digest"):out[cid]=(item,v)
    finish("group_validation_total")
    primary_path=library.db_path(dbpath,root,config)
    dbtoken=verify_primary_records(primary_path,ns,primary,dbtoken)
    if resolver_mode=="directory":
        resolver.finish()
        diag.update(resolver_fast_paths=resolver.fast_paths,resolver_fallback_paths=resolver.fallback_paths,resolver_directories=len(resolver.directories))
    finish("primary_final_verification")
    if snapshot is not None:snapshot.update(path=primary_path,ns=ns,primary=primary,token=dbtoken,recovered=recovered,live=live,live_state=live_state,scan_detail=dict(stages))
    if scan_mode=="incremental":scan.finish()
    diag.update(source_stat_checks=scan.checks,source_digest_session_hits=scan.hits,resolver_checks=resolver.checks,resolver_hits=resolver.hits)
    diag["legacy_sm_admitted_variants"]=sum(v.get("source_evidence")==overlay.EVIDENCE for _,v in out.values())
    diag["live_geometry_admitted_variants"]=sum(v.get("source_evidence")==live_geometry.EVIDENCE for _,v in out.values())
    if not out:raise ValueError("No current unambiguous 527 grids with exact stored MSD match; run Library Analysis")
    return out,len(rows),equivalent,dict(diag)

@lru_cache(maxsize=256)
def interpolation_plan(rate):
    # Same Float32 operation order as native_mina_matrix.msd_interpolate.
    r=mul(f32(rate),10.);i=int(r)-7;prop=f32(r-int(r))
    if not 0<=i<len(GRID):raise ValueError("Outside MSD grid")
    return i,prop

def grid_at(v,rate,*,legacy=False):
    if not f32(.7)<=rate<=2:return None
    rows=v.get("reference_grid",v["grid"])
    if legacy:return msd_interpolate(rate,dict(zip(GRID,rows)))
    i,prop=interpolation_plan(rate)
    low=rows[i]
    if prop==0:return low
    high=rows[i+1]
    return {k:add(mul(prop,sub(high[k],low[k])),low[k]) for k in SKILLS}

def personal_rows(db,grids,scores,*,published=None):
    by_score={s["score_key"]:s for s in scores}
    out=[]
    if published is None:published=db.execute("SELECT p.payload,pc.chart_id FROM plays p JOIN play_charts pc ON p.score_key=pc.score_key")
    for raw,cid in published:
        p=json.loads(raw);s=by_score.get(p.get("score_key"));g=grids.get(cid)
        if (not g or not s or s.get("ssr_source")=="xml_loader_default_zero" or s["calc_version"]!=527 or not s["valid"] or not s["no_cc"] or s["failed"]
            or p.get("variant_key")!=g[1]["variant_key"] or p.get("library_id")!=cid):continue
        values=grid_at(g[1],s["rate"])
        if values is None:continue
        axes={k:values[k] for k in SKILLS[1:]}
        dominant=max(axes,key=axes.get) if max(axes.values())>0 else None
        out.append(dict(p,wife=s["goal"],ssr=s["values"]["Overall"],ssrs=s["values"],
                        msd=values["Overall"],msds=values,dominant=dominant))
    return out

_MODEL_SESSION=None
_LIBRARY_SESSION=None

def session_model(db,grids,scores,key):
    # Compare actual published inputs, not DB timestamps alone. Restrict
    # the fingerprint to linked charts that can contribute to the model.
    global _MODEL_SESSION
    published=tuple(db.execute("SELECT p.payload,pc.chart_id FROM plays p JOIN play_charts pc ON p.score_key=pc.score_key"))
    linked={cid for _,cid in published}
    relevant={cid:grids[cid] for cid in linked if cid in grids}
    inputs=(key,published,relevant,scores)
    cached=_MODEL_SESSION
    if cached is not None and cached[0]==inputs:return cached[1],True
    model=build_personal_model(personal_rows(db,relevant,scores,published=published))
    _MODEL_SESSION=(inputs,model)
    return model,False


def session_library_rows(db,key):
    global _LIBRARY_SESSION
    rows=tuple(db.execute("SELECT c.payload,c.source,c.search,(SELECT count(*) FROM play_charts p WHERE p.chart_id=c.chart_id) FROM library c ORDER BY c.chart_id"))
    inputs=(key,rows)
    cached=_LIBRARY_SESSION
    if cached is not None and cached[0]==inputs:return cached[1],True
    decoded=tuple((json.loads(raw),source,search,plays) for raw,source,search,plays in rows)
    _LIBRARY_SESSION=(inputs,decoded)
    return decoded,False


def project_many(service,root,item,v,requests,prepared):
    """Batch the same exact source variant, retaining individual SSR commands."""
    if not 1<=len(requests)<=3:raise ValueError("Invalid projection group")
    source=local_simfile(root,item[0])
    if source is None or not library.valid_result(root,source,item,v,strict=True):raise ValueError("Stale native library source")
    specs=[{"command":"ssr","rate":chart["analysis_rate"],"goals":[target]} for chart,target in requests]
    if v.get("source_evidence") in (overlay.EVIDENCE,live_geometry.EVIDENCE):
        commands,check=prepare_group(root,item,v,requests)
        responses=[]
        for part in chunks(commands):responses.extend(run_commands(service,part))
        check()
        result={"rows_sha256":v["rows_sha256"],"timing_dependencies_sha256":v["source_digest"],"results":responses}
    else:result=service.calculate_chart(root,item[0],v["variant_key"],specs,timing=library.TIMING)
    if (result["rows_sha256"]!=v["rows_sha256"] or result["timing_dependencies_sha256"]!=v["source_digest"]
        or not library.valid_result(root,source,item,v,strict=True)):
        raise ValueError("SSR geometry differs from the analyzed MSD source")
    if len(result["results"])!=len(requests):raise ValueError("Incomplete SSR projection batch")
    answers=[]
    for (chart,target),response in zip(requests,result["results"]):
        answer=response["rows"][0]
        projection=counterfactual([],prepared.variants[0],chart["chart_key"],chart["analysis_rate"],target,answer["values"],prepared=prepared)
        answers.append((projection,answer["effective_goal"]))
    return answers


def project(service,root,item,v,chart,target,prepared):
    return project_many(service,root,item,v,[(chart,target)],prepared)[0]


def shortlist_bucket(candidate):
    chart=candidate["chart"]
    return (chart.get("dominant") or "",round(chart["analysis_rate"]*100),
            math.floor(candidate["difficulty"]))


def trim_candidates(candidates,limit):
    candidates.sort(key=lambda x:x[0]["_rank"])
    del candidates[limit:]


def diversified_shortlist(top,buckets,budget):
    """Keep half the shortlist by original rank, then round-robin strata."""
    ordered=[];seen=set()
    def add(entry):
        c=entry[0]["chart"];key=(c["chart_id"],c["analysis_rate"])
        if key not in seen:seen.add(key);ordered.append(entry)
    for entry in top[:budget//2]:add(entry)
    queues=[iter(v) for _,v in sorted(buckets.items(),key=lambda kv:kv[1][0][0]["_rank"])]
    while queues and len(ordered)<4*budget:
        remaining=[]
        for q in queues:
            entry=next(q,None)
            if entry is not None:add(entry);remaining.append(q)
            if len(ordered)>=4*budget:break
        queues=remaining
    for entry in top:
        if len(ordered)>=4*budget:break
        add(entry)
    return ordered


def projection_groups(candidates,budget,*,per_key_limit=3):
    """Preselect with the original per-key limit, group exact chart variants."""
    per_key=Counter();groups={};count=0
    for entry in candidates[:4*budget]:
        candidate=entry[0];chart=candidate["chart"];key=chart["chart_key"]
        if per_key[key]>=per_key_limit:continue
        per_key[key]+=1;count+=1
        groups.setdefault(chart["chart_id"],[]).append(entry)
        if count>=budget:break
    return list(groups.values())


def impact_rank(candidate,before,axis):
    # Difficulty headroom is a shortlist heuristic, not a computed gain.
    axes=SKILLS[1:] if axis=="Overall" else (axis,)
    values=candidate["chart"]["msds"]
    headroom=sum(max(0.,values[k]-before[k]) for k in axes)
    return (-headroom,*candidate["_rank"])


def impact_v2_candidate(chart,a,model):
    """Accuracy from the dominant skill only, within the observed rate cell."""
    axis=a["pool"];dominant=chart.get("dominant")
    difficulty=recommendation_difficulty(chart,a)
    if difficulty is None or dominant not in SKILLS[1:]:return None
    pool=model["native"].get(dominant)
    if not pool:return None
    c=gain_candidate(chart,dict(a,pool=dominant),pool)
    if c is None:return None
    c.update(estimate_skill=dominant,estimate_difficulty=c["difficulty"],
             difficulty=difficulty,anchor=model["native"][axis]["anchor"])
    c["delta"]=None if c["anchor"] is None else difficulty-c["anchor"]
    return c


def impact_v3_candidate(chart,a,model):
    if a["pool"]!="Overall":raise ValueError("Experimental hybrid model supports Overall only")
    c=impact_v2_candidate(chart,a,model)
    if c is None:return None
    overall=gain_candidate(chart,a,model["native"]["Overall"])
    estimate=blend(overall["estimate"] if overall else None,c["estimate"])
    target=hybrid_target(estimate)
    if target is None:return None
    c.update(estimate=estimate,target_accuracy=target,estimate_model="hybrid_v3_experimental")
    rate=chart["analysis_rate"]
    c["_rank"]=(-c["difficulty"],-estimate["maps"],-target,abs(rate-1),chart["chart_id"],rate)
    return c


_PROJECTION_SESSION=None
def cached_counterfactual(prepared,chart,target,values,*,enabled=True):
    """Only reuse exact results for the same validated PreparedGain object.
    Source checks and engine response validation remain outside this cache.
    """
    global _PROJECTION_SESSION
    if not enabled:
        return counterfactual([],prepared.variants[0],chart["chart_key"],chart["analysis_rate"],target,values,prepared=prepared),False
    if _PROJECTION_SESSION is None or _PROJECTION_SESSION[0] is not prepared:
        _PROJECTION_SESSION=(prepared,OrderedDict())
    memo=_PROJECTION_SESSION[1]
    key=(chart["chart_key"],chart["analysis_rate"],target,tuple(values[k] for k in SKILLS))
    if key in memo:
        memo.move_to_end(key)
        return deepcopy(memo[key]),True
    value=counterfactual([],prepared.variants[0],chart["chart_key"],chart["analysis_rate"],target,values,prepared=prepared)
    memo[key]=deepcopy(value)
    if len(memo)>512:memo.popitem(last=False)
    return value,False

def recommend(dbpath,db,a,*,candidate_budget=SSR_GAIN_LIMIT,diverse=False,multichart=False,impact=False,impact_v2=False,impact_v3=False,scan_mode="incremental",audit_grids=False,use_live_geometry=False,projection_memo=True,legacy_interpolation=False,resolver_mode="legacy"):
    if type(candidate_budget) is not int or not SSR_GAIN_LIMIT<=candidate_budget<=192:raise ValueError("Invalid experimental candidate budget")
    if impact_v3 and (impact_v2 or a["pool"]!="Overall"):raise ValueError("Invalid experimental hybrid request")
    start=time.monotonic();axis=a["pool"];rates=list(range(a["min_rate"],a["max_rate"]+1,5))
    timings={};stage_start=start
    def mark(stage):
        nonlocal stage_start
        now=time.monotonic();timings[stage]=round(now-stage_start,6);stage_start=now
    result={"policy":POLICY,"items":[],"total":0,"limit":a["limit"],"offset":a["offset"],
        "anchor":None,"anchor_maps":0,"pool_maps":0,"reason":None,"as_of":None,"cap":SSR_GAIN_LIMIT,"capped":False,
        "requested_rates":rates,"available_rates":[],"gain_axis":axis,"gain_policy":POLICY,
        "gain_baseline":None,"gain_saved":None,"gain_budget":candidate_budget,"gain_evaluated":0,"gain_skipped":0,
        "gain_candidates":0,"gain_truncated":False,"gain_warning":"Saved-profile candidate; no live PB identity or live SSR parity claim.",
        "gain_engine":"native527","gain_diagnostics":{},"gain_shortlist_policy":"impact_v3_experimental" if impact_v3 else "impact_v2" if impact_v2 else "impact_v1" if impact else "diverse_v1" if diverse else "original_rank", "gain_projection_batches":0,"gain_multichart":multichart}
    try:
        with exclusive(update_lock(dbpath)):
            config,root,engine,sha=library.config_root(dbpath)
            mark("configuration_and_lock")
            token=installed_token(root);native=cache_metadata(root)
            if installed_token(root)!=token:raise ValueError("Native inventory changed during snapshot")
            mark("inventory_snapshot")
            scores,prepared,proof,path,token=prepare_baseline(db,root,config,native=native,inventory_token=token,session_key=(str(Path(dbpath).resolve()),sha))
            mark("baseline")
            result.update(gain_baseline=prepared.before[axis],gain_saved=proof["saved"][axis],gain_baseline_proof=proof)
            snapshot={}
            grids,inventory_count,equivalent,grid_diagnostics=current_grids(dbpath,root,config,sha,native=native,session=True,scan_mode=scan_mode,snapshot=snapshot,use_live_geometry=use_live_geometry,resolver_mode=resolver_mode)
            result["gain_scan_mode"]=scan_mode
            result["gain_geometry_policy"]="live_verified" if use_live_geometry else "exact"
            result["gain_geometry_state"]=snapshot["live_state"]
            result["gain_scan_detail_seconds"]=snapshot.get("scan_detail",{})
            result["gain_resolver_mode"]=resolver_mode
            result["gain_interpolation_mode"]="legacy" if legacy_interpolation else "planned"
            if audit_grids:
                # The A/B audit verifies every admitted record, not just the
                # displayed recommendations. Exclude this work from timing.
                audit_start=time.monotonic()
                result["gain_grid_fingerprint"]=digest(library.encode(sorted((cid,v) for cid,(_,v) in grids.items())))
                result["gain_grid_audit_seconds"]=time.monotonic()-audit_start
                stage_start+=result["gain_grid_audit_seconds"]
            mark("grid_scan")
            result.update(available_rates=rates,gain_grid_charts=len(grids),gain_inventory_charts=inventory_count,
                          gain_grid_diagnostics=grid_diagnostics,gain_unique_grid_keys=len({item[2] for item,v in grids.values()}))
            session_key=(str(Path(dbpath).resolve()),sha,proof["profile_sha256"])
            model,model_hit=session_model(db,grids,scores,session_key);pool=model["native"][axis]
            result["gain_model_session_hit"]=model_hit
            mark("personal_model")
            result.update(anchor=pool["anchor"],anchor_maps=pool["anchor_maps"],pool_maps=pool["maps"],as_of=model["as_of"])
            if not pool["maps"]:raise ValueError("No linked valid CalcVersion 527 historical samples with current exact source grids; analyze more charts")
            known={s["chart_key"] for s in scores};candidates=[];diagnostics=Counter();seen_equivalent=set();buckets=defaultdict(list)
            pb={(s["chart_key"],rate_key(s["rate"])):s["goal"] for s in scores if s["pb"]}
            library_rows,library_hit=session_library_rows(db,session_key)
            result["gain_library_session_hit"]=library_hit
            query_terms=a["query"].casefold().split()
            rate_specs=[(r/100,rate_key(r/100)) for r in rates]
            for chart,source,search,plays in library_rows:
                if time.monotonic()-start>BUDGET_SECONDS:result["gain_truncated"]=True;break
                g=grids.get(chart["chart_id"])
                if not g or g[0][0]!=source:continue
                linked=chart["chart_key"] in known
                if any(q not in search for q in query_terms) or a["played"]=="played" and not linked or a["played"]=="unplayed" and linked:continue
                # Identical geometry means identical candidate values for this
                # key/rate. Preserve the first matching display variant after filters.
                if chart["chart_key"] in equivalent:
                    if chart["chart_key"] in seen_equivalent:continue
                    seen_equivalent.add(chart["chart_key"])
                for rate,rkey in rate_specs:
                    values=grid_at(g[1],rate,legacy=legacy_interpolation)
                    dominant=max(SKILLS[1:],key=values.__getitem__)
                    if values[dominant]<=0:dominant=None
                    c=dict(chart,msd=values["Overall"],msds=values,dominant=dominant,analysis_rate=rate,
                        analysis=None,plays=plays,known_chart_key=linked,msd_engine="native527",msd_comparison=g[1]["comparison"],
                        msd_timing="stored_etterna_cache" if g[1].get("source_evidence")==live_geometry.EVIDENCE else library.TIMING,
                        ssr_geometry_timing=g[1]["timing"],msd_max_abs_error=g[1]["max_abs_error"],msd_source_evidence=g[1].get("source_evidence"))
                    candidate=impact_v3_candidate(c,a,model) if impact_v3 else impact_v2_candidate(c,a,model) if impact_v2 else gain_candidate(c,a,pool)
                    if not candidate:
                        if impact_v2 or impact_v3:diagnostics["no_supported_skill_estimate"]+=1
                        continue
                    if f32(candidate["target_accuracy"])<=pb.get((c["chart_key"],rkey),-math.inf):
                        diagnostics["not_pb_improvement"]+=1;continue
                    if impact or impact_v2 or impact_v3:candidate["_rank"]=impact_rank(candidate,prepared.before,axis)
                    result["gain_candidates"]+=1;candidates.append((candidate,g))
                    if diverse:
                        bucket=buckets[shortlist_bucket(candidate)];bucket.append((candidate,g))
                        if len(bucket)>8:trim_candidates(bucket,4)
                    if len(candidates)>=8*candidate_budget:
                        trim_candidates(candidates,4*candidate_budget)
            trim_candidates(candidates,4*candidate_budget)
            if diverse:
                for bucket in buckets.values():trim_candidates(bucket,4)
                candidates=diversified_shortlist(candidates,buckets,candidate_budget)
            selected=[]
            mark("shortlist")
            projection_seconds=0.;projection_calls=0
            projection_cache={};projection_detail=Counter()
            def timed(name,fn,*args,**kwargs):
                t=time.perf_counter()
                try:return fn(*args,**kwargs)
                finally:projection_detail[name]+=time.perf_counter()-t
            if candidates and time.monotonic()-start<BUDGET_SECONDS:
                with NativeMinaService(dbpath,config,engine=engine,timeout=12,evict=True) as service:
                    if multichart:
                        pending=[];checks=[];entries=[]
                        def flush():
                            nonlocal pending,checks,entries,projection_calls
                            if not pending:return
                            for check in checks:timed("source_pre_batch",check)
                            answers=[]
                            for part in timed("batch_serialization",lambda:list(chunks(pending))):
                                remaining=BUDGET_SECONDS-(time.monotonic()-start)
                                if remaining<=0:
                                    result["gain_truncated"]=True;return
                                service.timeout=min(12,remaining)
                                result["gain_projection_batches"]+=1
                                # EngineCache already validates exact command outputs. Keep
                                # counters separate from logical projections for benchmarks.
                                before=dict(service.backend.stats) if service.backend is not None else {}
                                answers.extend(timed("engine_cache_and_transport",run_commands,service,part))
                                if service.backend is not None:
                                    for k in ("hits","misses","processes","coalesced"):
                                        projection_cache[k]=projection_cache.get(k,0)+service.backend.stats[k]-before.get(k,0)
                                else:projection_cache["processes"]=projection_cache.get("processes",0)+1
                                projection_calls+=len(part)
                            for check in checks:timed("source_post_batch",check)
                            for (candidate,_),answer in zip(entries,answers):
                                chart=candidate["chart"];target=candidate["target_accuracy"]
                                answer=answer["rows"][0]
                                p,hit=timed("rating_counterfactual",cached_counterfactual,prepared,chart,target,answer["values"],enabled=projection_memo)
                                k="rating_hits" if hit else "rating_misses"
                                projection_cache[k]=projection_cache.get(k,0)+1
                                if p["status"]!="projected" or not p["selected"] or p["delta"][axis]<=0:
                                    diagnostics[p["status"] if p["status"]!="projected" else "not_selected_or_no_positive_gain"]+=1;continue
                                candidate.update(rating_gain=p["delta"][axis],rating_before=p["before"][axis],rating_after=p["after"][axis],
                                    potential=p["ssr"][axis],gain_axes=p["delta"],rating_before_axes=p["before"],rating_after_axes=p["after"],
                                    potential_ssrs=p["ssr"],effective_goal=answer["effective_goal"],previous_goal=p["previous_goal"])
                                candidate.pop("_rank",None);selected.append(candidate)
                            result["gain_evaluated"]+=len(entries)
                            pending=[];checks=[];entries=[]
                        projection_start=time.monotonic()
                        for group in projection_groups(candidates,candidate_budget,per_key_limit=1 if impact_v2 or impact_v3 else 3):
                            if time.monotonic()-start>=BUDGET_SECONDS:result["gain_truncated"]=True;break
                            if len(pending)+len(group)>8:
                                flush()
                                if pending:break
                            item,v=group[0][1]
                            try:
                                commands,check=timed("geometry_prepare",prepare_group,root,item,v,[(c["chart"],c["target_accuracy"]) for c,_ in group],session=True,metrics=projection_detail)
                            except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,NotImplementedError) as exc:
                                result["gain_skipped"]+=len(group);diagnostics[str(exc)[:160]]+=len(group);continue
                            if getattr(check,"geometry_session_hit",False):projection_cache["geometry_hits"]=projection_cache.get("geometry_hits",0)+1
                            else:projection_cache["geometry_misses"]=projection_cache.get("geometry_misses",0)+1
                            pending.extend(commands);checks.append(check);entries.extend(group)
                        if pending and time.monotonic()-start<BUDGET_SECONDS:flush()
                        projection_seconds=time.monotonic()-projection_start
                    else:
                        for group in projection_groups(candidates,candidate_budget,per_key_limit=1 if impact_v2 or impact_v3 else 3):
                            remaining=BUDGET_SECONDS-(time.monotonic()-start)
                            if remaining<=0:result["gain_truncated"]=True;break
                            item,v=group[0][1]
                            requests=[(c["chart"],c["target_accuracy"]) for c,_ in group]
                            service.timeout=min(12,remaining)
                            result["gain_evaluated"]+=len(group)
                            projection_start=time.monotonic()
                            try:
                                try:
                                    result["gain_projection_batches"]+=1
                                    answers=project_many(service,root,item,v,requests,prepared)
                                except ValueError as exc:
                                    # A large source can exceed the multi-command byte bound.
                                    # Preserve the single-command behavior in that case only.
                                    if len(group)==1 or "batch exceeds byte budget" not in str(exc):raise
                                    answers=[]
                                    for chart,target in requests:
                                        remaining=BUDGET_SECONDS-(time.monotonic()-start)
                                        if remaining<=0:raise ValueError("Projection budget exhausted")
                                        service.timeout=min(12,remaining)
                                        result["gain_projection_batches"]+=1
                                        answers.append(project(service,root,item,v,chart,target,prepared))
                                for (candidate,_),(p,effective) in zip(group,answers):
                                    if p["status"]!="projected" or not p["selected"] or p["delta"][axis]<=0:
                                        diagnostics[p["status"] if p["status"]!="projected" else "not_selected_or_no_positive_gain"]+=1;continue
                                    candidate.update(rating_gain=p["delta"][axis],rating_before=p["before"][axis],rating_after=p["after"][axis],
                                        potential=p["ssr"][axis],gain_axes=p["delta"],rating_before_axes=p["before"],rating_after_axes=p["after"],
                                        potential_ssrs=p["ssr"],effective_goal=effective,previous_goal=p["previous_goal"])
                                    candidate.pop("_rank",None);selected.append(candidate)
                            except (OSError,ValueError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:
                                result["gain_skipped"]+=len(group);diagnostics[str(exc)[:160]]+=len(group)
                                if "engine" in str(exc).lower() or "cache" in str(exc).lower():raise
                            finally:
                                projection_seconds+=time.monotonic()-projection_start;projection_calls+=len(group)
            mark("projection_batch")
            result["gain_projection_cache"]=projection_cache
            result["gain_projection_detail_seconds"]={k:round(v,6) for k,v in projection_detail.items()}
            result["gain_projection_calls"]=projection_calls
            result["gain_projection_seconds"]=round(projection_seconds,6)
            verify_primary_records(snapshot["path"],snapshot["ns"],snapshot["primary"],snapshot["token"])
            # The small overlay is always verified logically, even on a cold
            # request following admission. A changed/deleted record fails.
            if overlay.load(dbpath,root,config,sha)!=snapshot["recovered"]:
                raise ValueError("Native legacy overlay records changed")
            if use_live_geometry and live_geometry.load(dbpath,root,config,sha)!=snapshot["live"]:
                raise ValueError("Native live geometry overlay records changed")
            if file_hash(path)!=proof["profile_sha256"] or installed_token(root)!=token:
                raise ValueError("Profile or native inventory changed during projection")
            # Strictly revalidate the returned source candidates after the batch.
            # Equivalent variants can also feed the historical model, so
            # recheck every admitted duplicate member, not only returned maps.
            final_ids={candidate["chart"]["chart_id"] for candidate in selected}
            final_ids.update(cid for members in equivalent.values() for cid in members)
            for cid in final_ids:
                item,v=grids[cid];source=local_simfile(root,item[0])
                if source is None or not library.valid_result(root,source,item,v,strict=True):
                    raise ValueError("Returned gain source or equivalent variant changed during projection")
            selected.sort(key=lambda x:(-x["rating_gain"],-x["estimate"]["maps"],x["chart"]["chart_id"],x["chart"]["analysis_rate"]))
            unique=[];seen=set()
            for item in selected:
                key=item["chart"]["chart_key"]
                if key not in seen:seen.add(key);unique.append(item)
            result["gain_truncated"]|=result["gain_evaluated"]<result["gain_candidates"]
            result.update(total=len(unique),items=unique[a["offset"]:a["offset"]+a["limit"]],
                capped=result["gain_truncated"],gain_diagnostics=dict(diagnostics))
            if not unique:result["reason"]="No positive native527 gain in the supported shortlist; analyze more charts or change filters."
            mark("final_validation_and_ordering")
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError,sqlite3.Error) as exc:
        result.update(items=[],total=0,reason=str(exc),gain_blocked=True)
    result["gain_elapsed_seconds"]=time.monotonic()-start-result.get("gain_grid_audit_seconds",0.)
    result["gain_stage_seconds"]=timings
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True);p.add_argument("--output",type=Path,required=True)
    p.add_argument("--min-rate",type=int,default=95);p.add_argument("--max-rate",type=int,default=105)
    p.add_argument("--skill",choices=SKILLS,default="Overall")
    p.add_argument("--baseline-only",action="store_true")
    p.add_argument("--candidate-budget",type=int,default=SSR_GAIN_LIMIT)
    p.add_argument("--diverse-shortlist",action="store_true")
    p.add_argument("--multichart",action="store_true")
    p.add_argument("--impact-shortlist",action="store_true")
    p.add_argument("--impact-v2",action="store_true")
    p.add_argument("--impact-v3",action="store_true")
    p.add_argument("--scan-mode",choices=("legacy","incremental"),default="incremental")
    p.add_argument("--live-geometry",action="store_true",help="Include separately admitted live-verified geometry")
    a=p.parse_args();report={"kind":"native527_desktop_gain_audit","production_rating_changed":False}
    from tracker.desktop_charts import recommend_options
    try:
        with readonly(a.db,check=True) as db:
            db.execute("BEGIN")
            if a.baseline_only:
                with exclusive(update_lock(a.db)):
                    c,root,engine,sha=library.config_root(a.db)
                    _,_,proof,_,_=prepare_baseline(db,root,c)
                    report.update(passed=True,baseline=proof,engine_sha256=sha)
            else:
                result=recommend(a.db,db,recommend_options({"tab":"ssr_gain","mode":"native","pool":a.skill,
                    "min_rate":a.min_rate,"max_rate":a.max_rate,"limit":24}),candidate_budget=a.candidate_budget,diverse=a.diverse_shortlist,multichart=a.multichart,impact=a.impact_shortlist,impact_v2=a.impact_v2,impact_v3=a.impact_v3,scan_mode=a.scan_mode,use_live_geometry=a.live_geometry)
                report.update(passed=not result.get("gain_blocked",False) and bool(result["items"]),result=result)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError,sqlite3.Error) as exc:
        report.update(passed=False,reason=str(exc))
    write_new(a.output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in report.items() if k!="result"},indent=2))
    if "result" in report:print("Recommendations:",report["result"]["total"],"Reason:",report["result"]["reason"])
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
