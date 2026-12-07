"""Strict independent replay + desktop publication audit in a new output directory."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

REPO=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(REPO))
from tracker.desktop_runtime import settings,blockers,command_for,exclusive,update_lock,atomic_json
from tracker.desktop_snapshot import capture
from tracker.desktop_resources import UpdateResources
from tracker.incremental_store import file_hash
from tracker.desktop_api import load,prepare
from scripts.desktop_audit import audit,compare

def independent_command(c,report,snapshot):
    cmd=command_for(c,report,snapshot)
    return [v for v in cmd if v not in ("--fast-metadata","--reuse-groups","--reuse-scores","--reuse-diagnostics")]+["--force","--no-replay-cache"]

def reproduce(db,out):
    db=Path(db).resolve(strict=True);out=Path(out).resolve()
    with exclusive(update_lock(db)),ExitStack() as cleanup:
        before=audit(db)
        if before["issues"]:raise ValueError("Existing desktop publication fails integrity audit")
        c=settings(db)
        problems=blockers(c,db,strict=True)
        if problems:raise ValueError("; ".join(problems))
        # Refuse any output in native, upstream, extra source or reference trees.
        protected=[Path(c[k]).resolve() for k in ("root","upstream","verified_references") if c.get(k)]
        protected.extend(Path(p).resolve() for p in c.get("source_dirs",[]))
        if any(out.is_relative_to(p) for p in protected):raise ValueError("Output must be outside protected source directories")
        profile=Path(c["profile"])
        if file_hash(profile)!=before.get("profile_sha256"):raise ValueError("Native profile differs from current publication; update Tracker first")
        out.mkdir(parents=True,exist_ok=False)
        resources=UpdateResources(c["cpu_limit"],c["process_priority"])
        cleanup.callback(resources.close)
        atomic_json(out/"before.json",before)
        c=dict(c,index=str(out/"inventory.db"),state=str(out/"state.db"),fast_metadata=False)
        rebuilt=out/"desktop.db";report_path=out/"report.json"
        env=dict(os.environ,PYTHONIOENCODING="utf-8")
        env.pop("MANIAHUB_THEORETICAL_RATE_ENGINE",None)
        if c.get("theory"):env["MANIAHUB_THEORETICAL_RATE_ENGINE"]=c["theory"]
        with tempfile.TemporaryDirectory(prefix="profile-snapshot-",dir=out) as tmp:
            snapshot=Path(tmp)/profile.name
            sha,_=capture(profile,snapshot)
            if sha!=before["profile_sha256"]:raise ValueError("Native profile changed before replay validation")
            cmd=independent_command(c,report_path,snapshot)
            # Keep console progress visible; no production DB is written.
            subprocess.run(cmd,cwd=REPO,env=env,check=True)
            report=load(report_path);inc=report["incremental"];perf=report["performance"]
            if inc.get("profile_sha256")!=sha or any(inc.get(k) is not False for k in ("group_reuse_enabled","individual_reuse_enabled","diagnostic_reuse_enabled","metadata_trust_enabled")) or perf.get("scores_reused")!=0:
                raise ValueError("Independent replay policy not proven")
            baseline=c.get("baseline") or {}
            if baseline.get("reform_required") and report.get("reform_audit") is None:raise ValueError("Required Reform audit absent")
            if baseline.get("registry_required"):
                registry=report.get("mania_hub_audit") or {}
                actual={str(r["beatmap_id"]):r.get("reference_sha256") for r in registry.get("reference_catalog",[])}
                if not registry or any(actual.get(k)!=v for k,v in baseline.get("references",{}).items()):raise ValueError("Required registry reference coverage differs")
            prepare(Path(c["root"]),profile,Path(c["index"]),report_path,rebuilt,profile_snapshot=snapshot)
            if file_hash(profile)!=sha:raise ValueError("Native profile changed during independent validation")
        after=audit(rebuilt)
        live=audit(db)
        result={"comparison":compare(before,after),"original_unchanged":before==live,"issues":after["issues"],
                "scores_reused":perf.get("scores_reused"),"resources":resources.metrics(),"resource_warning":resources.warning,"new_db":str(rebuilt),"report":str(report_path)}
        atomic_json(out/"after.json",after);atomic_json(out/"result.json",result)
        return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,default=REPO/"pruebasgpt/cache/desktop-ui.db")
    p.add_argument("--output-dir",type=Path,required=True,help="New directory; never overwrites existing files")
    a=p.parse_args()
    try:result=reproduce(a.db,a.output_dir)
    except (OSError,ValueError,RuntimeError,KeyError,subprocess.CalledProcessError) as exc:
        print("Independent validation failed: "+str(exc),file=sys.stderr);return 1
    print(json.dumps(result,indent=2,ensure_ascii=True))
    return 0 if result["comparison"].get("reproduction_candidate") and result["original_unchanged"] and not result["issues"] else 1

if __name__=="__main__":raise SystemExit(main())
