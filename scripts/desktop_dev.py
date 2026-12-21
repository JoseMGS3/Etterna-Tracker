"""Development launcher: public edition, isolated first launch."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

def main():
    os.environ.pop("ETTERNA_TRACKER_BUNDLE",None)
    repo=Path(__file__).resolve().parents[1]
    data=Path(os.environ.get("LOCALAPPDATA") or Path.home()/".local"/"share")/"Etterna-Tracker"/"preview-r34"
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path)
    p.add_argument("--profile",type=Path)
    p.add_argument("--index",type=Path)
    p.add_argument("--report",type=Path)
    p.add_argument("--db",type=Path,default=data/"desktop-ui.db")
    p.add_argument("--prepare-only",action="store_true")
    p.add_argument("--refresh",action="store_true",help="Run an incremental update using saved settings")
    p.add_argument("--install",action="store_true",help="Install/update frontend development dependencies")
    p.add_argument("--experimental",action="store_true",help="Enable development-only recommendations, models and sessions")
    a=p.parse_args()
    os.environ["ETTERNA_TRACKER_EXPERIMENTAL"]="1" if a.experimental else "0"
    db=a.db.resolve()
    if a.experimental and db== (data/"desktop-ui.db").resolve():
        db=(data.parent/"dev-experimental"/"desktop-ui.db").resolve()
    db.parent.mkdir(parents=True,exist_ok=True)
    env=dict(os.environ,PYTHONIOENCODING="utf-8")
    env.pop("ETTERNA_TRACKER_BUNDLE",None)
    def run(cmd,cwd=repo):
        print(">",subprocess.list2cmdline([str(x) for x in cmd]),flush=True)
        subprocess.run([str(x) for x in cmd],cwd=cwd,env=env,check=True)
    if str(repo) not in sys.path:sys.path.insert(0,str(repo))
    from tracker.desktop_runtime import bootstrap, published
    seed={k:str(v.resolve()) for k,v in vars(a).items() if k in ("root","profile","index") and v}
    if a.report and not a.report.is_file():p.error("Report does not exist")
    bootstrap(db,seed,a.report)
    from tracker.desktop_runtime import settings,blockers
    c=settings(db)
    if a.refresh:
        run([sys.executable,"-m","tracker.desktop_runtime","update","--db",db,"--trigger","manual"])
    if a.prepare_only:
        print("Settings folder:",db.parent)
        for problem in blockers(c,db):print("Pending:",problem)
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
    env.setdefault("CARGO_TARGET_DIR",str(data/"desktop-target"))
    env.setdefault("CARGO_BUILD_JOBS","2")
    env.setdefault("CARGO_PROFILE_DEV_DEBUG","0")
    env.setdefault("CARGO_INCREMENTAL","0")
    env.update(ETTERNA_TRACKER_PYTHON=str(Path(sys.executable).resolve()),ETTERNA_TRACKER_REPO=str(repo),ETTERNA_TRACKER_DB=str(db),ETTERNA_TRACKER_NATIVE_ROOT=str((pub or {}).get("native_root") or c.get("root","")))
    run([npm,"run","tauri","--","dev"],front)

if __name__=="__main__":
    try:main()
    except (OSError,RuntimeError,ValueError,subprocess.CalledProcessError) as e:
        print("ERROR:",e,file=sys.stderr)
        raise SystemExit(1)
