"""Build development dependencies. Never called by the packaged app."""
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tracker.bundled_runtime import REV,REFERENCE_FILES
URL="https://github.com/aleju03/mania-hub.git"


def run(*cmd,cwd=ROOT):
    subprocess.run(list(map(str,cmd)),cwd=cwd,check=True)


def verify(folder):
    if not (folder/".git").exists():
        raise ValueError("Missing Mania Hub Git repository: "+str(folder))
    run("git","cat-file","-e",REV+"^{commit}",cwd=folder)
    for path in REFERENCE_FILES:
        run("git","cat-file","-e",REV+":"+path,cwd=folder)


def prepare():
    missing=[tool for tool in ("git","cargo","node","npm") if not shutil.which(tool)]
    if missing:raise SystemExit("Missing development tools: "+", ".join(missing))
    ref=ROOT/"reference-mania-hub"
    if not ref.exists():
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            work=Path(temp)/"reference"
            run("git","init","-q",work)
            run("git","fetch","--depth=1",URL,REV,cwd=work)
            run("git","checkout","--detach",REV,cwd=work)
            verify(work)
            if ref.exists():raise FileExistsError(ref)
            work.rename(ref)
    else:
        verify(ref)
    suffix=".exe" if os.name=="nt" else ""
    for folder,exe in (("dan-engine","etterna-dan-engine"),("engine","etterna-ssr-engine")):
        base=ROOT/folder
        cmd=["cargo","build","--release","--target-dir",base/"target"]
        if (base/"Cargo.lock").is_file():cmd.append("--locked")
        run(*cmd,cwd=base)
        if not (base/"target"/"release"/(exe+suffix)).is_file():
            raise ValueError("Build did not produce "+exe)


if __name__=="__main__":
    prepare()
