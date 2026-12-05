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
    # Upgrade presentation data only when needed; keep the prior database on failure.
    upgrade=False
    if db.is_file():
        with sqlite3.connect(db.as_uri()+"?mode=ro",uri=True) as conn:
            row=conn.execute("SELECT value FROM meta WHERE key='profile'").fetchone()
            upgrade=not row or json.loads(row[0]).get("ui_revision")!=5
        conn.close()
    if not db.is_file() or a.refresh or a.prepare_only or upgrade:
        report=a.report or a.index.parent/"reports/profile-fast.json"
        if not report.is_file() and a.report is None:
            name="ManiaHub_Fase5J_Validacion_20261205_005908_870815.zip"
            for option in (repo/"pruebasgpt/referencias"/name,repo/"pruebasgpt"/name,home/"Desktop"/name):
                if option.is_file():report=option;break
        run([sys.executable,"-m","tracker.desktop_api","prepare","--root",root,"--profile",profile,
             "--index",a.index,"--report",report,"--db",db])
    else:
        print("Reusing last published desktop read model:",db,flush=True)
    # Do not print private avatar bytes or profile metadata into the terminal.
    with sqlite3.connect(db.as_uri()+"?mode=ro",uri=True) as conn:
        summary=json.loads(conn.execute("SELECT value FROM meta WHERE key='profile'").fetchone()[0])
    conn.close()
    print("Published plays:",summary["plays"],"| Native MSD coverage:",summary["metadata_coverage"],flush=True)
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
