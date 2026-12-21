"""Stage a Windows x64 portable candidate. Build tools are needed only here."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

REPO=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(REPO))
from tracker.bundled_runtime import REV,REFERENCE_FILES,sha

PYTHON_VERSION="3.13.13"
PYTHON_SHA256="8766a8775746235e23cf5aee5027ab1060bb981d93110577adcf3508aa0cbd55"
NODE_VERSION="22.22.2"
PILLOW_VERSION="12.2.0"

def download(url,path):
    with urllib.request.urlopen(url,timeout=120) as response,path.open("xb") as out:
        shutil.copyfileobj(response,out)
    return sha(path)

def extract(archive,target):
    target=target.resolve();target.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        for item in z.infolist():
            p=(target/item.filename).resolve()
            if not p.is_relative_to(target):raise ValueError("Unsafe archive member")
        z.extractall(target)

def git(upstream,*args):
    return subprocess.check_output(["git","-C",str(upstream),*args])

def copy_code(runtime):
    app=runtime/"app";app.mkdir()
    shutil.copytree(REPO/"tracker",app/"tracker",ignore=shutil.ignore_patterns("__pycache__","*.pyc","*.pyo"))
    scripts=app/"scripts";scripts.mkdir()
    for p in sorted((REPO/"scripts").glob("*.mjs")):shutil.copy2(p,scripts/p.name)

def export_reference(upstream,target):
    tree=git(upstream,"rev-parse",REV+"^{tree}").decode().strip()
    if git(upstream,"rev-parse",REV+"^{commit}").decode().strip()!=REV:raise ValueError("Reference commit differs")
    files={}
    for name in REFERENCE_FILES:
        raw=git(upstream,"show",REV+":"+name)
        p=target/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
        files[name]=hashlib.sha256(raw).hexdigest()
    (target/"reference-manifest.json").write_text(json.dumps({"revision":REV,"tree":tree,"files":files},indent=2),encoding="utf-8")

def build(args):
    if os.name!="nt" or sys.maxsize<=2**32:raise ValueError("Use Windows x64")
    if sys.version_info[:2]!=(3,13):raise ValueError("Build with x64 Python 3.13 to select matching Pillow wheel")
    output=args.output.resolve()
    if output.exists():raise ValueError("Output directory must be new")
    inputs=[args.desktop,args.dan,args.ssr,args.upstream]+([args.theory] if args.theory else [])
    if bool(args.mina527)!=bool(args.mina527_sha256) or bool(args.mina527)!=bool(args.mina527_notices):
        raise ValueError("Native staging requires executable, pinned SHA-256 and reviewed notices")
    native_info=None
    if args.mina527:
        from scripts.native_mina_audit import request,verify_info
        native=args.mina527.resolve(strict=True)
        if sha(native)!=args.mina527_sha256.lower():raise ValueError("Native 527 executable hash differs")
        native_info=request(native,[{"command":"info"}])[0];verify_info(native_info)
        inputs.extend([native,args.mina527_notices])
    if any(p.resolve().is_relative_to(output) for p in inputs):raise ValueError("Output overlaps input")
    output.mkdir(parents=True);runtime=output/"runtime";runtime.mkdir()
    with tempfile.TemporaryDirectory(prefix="tracker-build-") as tmp:
        tmp=Path(tmp)
        py=tmp/"python.zip"
        pyhash=download(f"https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-embed-amd64.zip",py)
        if pyhash!=PYTHON_SHA256:raise ValueError("Python archive SHA256 differs")
        extract(py,runtime/"python")
        # No pip, site hooks or system Python search paths at runtime.
        (runtime/"python/python313._pth").write_text("python313.zip\n.\n../app\n../site-packages\n",encoding="ascii")
        node_name=f"node-v{NODE_VERSION}-win-x64.zip"
        base=f"https://nodejs.org/dist/v{NODE_VERSION}/"
        sums=tmp/"SHASUMS256.txt";download(base+"SHASUMS256.txt",sums)
        expected={line.split()[1].lstrip("*"):line.split()[0] for line in sums.read_text().splitlines() if len(line.split())==2}
        archive=tmp/node_name;nodehash=download(base+node_name,archive)
        if expected.get(node_name)!=nodehash:raise ValueError("Node archive SHA256 differs")
        extract(archive,tmp/"node")
        source=tmp/"node"/node_name.removesuffix(".zip")
        dest=runtime/"node";dest.mkdir()
        for name in ("node.exe","LICENSE","README.md","CHANGELOG.md"):
            shutil.copy2(source/name,dest/name)
        subprocess.run([sys.executable,"-m","pip","download","--only-binary=:all:","--no-deps","--dest",str(tmp),"Pillow=="+PILLOW_VERSION],check=True)
        wheels=[p for p in tmp.glob("*.whl") if p.name.lower().startswith("pillow-")]
        if len(wheels)!=1:raise ValueError("Expected exactly one Pillow wheel")
        wheel=wheels[0];wheelhash=sha(wheel)
        subprocess.run([sys.executable,"-m","pip","install","--no-index","--no-deps","--no-compile","--target",str(runtime/"site-packages"),str(wheel)],check=True)
    copy_code(runtime)
    export_reference(args.upstream.resolve(strict=True),runtime/"reference-mania-hub")
    engines=runtime/"engines";engines.mkdir()
    for source,name in ((args.dan,"etterna-dan-engine.exe"),(args.ssr,"etterna-ssr-engine.exe")):
        shutil.copy2(source,engines/name)
    if args.mina527:
        target=engines/"etterna-native-engine.exe"
        shutil.copy2(args.mina527,target)
        if sha(target)!=args.mina527_sha256.lower():raise ValueError("Native executable changed during staging")
        for source in (REPO/"scripts").glob("native_mina_*"):
            if source.suffix in (".py",".lua"):shutil.copy2(source,runtime/"app/scripts"/source.name)
    if args.theory:
        name="etterna-dan-theoretical.exe"
        shutil.copy2(args.theory,engines/name)
        shutil.copy2(args.theory.with_suffix(args.theory.suffix+".json"),engines/(name+".json"))
        meta=json.loads((engines/(name+".json")).read_text())
        if meta.get("upstream_revision")!=REV or meta.get("binary_sha256")!=sha(engines/name):
            raise ValueError("Theoretical engine provenance differs")
    notices=runtime/"notices";notices.mkdir()
    shutil.copy2(REPO/"LICENSE",notices/"Tracker-LICENSE")
    shutil.copy2(REPO/"frontend/THIRD_PARTY_NOTICES.md",notices/"frontend-THIRD_PARTY_NOTICES.md")
    if args.mina527:
        # Caller supplies reviewed dependency license and notice files; no
        # distribution enablement until provenance and portable smoke pass.
        if not args.mina527_notices.is_dir() or not any(args.mina527_notices.iterdir()):raise ValueError("Missing native dependency notices")
        shutil.copytree(args.mina527_notices,notices/"native527")
    for p in (REPO/"engine").glob("LICENSE*"):shutil.copy2(p,notices/p.name)
    for folder in ("engine","dan-engine","frontend/src-tauri"):
        lock=REPO/folder/"Cargo.lock"
        if lock.exists():shutil.copy2(lock,notices/(folder.replace("/","-")+"-Cargo.lock"))
    npm_lock=REPO/"frontend/package-lock.json"
    if npm_lock.exists():shutil.copy2(npm_lock,notices/"frontend-package-lock.json")
    shutil.copy2(args.desktop,output/"Etterna-Tracker.exe")
    files={p.relative_to(runtime).as_posix():sha(p) for p in sorted(runtime.rglob("*")) if p.is_file()}
    manifest={"schema":1,"revision":REV,"tracker_commit":git(REPO,"rev-parse","HEAD").decode().strip(),
              "python":PYTHON_VERSION,"node":NODE_VERSION,"pillow":PILLOW_VERSION,
              "downloads":{"python_sha256":pyhash,"node_sha256":nodehash,"pillow_wheel_sha256":wheelhash},
              "desktop_sha256":sha(output/"Etterna-Tracker.exe"),"files":files}
    if args.mina527:manifest["native527_staging"]={"sha256":args.mina527_sha256.lower(),"info":native_info,"runtime_enabled":False}
    (runtime/"bundle-manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")
    print("Portable candidate staged:",output)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("output","desktop","dan","ssr","upstream"):p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--theory",type=Path)
    p.add_argument("--mina527",type=Path,help="Stage verified native binary; runtime remains disabled")
    p.add_argument("--mina527-sha256")
    p.add_argument("--mina527-notices",type=Path)
    build(p.parse_args())
if __name__=="__main__":main()
