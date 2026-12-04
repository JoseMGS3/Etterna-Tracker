"""Build an isolated, non-accrediting exact-rate engine from pinned upstream.

Does not alter the upstream checkout or ordinary engine. Requires cargo/git.
The only upstream source change is the rate normalization guard.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

REV="ed96e5341fa5d73d13dbccbb2556c1aedee14a68"
DEPENDENCIES={
    "chart-pipeline":"algorithms/dan-calc/crates/chart-pipeline",
    "dan-core":"algorithms/prism/crates/dan-core",
    "leoblack-ett":"algorithms/dan-calc/crates/leoblack-ett",
    "dan-calc":"algorithms/dan-calc/crates/dan-calc",
}
OLD="if rate.is_finite() && rate > 0.4 && rate < 2.5 {"
NEW="if rate.is_finite() && rate > 0.0 {"


def run(*args):
    subprocess.run([str(a) for a in args],check=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--upstream",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    upstream=args.upstream.resolve(strict=True)
    output=args.output.resolve()
    project=Path(__file__).resolve().parents[1]
    if output.exists() or output.is_relative_to(upstream) or output.is_relative_to(project):
        p.error("choose a new engine output outside the two repositories")
    with tempfile.TemporaryDirectory(prefix="mania-theoretical-rate-") as temp:
        root=Path(temp)
        clone=root/"upstream"
        run("git","clone","--shared","--no-checkout",upstream,clone)
        run("git","-C",clone,"checkout","--detach",REV)
        actual=subprocess.check_output(["git","-C",str(clone),"rev-parse","HEAD"],text=True).strip()
        if actual!=REV:
            raise ValueError("wrong upstream revision")
        labels=clone/DEPENDENCIES["dan-core"]/"src/labels.rs"
        original=labels.read_bytes()
        old=OLD.encode()
        if original.count(old)!=1:
            raise ValueError("upstream rate guard changed")
        patched=original.replace(old,NEW.encode())
        labels.write_bytes(patched)
        changed=subprocess.check_output(["git","-C",str(clone),"diff","--name-only"],text=True).splitlines()
        if changed!=[DEPENDENCIES["dan-core"]+"/src/labels.rs"]:
            raise ValueError("unexpected upstream source modification")
        worker=root/"worker"
        shutil.copytree(project/"dan-engine"/"src",worker/"src")
        manifest=(project/"dan-engine"/"Cargo.toml").read_text(encoding="utf-8")
        for name,relative in DEPENDENCIES.items():
            old=f'{name} = {{ git = "https://github.com/aleju03/mania-hub", rev = "{REV}"'
            new=f'{name} = {{ path = '+json.dumps(str(clone/relative))
            if manifest.count(old)!=1:
                raise ValueError(f"unexpected pinned manifest dependency: {name}")
            manifest=manifest.replace(old,new)
        (worker/"Cargo.toml").write_text(manifest,encoding="utf-8")
        lock=project/"dan-engine"/"Cargo.lock"
        if lock.exists():
            shutil.copy2(lock,worker/"Cargo.lock")
        # The regular worker parity tests still run, plus exact-rate tests.
        run("cargo","test","--release","--target-dir",worker/"target","--manifest-path",worker/"Cargo.toml")
        run("cargo","build","--release","--locked","--target-dir",worker/"target","--manifest-path",worker/"Cargo.toml")
        binary=worker/"target"/"release"/("etterna-dan-engine.exe" if os.name=="nt" else "etterna-dan-engine")
        output.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(binary,output)
        meta={"policy":"isolated_exact_theoretical_rate_v1","upstream_revision":REV,
              "original_labels_sha256":hashlib.sha256(original).hexdigest(),
              "patched_labels_sha256":hashlib.sha256(patched).hexdigest(),
              "binary_sha256":hashlib.sha256(output.read_bytes()).hexdigest(),
              "cargo_lock_sha256":hashlib.sha256((worker/"Cargo.lock").read_bytes()).hexdigest(),
              "ordinary_accreditation_interval":"0.4 < rate < 2.5"}
        output.with_suffix(output.suffix+".json").write_text(json.dumps(meta,indent=2),encoding="utf-8")
        print(json.dumps(meta,indent=2))


if __name__=="__main__":
    main()
