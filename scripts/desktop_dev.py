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
    os.environ.pop("ETTERNA_TRACKER_BUNDLE",None)
    repo=Path(__file__).resolve().parents[1]
    home=Path.home()
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path)
    p.add_argument("--profile",type=Path)
    p.add_argument("--index",type=Path)
    p.add_argument("--report",type=Path)
    p.add_argument("--db",type=Path,default=repo/"pruebasgpt/cache/desktop-ui.db")
    p.add_argument("--prepare-only",action="store_true")
    p.add_argument("--refresh",action="store_true",help="Rebuild the read model from a matching published Phase 5 report")
    p.add_argument("--install",action="store_true",help="Install/update frontend development dependencies")
    a=p.parse_args()
    db=a.db.resolve()
    # Legacy defaults are only migration hints for the existing 5J setup.
    legacy_root=home/"Desktop/a/Etterna"
    legacy_index=home/"mh-audit-20261203_193151/phase5j-validation-20261205_005908_870815/inventory.db"
    index=(a.index or legacy_index).resolve()
    root=(a.root or legacy_root).resolve()
    profile=(a.profile or root/"Save/LocalProfiles/00000002/Etterna.xml").resolve()
    env=dict(os.environ,PYTHONIOENCODING="utf-8")
    env.pop("ETTERNA_TRACKER_BUNDLE",None)
    def run(cmd,cwd=repo):
        print(">",subprocess.list2cmdline([str(x) for x in cmd]),flush=True)
        subprocess.run([str(x) for x in cmd],cwd=cwd,env=env,check=True)
    if str(repo) not in sys.path:sys.path.insert(0,str(repo))
    from tracker.desktop_runtime import bootstrap, published, exclusive, update_lock, detect_roots, profiles
    report=a.report or index.parent/"reports/profile-fast.json"
    if not report.is_file() and a.report is None:
        name="ManiaHub_Fase5J_Validacion_20261205_005908_870815.zip"
        for option in (repo/"pruebasgpt/referencias"/name,repo/"pruebasgpt"/name,home/"Desktop"/name):
            if option.is_file():report=option;break
    # On a new installation, detect roots/profiles rather than picking a
    # hardcoded slot. The historical slot is used only with the legacy report.
    if a.root is None and not root.is_dir():
        roots=detect_roots()
        if len(roots)==1:root=Path(roots[0])
    ps=profiles(str(root))
    if a.profile is None and (a.root is not None or not report.is_file() or not profile.is_file()):
        profile=Path(ps[0]) if len(ps)==1 else None
    seed={"root":str(root) if root.is_dir() else "","profile":str(profile) if profile and profile.is_file() else "",
          "index":str(index) if index.is_file() or a.index else "",
          "state":str((index.parent/"state.db").resolve()) if (index.parent/"state.db").is_file() else ""}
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
            chosen_root=a.root or c["root"];chosen_profile=a.profile or c["profile"]
            chosen_index=a.index or c["index"];chosen_report=a.report or c.get("last_report") or report
            if not all((chosen_root,chosen_profile,chosen_index,chosen_report)):raise ValueError("Configure the installation and matching report first")
            with exclusive(update_lock(db)),exclusive(str(Path(chosen_index).resolve())+".desktop.lock"):
                run([sys.executable,"-m","tracker.desktop_api","prepare","--root",chosen_root,"--profile",chosen_profile,
                     "--index",chosen_index,"--report",chosen_report,"--db",db])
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
    env.update(ETTERNA_TRACKER_PYTHON=str(Path(sys.executable).resolve()),ETTERNA_TRACKER_REPO=str(repo),ETTERNA_TRACKER_DB=str(db),ETTERNA_TRACKER_NATIVE_ROOT=str((pub or {}).get("native_root") or root))
    run([npm,"run","tauri","--","dev"],front)

if __name__=="__main__":
    try:main()
    except (OSError,RuntimeError,ValueError,subprocess.CalledProcessError) as e:
        print("ERROR:",e,file=sys.stderr)
        raise SystemExit(1)
