"""Create a test-only native staging copy of an already verified portable.

CI/local smoke only. Never distribute this copy: dependency notices have
not been reviewed. The regular portable artifact remains untouched.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys

REPO=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(REPO))
from tracker.bundled_runtime import sha,verify_bundle
from scripts.native_mina_audit import request,verify_info

def verify(root):
    old=os.environ.get("ETTERNA_TRACKER_BUNDLE")
    os.environ["ETTERNA_TRACKER_BUNDLE"]=str(root)
    try:return verify_bundle()
    finally:
        if old is None:os.environ.pop("ETTERNA_TRACKER_BUNDLE",None)
        else:os.environ["ETTERNA_TRACKER_BUNDLE"]=old

def stage(base,output,native,expected):
    base=base.resolve(strict=True);output=output.resolve();native=native.resolve(strict=True)
    if output.exists() or output.is_relative_to(base) or base.is_relative_to(output) or native.is_relative_to(output):
        raise ValueError("Use a new disjoint staging directory")
    manifest=verify(base/"runtime")
    if manifest.get("native527_staging") is not None:raise ValueError("Expected ordinary portable source")
    if sha(base/"Etterna-Tracker.exe")!=manifest["desktop_sha256"]:raise ValueError("Desktop executable differs")
    if sha(native)!=expected.lower():raise ValueError("Native executable hash differs")
    info=request(native,[{"command":"info"}])[0];verify_info(info)
    shutil.copytree(base,output)
    root=output/"runtime"
    target=root/"engines/etterna-native-engine.exe";shutil.copy2(native,target)
    if sha(target)!=expected.lower():raise ValueError("Native executable changed during staging")
    for p in sorted((REPO/"scripts").glob("native_mina_*")):
        if p.suffix in (".py",".lua"):shutil.copy2(p,root/"app/scripts"/p.name)
    notices=root/"notices/native527-test-only";notices.mkdir()
    shutil.copy2(REPO/"native-engine/Cargo.lock",notices/"Cargo.lock")
    (notices/"DO-NOT-DISTRIBUTE.txt").write_text("CI smoke copy only. Native notices have not been reviewed. Not a distributable package.\n",encoding="utf-8")
    manifest["native527_staging"]={"sha256":expected.lower(),"info":info,"runtime_enabled":False,
                                   "test_only":True,"distribution_allowed":False}
    manifest["files"]={p.relative_to(root).as_posix():sha(p) for p in sorted(root.rglob("*"))
                       if p.is_file() and p!=root/"bundle-manifest.json"}
    (root/"bundle-manifest.json").write_text(json.dumps(manifest,indent=2,allow_nan=False),encoding="utf-8")
    verify(root)
    print("Native test-only staging created (do not distribute):",output)
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("base","output","native"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--sha256",required=True);a=p.parse_args();stage(a.base,a.output,a.native,a.sha256)
if __name__=="__main__":main()
