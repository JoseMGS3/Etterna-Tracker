"""Fixed packaged paths and verified reference source; development retains Git."""
import hashlib
import json
import os
from pathlib import Path
import subprocess

REV="ed96e5341fa5d73d13dbccbb2556c1aedee14a68"
REFERENCE_FILES=(
 "algorithms/replay-judge/mania-replay-judgement.ts",
 "algorithms/ln/workload.ts","algorithms/dan-estimator/ln.ts",
 "algorithms/dan-estimator/ln-effective.ts","algorithms/classification/jack-demand.ts",
 "algorithms/player/skill-ratings.ts","algorithms/player/dan-clears.ts",
 "algorithms/player/dan-credit.ts","algorithms/player/dan-courses.ts","LICENSE",
)

def bundle_root():
    value=os.environ.get("ETTERNA_TRACKER_BUNDLE")
    return Path(value).resolve(strict=True) if value else None

def child_flags():
    return {"creationflags":0x08000000} if os.name=="nt" and bundle_root() else {}

def node_binary(node="node"):
    root=bundle_root()
    if root:
        path=(root/"node/node.exe").resolve(strict=True)
        if not path.is_relative_to(root):raise ValueError("Bundled Node path escaped runtime")
        return str(path)
    return node

def engine_binary(name,default):
    root=bundle_root()
    return root/"engines"/(name+".exe") if root else default

def reference_root():
    root=bundle_root()
    return root/"reference-mania-hub" if root else None

def sha(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda:stream.read(1024*1024),b""):h.update(block)
    return h.hexdigest()

def reference_manifest(upstream):
    expected=reference_root()
    if expected is None:return None
    root=Path(upstream).resolve(strict=True)
    if root!=expected.resolve():raise ValueError("Packaged reference path cannot be overridden")
    manifest=json.loads((root/"reference-manifest.json").read_text(encoding="utf-8"))
    if manifest.get("revision")!=REV or set(manifest.get("files",{}))!=set(REFERENCE_FILES):
        raise ValueError("Packaged reference manifest differs")
    tree=manifest.get("tree","")
    if not isinstance(tree,str) or len(tree)!=40 or any(c not in "0123456789abcdef" for c in tree):
        raise ValueError("Invalid pinned reference tree")
    for name,digest in manifest["files"].items():
        p=(root/name).resolve(strict=True)
        if not p.is_relative_to(root) or sha(p)!=digest:raise ValueError("Bundled reference hash differs: "+name)
    return manifest

def reference_bytes(upstream,name):
    if name not in REFERENCE_FILES:raise ValueError("Unknown reference source")
    if reference_manifest(upstream) is not None:return (Path(upstream)/name).read_bytes()
    return subprocess.check_output(["git","-C",str(upstream),"show",REV+":"+name])

def reference_tree(upstream):
    manifest=reference_manifest(upstream)
    return manifest["tree"] if manifest is not None else subprocess.check_output(["git","-C",str(upstream),"rev-parse",REV+"^{tree}"]).decode().strip()

def fixed_settings(c,db):
    root=bundle_root()
    if not root:return c
    data=Path(db).resolve().parent
    if data.is_relative_to(root):raise ValueError("Production data must be outside the bundled runtime")
    return dict(c,engine=str(engine_binary("etterna-dan-engine",None)),
                upstream=str(reference_root()),index=str(data/"inventory.db"),state=str(data/"state.db"))

def verify_bundle():
    root=bundle_root()
    if root is None:raise ValueError("Packaged runtime required")
    m=json.loads((root/"bundle-manifest.json").read_text(encoding="utf-8"))
    if m.get("schema")!=1 or m.get("revision")!=REV:raise ValueError("Unsupported runtime manifest")
    files=m.get("files")
    if not isinstance(files,dict) or not files:raise ValueError("Empty runtime manifest")
    required={"python/python.exe","node/node.exe","engines/etterna-dan-engine.exe","engines/etterna-ssr-engine.exe",
              "app/tracker/bundled_runtime.py","reference-mania-hub/reference-manifest.json"}
    if not required<=set(files):raise ValueError("Incomplete runtime manifest")
    actual={p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and p!=root/"bundle-manifest.json"}
    if actual!=set(files):raise ValueError("Packaged runtime file list differs")
    for name,digest in files.items():
        p=(root/name).resolve(strict=True)
        if not p.is_relative_to(root) or not p.is_file() or sha(p)!=digest:
            raise ValueError("Runtime file hash differs: "+name)
    reference_manifest(reference_root())
    return m
