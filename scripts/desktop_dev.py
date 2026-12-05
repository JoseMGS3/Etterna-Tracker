"""Development launcher: reuse one local read model and existing phase 5 outputs."""
import argparse
import os
import json
import sqlite3
from pathlib import Path
import shutil
import subprocess
import sys

def main():
    repo=Path(__file__).resolve().parents[1]
    home=Path.home()
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=home/"Desktop/a/Etterna")
    p.add_argument("--profile",type=Path)
    p.add_argument("--index",type=Path,default=home/"mh-audit-20261203_193151/phase5j-validation-20261205_005908_870815/inventory.db")
    p.add_argument("--report",type=Path)
    p.add_argument("--db",type=Path,default=repo/"pruebasgpt/cache/desktop-ui.db")
    p.add_argument("--prepare-only",action="store_true")
    p.add_argument("--refresh",action="store_true",help="Rebuild the read model from a matching published Phase 5 report")
    p.add_argument("--install",action="store_true",help="Install/update frontend development dependencies")
    a=p.parse_args()
    root=a.root.resolve()
    profile=(a.profile or root/"Save/LocalProfiles/00000002/Etterna.xml").resolve()
    db=a.db.resolve()
    env=dict(os.environ,PYTHONIOENCODING="utf-8")
    def run(cmd,cwd=repo):
        print(">",subprocess.list2cmdline([str(x) for x in cmd]),flush=True)
        subprocess.run([str(x) for x in cmd],cwd=cwd,env=env,check=True)
    if str(repo) not in sys.path:sys.path.insert(0,str(repo))
    from tracker.desktop_runtime import bootstrap, published
    report=a.report or a.index.parent/"reports/profile-fast.json"
    if not report.is_file() and a.report is None:
        name="ManiaHub_Fase5J_Validacion_20261205_005908_870815.zip"
        for option in (repo/"pruebasgpt/referencias"/name,repo/"pruebasgpt"/name,home/"Desktop"/name):
            if option.is_file():report=option;break
    seed={"root":str(root) if root.is_dir() else "","profile":str(profile) if profile.is_file() else "",
          "index":str(a.index.resolve()) if a.index.is_file() else "",
          "state":str((a.index.parent/"state.db").resolve()) if (a.index.parent/"state.db").is_file() else ""}
    c=bootstrap(db,seed,report if report.is_file() else None)
    # Existing revision 7 is compatible; old source metadata is migrated only
    # from the matching seed publication. New settings never relabel old data.
    if db.is_file():
        pub=published(db)
        if pub and not pub.get("native_root") and report.is_file() and seed["root"]:
            from tracker.desktop_api import load
            previous=load(report)
            if previous.get("incremental",{}).get("profile_sha256")==pub.get("profile_sha256"):
                with sqlite3.connect(db) as conn:
                    data=json.loads(conn.execute("SELECT value FROM meta WHERE key='profile'").fetchone()[0])
                    data.update(native_root=seed["root"],native_profile=seed["profile"] or None)
                    conn.execute("UPDATE meta SET value=? WHERE key='profile'",(json.dumps(data,ensure_ascii=True),))
    if a.refresh or a.prepare_only or (not db.is_file() and report.is_file() and seed["profile"] and seed["index"]):
        try:
            run([sys.executable,"-m","tracker.desktop_api","prepare","--root",root,"--profile",profile,
                 "--index",a.index,"--report",report,"--db",db])
        except subprocess.CalledProcessError:
            if a.refresh or a.prepare_only:raise
            print("Initial publication unavailable; configure and update inside Tracker.",flush=True)
    pub=published(db)
    if pub:print("Published plays:",pub["plays"],flush=True)
    else:print("No publication yet; use Settings and Reload.",flush=True)
    if a.prepare_only:return
    try:
        import PIL
    except ImportError:
        print("Chart artwork requires Pillow (optional). Install with python -m pip install Pillow; without it the UI uses a placeholder.",flush=True)
    front=repo/"frontend"
    npm=shutil.which("npm.cmd" if os.name=="nt" else "npm")
    if not npm or not shutil.which("cargo") or not shutil.which("node"):
        raise RuntimeError("Desktop development requires Node 22+, npm, Rust/Cargo and Windows MSVC build tools / WebView2")
    run([sys.executable,front/"tools/icon.py"])
    run([sys.executable,front/"tools/dan_assets.py"])
    if a.install or not (front/"node_modules/@tauri-apps/cli").is_dir():
        run([npm,"install","--no-audit","--no-fund"],front)
    # Reuse one local build cache, limit compilation memory and disk use.
    env.setdefault("CARGO_TARGET_DIR",str(repo/"pruebasgpt/cache/desktop-target"))
    env.setdefault("CARGO_BUILD_JOBS","2")
    env.setdefault("CARGO_PROFILE_DEV_DEBUG","0")
    env.setdefault("CARGO_INCREMENTAL","0")
    env.update(ETTERNA_TRACKER_PYTHON=str(Path(sys.executable).resolve()),ETTERNA_TRACKER_REPO=str(repo),ETTERNA_TRACKER_DB=str(db),ETTERNA_TRACKER_NATIVE_ROOT=str(root))
    run([npm,"run","tauri","--","dev"],front)

if __name__=="__main__":
    try:main()
    except (OSError,RuntimeError,ValueError,subprocess.CalledProcessError) as e:
        print("ERROR:",e,file=sys.stderr)
        raise SystemExit(1)
