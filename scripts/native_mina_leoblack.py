"""Pinned, offline, isolated Rust pattern analyzer. Head projection, not LN analysis."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess
import os
from .native_mina_export import digest,write_new
from tracker.incremental_store import file_hash

ROOT=Path(__file__).resolve().parent/"leoblack_reference"
REV="e841566697ccaf0a89ecf611d4b3039d61ce52d0"
SOURCES=("manifest.json","patterns.json","parser.json","jsmath.json","main.rs")
WORKSPACE="""[workspace]
resolver = "2"
members = ["dan-calc/crates/leoblack-patterns", "dan-calc/crates/leoblack-parser", "prism/crates/jsmath", "probe"]
[workspace.package]
edition = "2021"
license = "MIT"
publish = false
"""
PROBE="""[package]
name = "etterna-pattern-probe"
version = "0.1.0"
edition = "2021"
[dependencies]
leoblack-patterns = { path = "../dan-calc/crates/leoblack-patterns" }
"""
def canonical(x):return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def sources():
    manifest=json.loads((ROOT/"manifest.json").read_text(encoding="utf-8"))
    if manifest["revision"]!=REV:raise ValueError("Unexpected upstream revision")
    expected={e["path"]:e for e in manifest["files"]};files={}
    for name in SOURCES[1:4]:
        bundle=json.loads((ROOT/name).read_text(encoding="utf-8"))
        if bundle["revision"]!=REV:raise ValueError("Upstream bundle differs")
        for e in bundle["files"]:
            path=e["path"];p=Path(path);data=e["content"].encode("utf-8")
            if p.is_absolute() or ".." in p.parts or not path.startswith("algorithms/") or path in files:
                raise ValueError("Invalid bundle path")
            ref=expected[path]
            blob=hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
            if blob!=ref["sha"] or len(data)!=ref["size"]:raise ValueError("Git source blob mismatch: "+path)
            files[path]=data
    if set(files)!=set(expected):raise ValueError("Incomplete pinned source bundle")
    files["algorithms/Cargo.toml"]=WORKSPACE.encode();files["algorithms/probe/Cargo.toml"]=PROBE.encode()
    files["algorithms/probe/src/main.rs"]=(ROOT/"main.rs").read_bytes()
    return files

def source_identity():
    return digest(canonical({"revision":REV,"files":{k:digest(v) for k,v in sources().items()},
        "adapter_sha256":file_hash(Path(__file__).resolve())}))

def build(folder):
    files=sources();identity=source_identity()
    folder=folder.resolve();folder.mkdir(parents=True,exist_ok=False)
    for path,raw in files.items():
        dest=folder/path;dest.parent.mkdir(parents=True,exist_ok=True);write_new(dest,raw)
    cargo=folder/"algorithms/Cargo.toml"
    cmd=["cargo","--version"];version=subprocess.check_output(cmd,text=True).strip()
    rustc=subprocess.check_output(["rustc","--version"],text=True).strip()
    target=folder/"target"
    args=["--offline","--manifest-path",str(cargo),"--target-dir",str(target),"-p","etterna-pattern-probe"]
    subprocess.run(["cargo","test",*args],check=True)
    subprocess.run(["cargo","build","--release",*args],check=True)
    exe=target/"release"/("etterna-pattern-probe.exe" if os.name=="nt" else "etterna-pattern-probe")
    proof={"kind":"leoblack_head_probe_build_v1","revision":REV,"source_identity":identity,
           "cargo":version,"rustc":rustc,"binary_sha256":file_hash(exe),"parity_fixtures_passed":True}
    write_new(folder/"build.json",canonical(proof));print(json.dumps(proof,indent=2),flush=True)
    return proof

class Analyzer:
    def __init__(self,folder):
        self.folder=folder.resolve(strict=True);self.manifest=self.folder/"build.json"
        self.proof=json.loads(self.manifest.read_text(encoding="utf-8"));self.manifest_sha=file_hash(self.manifest)
        self.exe=self.folder/"target"/"release"/("etterna-pattern-probe.exe" if os.name=="nt" else "etterna-pattern-probe")
        if (self.proof["kind"]!="leoblack_head_probe_build_v1" or self.proof["revision"]!=REV
            or self.proof["source_identity"]!=source_identity() or self.proof["parity_fixtures_passed"] is not True):
            raise ValueError("Rebuild pinned pattern probe")
        self.verify()
    def verify(self):
        if file_hash(self.exe)!=self.proof["binary_sha256"] or file_hash(self.manifest)!=self.manifest_sha or source_identity()!=self.proof["source_identity"]:
            raise ValueError("Analyzer evidence changed")
    def analyze(self,rows,rate):
        if not math.isfinite(rate) or not .7<=rate<=2.:raise ValueError("Invalid research rate")
        body=str(len(rows))+"\n"+"".join(f"{m} {t*1000/rate:.17g}\n" for m,t in rows)
        result=subprocess.run([str(self.exe)],input=body,text=True,encoding="utf-8",capture_output=True,timeout=60)
        if result.returncode:raise ValueError("LeoBlack: "+result.stderr.strip()[:500])
        lines=result.stdout.splitlines()
        if not lines or lines[-1]!="END":raise ValueError("Incomplete analyzer output")
        report=None;clusters=[];found=[]
        for line in lines[:-1]:
            a=line.split("\t")
            if a[0]=="REPORT" and len(a)==5 and report is None:
                report={"category":a[1],"mode":a[2],"duration_ms":float(a[3]),"ln_ratio_projection":float(a[4])}
            elif a[0]=="CLUSTER" and len(a)==8:
                types=[(k,float(v)) for k,v in (x.split("=") for x in a[7].split("|") if x)]
                clusters.append({"core":a[1],"name":a[2],"bpm":float(a[3]),"amount_ms":float(a[4]),"importance":float(a[5]),
                                 "mixed":a[6]=="true","specific_types":types})
            elif a[0]=="FOUND" and len(a)==7:
                found.append({"core":a[1],"name":a[2] or a[1],"start_ms":float(a[3]),"end_ms":float(a[4]),
                              "ms_per_beat":float(a[5]),"mixed":a[6]=="true"})
            else:raise ValueError("Malformed analyzer output")
        if report is None or report["mode"]!="RC" or report["ln_ratio_projection"]!=0 or report["duration_ms"]<=0:
            raise ValueError("Not a 4K head-projection report")
        # Reject nonfinite output, preserving exact upstream cluster amount
        # rather than interpreting it as a union or disjoint chart share.
        canonical([report,clusters,found])
        report.update(clusters=clusters,top_five=clusters[:5],found_count=len(found),
                      rate=rate,revision=REV,projection="4k_tap_and_hold_heads_as_rice")
        return report,found

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("build",choices=["build"]);p.add_argument("--folder",required=True,type=Path)
    build(p.parse_args().folder)
if __name__=="__main__":main()
