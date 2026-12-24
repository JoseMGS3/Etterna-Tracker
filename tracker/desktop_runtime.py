"""Local desktop settings and independent incremental update coordinator.

No shell commands from the webview. Updates invoke the existing validated CLI
with explicit local paths, never download references, and publish the desktop
read model only after successful scoring. Separate read and update processes.
"""
import argparse
from contextlib import contextmanager, ExitStack
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid

from .bundled_runtime import bundle_root,fixed_settings,node_binary,reference_manifest

REPO=Path(__file__).resolve().parents[1]

def experimental_enabled():
    """The public runtime remains closed even if an inherited env var is set."""
    return not bundle_root() and os.environ.get("ETTERNA_TRACKER_EXPERIMENTAL")=="1"

PATH_FIELDS=("root","profile","index","state","engine","upstream","manifest","reform_catalog","verified_references","theory","seed_report")
BOOL_FIELDS=("auto_update","update_on_startup","thumbnails","backgrounds","minimize_to_tray","verified_practice","fast_metadata","mina527_cache")
DEFAULTS={"auto_update":True,"update_on_startup":True,"thumbnails":True,"backgrounds":True,
          "minimize_to_tray":False,"verified_practice":False,"fast_metadata":True,"cache_mib":250,
          "workers":2,"cpu_limit":0,"process_priority":"below_normal","source_dirs":[],"reform_sha256":"",
          "mina_engine":"legacy","mina527_cache":True,"mina527_sha256":""}

def now():return datetime.now(timezone.utc).isoformat()
def config_path(db):return Path(db).parent/"desktop-settings.json"
def status_path(db):return Path(db).parent/"desktop-update.json"
def read_json(path,default=None):
    try:return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:return default

def atomic_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        try:json.dump(value,f,ensure_ascii=True,allow_nan=False,indent=2);f.flush();os.fsync(f.fileno())
        except BaseException:
            f.close();tmp.unlink(missing_ok=True);raise
    try:
        for i in range(6):
            try:os.replace(tmp,path);break
            except PermissionError:
                if i==5:raise
                time.sleep(.05)
    finally:tmp.unlink(missing_ok=True)

@contextmanager
def exclusive(path):
    """OS-held lock, released even on crash; never remove the lock inode."""
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("a+b") as f:
        if f.tell()==0:f.write(b"\0");f.flush()
        f.seek(0)
        if os.name=="nt":
            import msvcrt
            try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:raise RuntimeError("Another Tracker operation is running")
            try:yield
            finally:f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
        else:
            import fcntl
            try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except OSError:raise RuntimeError("Another Tracker operation is running")
            try:yield
            finally:fcntl.flock(f,fcntl.LOCK_UN)

def update_lock(db):return Path(db).parent/"desktop-update.lock"
def is_busy(db):
    try:
        with exclusive(update_lock(db)):return False
    except RuntimeError:return True

def published(db):
    from .desktop_api import readonly
    try:
        with readonly(db,check=True) as conn:
            row=conn.execute("SELECT value FROM meta WHERE key='profile'").fetchone()
            if row:
                p=json.loads(row[0])
                return {k:p.get(k) for k in ("name","profile_sha256","published_at","native_root","native_profile","plays")}
    except (OSError,ValueError,sqlite3.Error):pass
    return None

from .desktop_setup import roots as detect_roots, profiles, discover, prepare_storage

def baseline(report):
    if not report:return {}
    dep=report.get("incremental",{}).get("dependencies",{})
    reform=report.get("reform_audit") or {}
    registry=report.get("mania_hub_audit") or {}
    return {"reform_required":report.get("reform_audit") is not None,
            "registry_required":report.get("mania_hub_audit") is not None,
            "reform_sha256":reform.get("source_catalog_sha256"),
            "manifest_sha256":dep.get("manifest"),"theoretical":dep.get("theoretical"),
            "engine_sha256":dep.get("engine"),
            "references":{str(x["beatmap_id"]):x["reference_sha256"] for x in registry.get("reference_catalog",[])
                          if x.get("reference_sha256") and x.get("beatmap_id") is not None},
            "verified_practice":any(x.get("registration")=="public_pack_candidate" for x in registry.get("reference_catalog",[]))}

def find_exact(paths,sha):
    from .incremental_store import file_hash
    if not sha:return ""
    for p in paths:
        try:
            if p.is_file() and file_hash(p)==sha:return str(p.resolve())
        except (OSError,ValueError):pass
    return ""

def bootstrap(db,seed,report_path=None):
    """Migrate a known development publication once, never overwrite preferences."""
    db=Path(db);path=config_path(db)
    if path.is_file():return read_json(path)
    from .dan import default_dan_engine
    c=dict(DEFAULTS,**{k:"" for k in PATH_FIELDS})
    c.update(root=seed.get("root",""),profile=seed.get("profile",""),
             index=seed.get("index") or str(db.parent/"inventory.db"),
             state=seed.get("state") or str(db.parent/"state.db"),
             engine=str(default_dan_engine()),upstream=str(REPO/"reference-mania-hub"))
    b={}
    pub=published(db)
    if report_path and Path(report_path).is_file():
        from .desktop_api import load
        report=load(report_path)
        if pub and report.get("incremental",{}).get("profile_sha256")!=pub.get("profile_sha256"):
            report_path=None
    if report_path and Path(report_path).is_file():
        b=baseline(report)
        c["seed_report"]=str(Path(report_path).resolve())
        c["last_report"]=str(Path(report_path).resolve())
        if b.get("reform_sha256"):c["reform_sha256"]=b["reform_sha256"]
        if b.get("theoretical"):c["theory"]=b["theoretical"][0]
        c["verified_practice"]=b.get("verified_practice",False)
        # Search only the known validation and repository reference folders.
        folders=[Path(c["index"]).parent,Path(c["index"]).parent.parent,
                 REPO]
        candidates=[]
        for d in folders:
            if d.is_dir():
                candidates.extend(d.glob("*.zip"));candidates.extend(d.glob("*manifest*.json"))
                candidates.extend(d.glob("external-osu-sources*.json"))
        c["manifest"]=find_exact(candidates,b.get("manifest_sha256"))
        c["reform_catalog"]=find_exact(candidates,b.get("reform_sha256"))
        for d in folders:
            for candidate in [d,*([x for x in d.iterdir() if x.is_dir()] if d.is_dir() else [])]:
                if (candidate/"reference-manifest.json").is_file() and b.get("references") and all(
                    (candidate/(i+".osu")).is_file() for i in b["references"]):
                    c["verified_references"]=str(candidate.resolve());break
            if c["verified_references"]:break
    if pub and not b:b={"needs_seed":True}
    c["baseline"]=b;c["schema"]=1
    if not c["root"]:
        roots=detect_roots();c["root"]=roots[0] if len(roots)==1 else ""
    if not c["profile"]:
        ps=profiles(c["root"]);c["profile"]=ps[0] if len(ps)==1 else ""
    c=fixed_settings(c,db)
    atomic_json(path,c)
    return c

def settings(db):
    c=read_json(config_path(db))
    if not isinstance(c,dict) or c.get("schema")!=1:raise ValueError("Desktop settings not initialized")
    return fixed_settings(dict(DEFAULTS,**c) if experimental_enabled() else {**DEFAULTS, **c, "mina_engine":"legacy"},db)

def normalize_changes(old,args):
    if not isinstance(args,dict):raise ValueError("Settings must be an object")
    c=dict(old)
    for k,v in args.items():
        if k in PATH_FIELDS:
            if not isinstance(v,str) or len(v)>4096 or "\0" in v:raise ValueError("Invalid path: "+k)
            if v.strip() and not Path(v.strip()).expanduser().is_absolute():raise ValueError("Use an absolute path: "+k)
            c[k]=str(Path(v.strip()).expanduser().resolve()) if v.strip() else ""
        elif k in BOOL_FIELDS:
            if type(v) is not bool:raise ValueError("Invalid toggle: "+k)
            c[k]=v
        elif k=="cache_mib":
            if type(v) is not int or not 50<=v<=2048:raise ValueError("Cache limit must be 50–2048 MiB")
            c[k]=v
        elif k=="workers":
            if type(v) is not int or not 1<=v<=4:raise ValueError("Workers must be 1–4")
            c[k]=v
        elif k in ("cpu_limit","process_priority"):
            from .desktop_resources import validate
            validate(v if k=="cpu_limit" else c.get("cpu_limit",0),v if k=="process_priority" else c.get("process_priority","below_normal"))
            c[k]=v
        elif k=="source_dirs":
            if not isinstance(v,list) or len(v)>32 or any(not isinstance(p,str) or len(p)>4096 or not Path(p).is_absolute() for p in v):raise ValueError("Invalid extra source directories")
            c[k]=[str(Path(p).resolve()) for p in v]
        elif k=="mina_engine":
            if v not in ("legacy","native527"):raise ValueError("Invalid experimental MinaCalc selection")
            c[k]=v
        elif k=="mina527_sha256":
            if not isinstance(v,str) or (v and re.fullmatch("[0-9a-fA-F]{64}",v) is None):raise ValueError("Invalid MinaCalc 527 SHA256")
            c[k]=v.lower()
        elif k=="reform_sha256":
            if not isinstance(v,str) or (v and re.fullmatch("[0-9a-fA-F]{64}",v) is None):raise ValueError("Invalid trusted SHA256")
            c[k]=v.lower()
        else:raise ValueError("Unknown settings field: "+k)
    if c.get("mina_engine")=="native527" and not c.get("mina527_sha256"):
        raise ValueError("Pin the native executable SHA-256 before selecting MinaCalc 527")
    return c

def blockers(c,db,*,strict=False):
    problems=[];b=c.get("baseline") or {}
    if b.get("needs_seed"):problems.append("Select the Phase 5 report matching the existing desktop publication before updating")
    def exists(k,directory=False):
        p=Path(c[k]) if c.get(k) else None
        if p is None or not (p.is_dir() if directory else p.is_file()):
            problems.append("Missing "+k.replace("_"," "));return None
        return p.resolve()
    root=exists("root",True);profile=exists("profile");engine=exists("engine");upstream=exists("upstream",True)
    if root and not (root/"Cache/cache.db").is_file():problems.append("Native Cache/cache.db missing")
    if root and not (root/"Songs").is_dir():problems.append("Songs directory missing")
    if root and profile and not profile.is_relative_to((root/"Save/LocalProfiles").resolve()):
        problems.append("Select a profile inside this Etterna installation")
    if profile and profile.name not in ("Etterna.xml","Etterna.xml.gz"):problems.append("Select Etterna.xml or Etterna.xml.gz")
    if bundle_root():
        try:
            node_binary()
            if upstream and strict:reference_manifest(upstream)
        except (OSError,ValueError,TypeError,KeyError) as exc:problems.append("Bundled runtime invalid: "+str(exc))
    else:
        if not shutil.which("node"):problems.append("Node not available")
        if not shutil.which("git"):problems.append("Git not available for pinned upstream validation")
    for k in ("index","state"):
        if not c.get(k):problems.append("Missing "+k+" path")
    if c.get("index") and c.get("state"):
        outputs=[Path(c[k]).resolve() for k in ("index","state")]+[Path(db).resolve()]
        if len(set(outputs))!=3:problems.append("Inventory, state and desktop DB must be separate")
        if any(p.is_relative_to(q) for p in outputs for q in (root,upstream) if q):problems.append("Tracker databases must be outside protected installations")
    reform=exists("reform_catalog") if b.get("reform_required") or c.get("reform_catalog") else None
    if (reform or b.get("reform_required")) and not re.fullmatch("[0-9a-f]{64}",c.get("reform_sha256","")):problems.append("Trusted Reform catalog SHA256 required")
    refs=exists("verified_references",True) if b.get("registry_required") or c.get("verified_references") else None
    manifest=exists("manifest") if b.get("manifest_sha256") or c.get("manifest") else None
    theory=exists("theory") if b.get("theoretical") or c.get("theory") else None
    if b.get("verified_practice") and not c.get("verified_practice"):problems.append("Preserve the previously evaluated public practice references")
    for p in c.get("source_dirs",[]):
        if not Path(p).is_dir():problems.append("Missing extra source directory: "+p)
    if strict:
        from .incremental_store import file_hash
        def check(p,sha,label):
            if p and sha:
                try:
                    if file_hash(p)!=sha:problems.append(label+" differs from validated publication")
                except (OSError,ValueError) as e:problems.append(label+": "+str(e))
        check(engine,b.get("engine_sha256"),"Dan engine")
        check(manifest,b.get("manifest_sha256"),"Source manifest")
        check(reform,c.get("reform_sha256"),"Reform catalog")
        if b.get("reform_sha256") and c.get("reform_sha256")!=b["reform_sha256"]:problems.append("Reform catalog differs from validated publication")
        if theory and b.get("theoretical"):
            check(theory,b["theoretical"][1],"Theoretical engine")
            check(theory.with_suffix(theory.suffix+".json"),b["theoretical"][2],"Theoretical engine manifest")
        if refs:
            for ident,sha in b.get("references",{}).items():
                check(refs/(ident+".osu"),sha,"Registry reference "+ident)
    return problems

def profile_token(c):
    try:
        p=Path(c["profile"]);s=p.stat()
        return (str(p.resolve()),s.st_size,s.st_mtime_ns,s.st_ctime_ns)
    except (OSError,ValueError,KeyError):return None

def needs_update(c,db):
    from .incremental_store import file_hash
    pub=published(db)
    if not pub:return True
    if pub.get("native_profile") and Path(pub["native_profile"]).resolve()!=Path(c["profile"]).resolve():return True
    if pub.get("native_root") and Path(pub["native_root"]).resolve()!=Path(c["root"]).resolve():return True
    return file_hash(Path(c["profile"]))!=pub.get("profile_sha256")

def command_for(c,output,profile_snapshot=None,*,full=False):
    cmd=[sys.executable,"-B","-u","-m","tracker.incremental"]
    for k in ("root","profile","index","state","engine","upstream"):cmd.extend(["--"+k,c[k]])
    cmd.extend(["--output",str(output),"--workers",str(c["workers"]),"--discovery","pack","--reuse-groups","--reuse-scores","--reuse-diagnostics"])
    cmd.extend(["--index-workers",str(min(2,c["workers"]))])
    if bundle_root():cmd.extend(["--node",node_binary()])
    if profile_snapshot is not None:cmd.extend(["--profile-snapshot",str(profile_snapshot)])
    if c["fast_metadata"]:cmd.append("--fast-metadata")
    if experimental_enabled() and not full:cmd.append("--reuse-deferred")
    for k in ("manifest","reform_catalog","reform_sha256","verified_references"):
        if c.get(k) and (k!="reform_sha256" or c.get("reform_catalog")):cmd.extend(["--"+k.replace("_","-"),c[k]])
    if c["verified_practice"]:cmd.append("--verified-practice")
    for p in c["source_dirs"]:cmd.extend(["--source-dir",p])
    return cmd

def hidden_flags():return {"creationflags":0x08000000} if os.name=="nt" else {}

PROFILE_RETRY_EXIT=75
# Only recognize publication/input conflicts from the validated pipeline.
# Other errors (including invalid dependencies) require explicit recovery.
PROFILE_CONFLICTS=(
    "Profile publication changed during preparation",
    "Profile publication changed before desktop commit",
    "Profile changed since publication; update phase 5 first",
    "Profile/report score identities differ",
    "profile or execution dependencies changed during run",
    "profile or execution dependencies changed before publication",
    "profile or dependencies changed during credential evaluation",
)

def profile_conflict(error,profile,initial_sha):
    if not initial_sha or not any(message in str(error) for message in PROFILE_CONFLICTS):
        return False
    from .incremental_store import file_hash
    try:return file_hash(Path(profile))!=initial_sha
    except OSError:return True

def perform(db,trigger,*,resource_control=False,full=False,no_unchanged=False):
    db=Path(db)
    with exclusive(update_lock(db)):
        c=settings(db)
        status={"state":"running","stage":"Checking configuration","trigger":trigger,"started":now(),"done":None,"total":None}
        def emit(**kw):
            status.update(kw);atomic_json(status_path(db),status)
        emit()
        locks=ExitStack();initial_sha=None;capturing=False;started=time.perf_counter();resources=None
        from .desktop_snapshot import capture,SnapshotChanged
        try:
            problems=blockers(c,db,strict=True)
            if problems:raise ValueError("; ".join(problems))
            if resource_control:
                from .desktop_resources import UpdateResources
                resources=UpdateResources(c["cpu_limit"],c["process_priority"])
                locks.callback(resources.close)
            for k in ("index","state"):Path(c[k]).parent.mkdir(parents=True,exist_ok=True)
            # Shared cache paths can be configured by different app instances.
            # Acquire both database-specific update locks before invoking 5J.
            for lock in sorted({str(Path(c[k]).resolve())+".desktop.lock" for k in ("index","state")}):
                try:locks.enter_context(exclusive(lock))
                except BaseException:locks.close();raise
            if not db.exists() or any(not Path(c[k]).is_file() for k in ("index","state")):
                emit(stage="Preparing local databases")
                prepare_storage(c,db)
            reports=db.parent/"updates";reports.mkdir(parents=True,exist_ok=True)
            ident=datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:8]
            output=reports/(ident+".json");log=reports/(ident+".log")
            env=dict(os.environ,PYTHONIOENCODING="utf-8")
            env.pop("MANIAHUB_THEORETICAL_RATE_ENGINE",None)
            if c.get("theory"):env["MANIAHUB_THEORETICAL_RATE_ENGINE"]=c["theory"]
            from .incremental_store import file_hash
            # One private snapshot per update; held until desktop commit.
            snapshot_dir=Path(locks.enter_context(tempfile.TemporaryDirectory(prefix="profile-snapshot-",dir=reports,ignore_cleanup_errors=True)))
            snapshot=snapshot_dir/Path(c["profile"]).name
            emit(stage="Capturing profile snapshot",log=str(log))
            capturing=True;t0=time.perf_counter()
            initial_sha,source_token=capture(c["profile"],snapshot)
            capturing=False;snapshot_seconds=round(time.perf_counter()-t0,3)
            emit(stage="Checking unchanged inputs",snapshot_sha256=initial_sha,snapshot_token=source_token,snapshot_seconds=snapshot_seconds)
            proof_start=time.perf_counter()
            before_inputs=None;quick_reason="disabled";scope_diagnostic=None
            from . import desktop_unchanged as quick
            if experimental_enabled() and quick.supported(c):
                try:
                    before_inputs=quick.input_fingerprint(c,initial_sha)
                    seal=read_json(quick.seal_path(db))
                    pub=published(db)
                    if not (full or no_unchanged) and quick.eligible_seal(seal,before_inputs,pub,c,db):
                        # Check the live profile again after all source/output proofs.
                        if file_hash(Path(c["profile"]))!=initial_sha:raise ValueError("Profile changed during unchanged check")
                        considered=seal["considered"]
                        timings={"snapshot_seconds":snapshot_seconds,
                            "unchanged_proof_seconds":round(time.perf_counter()-proof_start,3),
                            "total_seconds":round(time.perf_counter()-started,3),
                            "scores_reused":considered,"scores_to_evaluate":0,
                            "backend_seconds":0,"desktop_seconds":0}
                        if resources is not None:timings.update(resources.metrics())
                        emit(state="success",stage="Unchanged inputs verified",finished=now(),
                             fast_path="unchanged_inputs",delta={"added":0,"removed":0,"changed":0,"unchanged":considered},
                             plays=pub["plays"],publication=initial_sha,warning=None,timings=timings)
                        return 0
                    quick_reason="forced" if full or no_unchanged else "no_matching_seal"
                except quick.ScopeUnavailable as exc:
                    before_inputs=None;quick_reason="unsupported_native_scope";scope_diagnostic=exc.audit
                except (OSError,ValueError,TypeError,KeyError,RuntimeError,subprocess.SubprocessError,sqlite3.Error):
                    before_inputs=None;quick_reason="proof_unavailable"
            if experimental_enabled():
                # Failed/interrupted full updates cannot leave an old seal active.
                quick.seal_path(db).unlink(missing_ok=True)
            proof_seconds=round(time.perf_counter()-proof_start,3)
            emit(stage="Importing and validating scores",fast_path="full",quick_reason=quick_reason,
                 unchanged_scope=scope_diagnostic)
            tail=[];backend_start=time.perf_counter()
            with log.open("w",encoding="utf-8") as stream:
                with subprocess.Popen(command_for(c,output,snapshot,full=full),cwd=REPO,env=env,stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace",**hidden_flags()) as process:
                    for line in process.stdout:
                        stream.write(line);stream.flush();tail.append(line.strip());tail=tail[-8:]
                        m=re.search(r"Profile: (\d+)/(\d+) scores",line)
                        if m:emit(stage="Processing scores",done=int(m[1]),total=int(m[2]))
                        elif line.startswith("Stage: "):emit(stage=line.strip()[7:],done=None,total=None)
                        elif line.startswith("Variants:"):emit(stage="Auditing course references",done=None,total=None)
                    if process.wait()!=0:raise RuntimeError("Incremental update failed: "+" ".join(tail)[-2000:])
            backend_seconds=round(time.perf_counter()-backend_start,3)
            from .desktop_api import load,prepare
            load_start=time.perf_counter()
            report=load(output);b=c.get("baseline") or {}
            if report.get("incremental",{}).get("profile_sha256")!=initial_sha:raise ValueError("Backend report does not match captured profile")
            if b.get("reform_required") and report.get("reform_audit") is None:raise ValueError("Required Reform audit absent")
            if b.get("registry_required"):
                audit=report.get("mania_hub_audit") or {}
                actual={str(r["beatmap_id"]):r.get("reference_sha256") for r in audit.get("reference_catalog",[])}
                if not audit or any(actual.get(k)!=v for k,v in b.get("references",{}).items()):raise ValueError("Required registry reference coverage differs")
            report_load_seconds=round(time.perf_counter()-load_start,3)
            emit(stage="Preparing and publishing desktop data",done=None,total=None)
            result=prepare(Path(c["root"]),Path(c["profile"]),Path(c["index"]),output,db,profile_snapshot=snapshot)
            c["last_report"]=str(output)
            # Preserve baseline requirements; add newly configured audits on
            # first successful publication, rather than silently dropping them.
            fresh=baseline(report)
            for k in ("reform_required","registry_required","verified_practice"):
                fresh[k]=bool(b.get(k) or fresh.get(k))
            c["baseline"]=fresh
            warning=None
            try:atomic_json(config_path(db),c)
            except OSError as e:warning="Desktop data published, but settings metadata could not be saved: "+str(e)
            perf=report.get("performance",{})
            timings={k:perf[k] for k in ("dependency_seconds","external_sources_seconds","reuse_lookup_seconds","checkpoint_validation_seconds","final_validation_seconds","credential_source_seconds","credential_source_reuses","credential_positive_hits","credential_positive_writes","elapsed_seconds_before_write","import_seconds","signature_seconds","pilot_seconds","aggregation_seconds","credential_seconds","reform_seconds","registry_seconds","reform_no_match_hits","registry_no_match_hits","scores_reused","groups_total","groups_reused","groups_reused_individually","groups_dirty","scores_to_evaluate","replay_batches","individual_keys_computed","groups_promoted","deferred_groups_reused","deferred_scores_reused","deferred_groups_written") if k in perf}
            timings.update(result.get("timings",{}))
            if before_inputs is not None and not warning:
                from .incremental_fast import discovery_complete
                seal_start=time.perf_counter()
                try:
                    after_inputs=quick.input_fingerprint(c,initial_sha)
                    if before_inputs!=after_inputs:
                        timings["unchanged_seal_reason"]="inputs_changed"
                    elif not discovery_complete(report):
                        timings["unchanged_seal_reason"]="incomplete_discovery"
                    else:
                        seal=quick.create_seal(db,c,after_inputs,published(db),len(report["scores"]),
                                               deferred_expiry=perf.get("deferred_expiry"))
                        if seal is not None:
                            atomic_json(quick.seal_path(db),seal)
                            timings["unchanged_seal_written"]=True
                        else:timings["unchanged_seal_reason"]="unsupported_native_scope"
                except quick.ScopeUnavailable as exc:
                    timings["unchanged_seal_reason"]="unsupported_native_scope"
                    emit(unchanged_scope=exc.audit)
                except (OSError,ValueError,KeyError,TypeError,RuntimeError,subprocess.SubprocessError,sqlite3.Error):
                    timings["unchanged_seal_reason"]="proof_unavailable"
                timings["unchanged_seal_seconds"]=round(time.perf_counter()-seal_start,3)
            timings["unchanged_proof_seconds"]=proof_seconds
            if resources is not None:
                timings.update(resources.metrics())
                if resources.warning:warning="; ".join(x for x in (warning,resources.warning) if x)
            timings.update(backend_seconds=backend_seconds,report_load_seconds=report_load_seconds)
            shadow=None
            timings.update(snapshot_seconds=snapshot_seconds,desktop_seconds=result["seconds"],total_seconds=round(time.perf_counter()-started,3))
            emit(state="success",rating_shadow=shadow,stage="Updated",finished=now(),delta=report.get("incremental",{}).get("delta"),plays=result["plays"],publication=result["profile_sha256"],warning=warning,timings=timings)
        except Exception as e:
            # Retry an unstable capture, not an unrelated scoring/dependency error.
            if isinstance(e,SnapshotChanged) or (capturing and (isinstance(e,OSError) or str(e)=="file changed while hashing")):
                emit(state="pending",stage="Profile changed; waiting to retry",reason=str(e)[:4000],done=None,total=None,finished=now())
                return PROFILE_RETRY_EXIT
            emit(state="error",stage="Update failed; previous desktop publication retained",error=str(e)[:4000],finished=now())
            return 1
        finally:locks.close()
    return 0

class Controller:
    def __init__(self,db,*,start_thread=True,first_run=False):
        self.first_run=first_run
        self.db=Path(db);self.stop=threading.Event();self.guard=threading.RLock()
        self.session_child=None;self.child=None;self.library_child=None;self.last_token=None;self.stable=0;self.attempted=None;self.initial=True
        self.retry_at=0.;self.monitor={"state":"starting","detail":"Waiting for stable profile"}
        self.thread=threading.Thread(target=self.watch,daemon=True)
        if start_thread:self.thread.start()
    def note(self,state,detail,**extra):
        self.monitor={"state":state,"detail":detail,"checked_at":now(),**extra}
    def session_busy(self):
        if not experimental_enabled():return False
        from .desktop_sessions import running
        return bool(self.session_child and self.session_child.poll() is None) or running(self.db)

    def busy(self):return self.session_busy() or bool(self.child and self.child.poll() is None) or bool(self.library_child and self.library_child.poll() is None) or is_busy(self.db)
    def start(self,trigger):
        with self.guard:
            if self.busy():return {"accepted":False,"reason":"Update already running"}
            c=settings(self.db);problems=blockers(c,self.db)
            if problems:
                atomic_json(status_path(self.db),{"state":"blocked","stage":"Configuration required","error":"; ".join(problems),"finished":now()})
                return {"accepted":False,"reason":"; ".join(problems)}
            token=profile_token(c)
            # Independent update child owns the OS lock for the entire
            # pipeline. If the UI exits, it may finish its atomic publication.
            self.child=subprocess.Popen([sys.executable,"-B","-u","-m","tracker.desktop_runtime","update","--db",str(self.db),"--trigger",trigger],
                cwd=REPO,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,**hidden_flags())
            self.attempted=token;self.initial=False
            self.note("updating","Update started",trigger=trigger)
            return {"accepted":True}
    def recover_interrupted(self):
        """Persist an interrupted status only with the update lock held."""
        if self.child is not None and self.child.poll() is None:return False
        if (read_json(status_path(self.db),{}) or {}).get("state")!="running":return False
        try:
            with exclusive(update_lock(self.db)):
                s=read_json(status_path(self.db),{}) or {}
                if s.get("state")!="running":return False
                atomic_json(status_path(self.db),dict(s,state="error",stage="Interrupted update; retry",error="Previous update did not finish",finished=now(),done=None,total=None))
        except RuntimeError:return False
        return True
    def tick(self):
        with self.guard:
            if self.session_busy():
                self.note("session","Experimental session job in progress")
                return
            c=settings(self.db);token=profile_token(c)
            from .desktop_library_analysis import status as library_status,RUNNING
            if library_status(self.db).get("state") in RUNNING:
                self.note("library","Library analysis in progress");return
            # Observe exit, including failures before the update child could
            # write a status file. Don't treat a failed job as up to date.
            if self.child is not None and self.child.poll() is not None:
                exit_code=self.child.returncode;self.child=None
                s=read_json(status_path(self.db),{}) or {}
                if exit_code==PROFILE_RETRY_EXIT and s.get("state")=="pending":
                    self.attempted=None;self.stable=0
                    self.retry_at=time.monotonic()+15
                    self.note("pending","Profile changed during update; waiting for a stable save")
                elif exit_code:
                    if s.get("state") not in ("error","blocked"):
                        atomic_json(status_path(self.db),{"state":"error","stage":"Update process exited","error":"Update child exit code "+str(exit_code),"finished":now()})
                    self.note("failed","Update failed; see update status. Reload retries the same profile.")
                else:
                    # A save can land between launch and capture, or during scoring.
                    # Recompare the latest stable native bytes with the publication.
                    self.attempted=None
                    self.note("current","Update process completed; checking latest saved profile")
            if self.recover_interrupted():
                self.note("failed","Interrupted update recovered; previous publication retained")
            if token!=self.last_token:
                self.last_token=token;self.stable=0;self.retry_at=0.
            else:self.stable+=1
            if not token:
                self.note("missing_profile","Selected profile is not accessible");return
            if self.busy():
                s=read_json(status_path(self.db),{}) or {}
                captured=s.get("snapshot_token")
                queued=bool(captured and tuple(captured)!=token)
                self.note("updating","Update in progress; newer profile queued" if queued else "Update in progress",queued=queued);return
            if self.first_run:
                if not published(self.db):
                    self.note("setup","Confirm a profile to start the first import")
                    return
                self.first_run=False
            if self.stable<2:
                self.note("settling","Waiting for profile file to stabilize");return
            if self.attempted==token:return
            if time.monotonic()<self.retry_at:return
            enabled=c["update_on_startup"] if self.initial else c["auto_update"]
            if not enabled:
                self.initial=False;self.attempted=token
                self.note("disabled","Automatic check disabled for this profile state");return
            # Only consume the token after successful comparison or launch.
            # A missing dependency can appear without another profile write.
            problems=blockers(c,self.db)
            if problems:
                self.retry_at=time.monotonic()+15
                self.note("blocked","; ".join(problems))
                s=read_json(status_path(self.db),{}) or {}
                if s.get("state")!="blocked" or s.get("error")!="; ".join(problems):
                    atomic_json(status_path(self.db),{"state":"blocked","stage":"Configuration required","error":"; ".join(problems),"finished":now()})
                return
            dirty=needs_update(c,self.db)
            if not dirty:
                self.initial=False;self.attempted=token
                self.note("current","Saved profile matches published data")
                s=read_json(status_path(self.db),{}) or {}
                if s.get("state") in ("blocked","pending"):
                    atomic_json(status_path(self.db),{"state":"idle","stage":"Ready","finished":now()})
                return
            self.note("pending","Saved profile differs from published data")
            result=self.start("automatic")
            if result.get("accepted"):
                self.initial=False
            else:
                self.retry_at=time.monotonic()+15
                self.note("blocked",result.get("reason","Update unavailable"))
    def watch(self):
        while not self.stop.is_set():
            try:self.tick()
            except (OSError,ValueError,RuntimeError,sqlite3.Error,KeyError,TypeError) as e:
                with self.guard:
                    self.retry_at=time.monotonic()+15
                    self.note("check_error",str(e)[:1000])
            self.stop.wait(5)
    def dispatch(self,action,args):
        if not isinstance(action,str) or ((action=="r33_session" or action.startswith(("native_mina_","native_rating_"))) and not experimental_enabled()):
            raise ValueError("Unavailable in the public edition")
        with self.guard:
            if action=="r33_session":
                from .desktop_sessions import dispatch
                return dispatch(self,args)
            if action=="status":
                from .desktop_library_analysis import status as library_status,RUNNING
                library=library_status(self.db)
                c=settings(self.db);busy=self.busy();s=read_json(status_path(self.db),{"state":"idle","stage":"Ready"})
                if library.get("state") in RUNNING:s={"state":"running","stage":"Library analysis","done":library.get("done"),"total":library.get("total")}
                elif busy:s=dict(s,state="running",stage=s.get("stage") if s.get("state")=="running" else "Starting update")
                elif s.get("state")=="running":s=dict(s,state="error",stage="Interrupted update; retry",error="Previous update did not finish")
                elif s.get("state")=="pending":s=dict(s,stage="Profile changed; automatic retry pending" if c["auto_update"] else "Profile changed; Reload to retry")
                return {"experimental":experimental_enabled(),"update":s,"published":published(self.db),"busy":busy,"blockers":blockers(c,self.db),"monitor":self.monitor,
                        "preferences":{k:c[k] for k in BOOL_FIELDS+("cache_mib",)}}
            if action=="settings":
                root=bundle_root()
                theory=root/"engines/etterna-dan-theoretical.exe" if root else None
                return dict({k:v for k,v in settings(self.db).items() if k!="baseline"},bundled=root is not None,
                            bundled_theory=str(theory) if theory and theory.is_file() else "")
            if action=="native_rating_verified":
                if args:raise ValueError("Verified rating does not accept arbitrary inputs")
                if bundle_root():raise ValueError("MinaCalc 527 packaging pending")
                if self.busy():raise ValueError("Verified rating unavailable during another operation")
                from scripts.native_mina_rating_admission import safe_verified_locked
                with exclusive(update_lock(self.db)):
                    return safe_verified_locked(self.db)
            if action=="native_rating_shadow":
                if args:raise ValueError("Shadow diagnostics do not accept arbitrary inputs")
                if bundle_root():raise ValueError("MinaCalc 527 packaging pending")
                if self.busy():raise ValueError("Shadow diagnostics cannot run during another Tracker operation")
                from scripts.native_mina_rating_shadow import safe_audit_locked
                with exclusive(update_lock(self.db)):
                    return safe_audit_locked(self.db)
            if action in ("native_mina_status","native_mina_probe","native_mina_clear"):
                if args:raise ValueError("Native diagnostics do not accept arbitrary inputs")
                c=settings(self.db)
                if bundle_root():
                    if action!="native_mina_status":raise ValueError("MinaCalc 527 is not included in this packaged runtime yet")
                    return {"selected":c["mina_engine"],"effective_production_engine":"legacy","experimental":True,"production_enabled":False,
                            "available":False,"trusted":False,"engine_error":"Native packaging pending (6O.8.7)","cache_enabled":c["mina527_cache"],"cache_file_bytes":0}
                from scripts.native_mina_service import status as native_status,probe,clear_cache
                if action=="native_mina_status":return native_status(self.db,c)
                if self.busy():raise ValueError("Native diagnostics cannot run during another Tracker operation")
                with exclusive(update_lock(self.db)):
                    return clear_cache(self.db,c) if action=="native_mina_clear" else probe(self.db,c)
            if action=="discover":
                root=args.get("root","")
                if not isinstance(root,str) or len(root)>4096:raise ValueError("Invalid root")
                return discover(root)
            if action=="save":
                if args.get("mina_engine","legacy")!="legacy" and not experimental_enabled():
                    raise ValueError("Unavailable in the public edition")
                if self.busy():raise ValueError("Settings cannot change during an update")
                with exclusive(update_lock(self.db)):
                    previous=settings(self.db);c=fixed_settings(normalize_changes(previous,args),self.db)
                    if (c.get("baseline") or {}).get("needs_seed") and c.get("seed_report"):
                        from .desktop_api import load
                        report=load(c["seed_report"]);pub=published(self.db)
                        if not pub or report.get("incremental",{}).get("profile_sha256")!=pub.get("profile_sha256"):
                            raise ValueError("Seed report does not match existing desktop publication")
                        from .profile_view import read_view
                        view=read_view(c["index"],c["profile"]);view.pop("freshness",None)
                        if view!=report.get("profile_view"):raise ValueError("Seed report does not match inventory publication")
                        c["baseline"]=baseline(report);c["last_report"]=c["seed_report"]
                        if c["baseline"].get("reform_sha256"):c["reform_sha256"]=c["baseline"]["reform_sha256"]
                        if c["baseline"].get("verified_practice"):c["verified_practice"]=True
                    atomic_json(config_path(self.db),c)
                    if previous.get("cache_mib")!=c["cache_mib"]:
                        from .desktop_charts import prune
                        prune(self.db.parent/"chart-art-v1",None,c["cache_mib"]*1024*1024)
                self.attempted=None;self.initial=False;self.retry_at=0.;self.stable=0
                self.note("settling","Settings saved; rechecking profile" if c["auto_update"] else "Settings saved; automatic updates disabled")
                return {"saved":True,"blockers":blockers(c,self.db)}
            if action=="library_status":
                from .desktop_library_analysis import status
                return status(self.db)
            if action in ("library_start","library_resume","library_pause","library_cancel"):
                from . import desktop_library_analysis as la
                current=la.status(self.db)
                if action in ("library_pause","library_cancel"):
                    if current.get("state") not in la.RUNNING:raise ValueError("No active library analysis")
                    atomic_json(la.control_path(self.db),{"action":"pause" if action=="library_pause" else "cancel"})
                    return {"accepted":True}
                if self.busy() or current.get("state") in la.RUNNING:raise ValueError("Another Tracker operation is running")
                requested=current.get("options") if action=="library_resume" else args
                module="tracker.desktop_library_analysis"
                if isinstance(requested,dict) and requested.get("engine")=="native527":
                    if not experimental_enabled():raise ValueError("Unavailable in the public edition")
                    from scripts import native_mina_library as native_la
                    c=native_la.options(requested);native_la.config_root(self.db);module="scripts.native_mina_library"
                else:
                    c=la.options(requested);la.config_root(self.db)
                atomic_json(la.control_path(self.db),{})
                atomic_json(la.status_path(self.db),{"state":"starting","options":c,"started_epoch":time.time(),"done":0,"total":0})
                try:
                    self.library_child=subprocess.Popen([sys.executable,"-B","-u","-m",module,"--db",str(self.db),"--options",json.dumps(c)],cwd=REPO,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,**hidden_flags())
                except OSError as e:
                    atomic_json(la.status_path(self.db),{"state":"error","options":c,"message":str(e)});raise
                return {"accepted":True}
            if action=="update":return self.start("manual")
            raise ValueError("Unknown runtime action")

def serve(db):
    db=Path(db)
    with exclusive(db.parent/"desktop-controller.lock"):
        if bundle_root():bootstrap(db,{})
        controller=Controller(db,first_run=not published(db))
        try:
            for line in sys.stdin:
                try:
                    if len(line)>65536:raise ValueError("Request too large")
                    req=json.loads(line);args=req.get("args",{})
                    if not isinstance(args,dict):raise ValueError("Invalid arguments")
                    result={"ok":True,"data":controller.dispatch(req["command"],args)}
                except (OSError,ValueError,RuntimeError,KeyError,TypeError,sqlite3.Error) as e:result={"ok":False,"error":str(e)}
                print(json.dumps(result,ensure_ascii=True,allow_nan=False),flush=True)
        finally:
            controller.stop.set()
            controller.thread.join(timeout=1)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("command",choices=("serve","update"));p.add_argument("--db",type=Path,required=True)
    p.add_argument("--trigger",choices=("manual","automatic"),default="manual")
    p.add_argument("--full",action="store_true",help="bypass unchanged publication and deferred group reuse")
    p.add_argument("--no-unchanged",action="store_true",help="bypass unchanged publication only; retain deferred group reuse")
    a=p.parse_args()
    if a.command=="serve":serve(a.db);return 0
    return perform(a.db,a.trigger,resource_control=True,full=a.full,no_unchanged=a.no_unchanged)
if __name__=="__main__":raise SystemExit(main())
