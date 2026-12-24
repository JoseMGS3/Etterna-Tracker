"""Copy only pinned 4K Dan art into the local frontend, with Git blob verification."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess
import urllib.request

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict",action="store_true",help="Require all pinned artwork locally; no downloads or missing badges")
    parser.add_argument("--verify-dist",action="store_true",help="Verify the final Vite output against the manifest")
    args=parser.parse_args()
    front=Path(__file__).resolve().parents[1]
    manifest=json.loads((front/"tools/dan-assets.json").read_text())
    repo=front.parent/"reference-mania-hub"
    reference=repo/"public/images/dans"
    dest=front/"public/images/dans"
    rev=manifest["revision"]
    def verified(raw,entry):
        return len(raw)==entry["size"] and hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()==entry["sha"]
    def verify_directory(directory):
        expected=set(manifest["files"])
        actual={p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_file()}
        if actual!=expected:raise ValueError("Artwork file inventory differs: missing="+str(sorted(expected-actual))+" extra="+str(sorted(actual-expected)))
        for name,entry in manifest["files"].items():
            if not verified((directory/name).read_bytes(),entry):
                raise ValueError("Artwork differs from pinned blob: "+name)
        print(f"Verified {len(expected)} Dan assets in {directory}")
    if args.verify_dist:
        verify_directory(front/"dist/images/dans")
        return
    def sync(item):
        name,entry=item
        out=dest/name
        if out.is_file() and verified(out.read_bytes(),entry):return False
        local=reference/name
        data=local.read_bytes() if local.is_file() else b""
        if not verified(data,entry) and (repo/".git").exists():
            # A Windows checkout may have CRLF or other working-tree filters.
            # Read the exact pinned Git blob without checkout transformations.
            try:
                data=subprocess.check_output(
                    ["git","-C",str(repo),"cat-file","blob",
                     f"{rev}:public/images/dans/{name}"],
                    stderr=subprocess.PIPE,timeout=15)
            except (OSError,subprocess.SubprocessError):
                pass
        if not verified(data,entry):
            if args.strict:raise ValueError("Missing or invalid pinned local artwork: "+name)
            url="https://raw.githubusercontent.com/aleju03/mania-hub/"+rev+"/public/images/dans/"+name
            with urllib.request.urlopen(url,timeout=25) as response:
                data=response.read(entry["size"]+1)
        if not verified(data,entry):raise ValueError("Artwork differs from pinned blob: "+name)
        out.parent.mkdir(parents=True,exist_ok=True)
        temp=out.with_suffix(out.suffix+".tmp");temp.write_bytes(data);temp.replace(out)
        return True
    errors=[]
    def safe(item):
        try:return sync(item)
        except (OSError,ValueError) as exc:errors.append(f"{item[0]}: {exc}");return False
    with ThreadPoolExecutor(max_workers=4) as pool:
        updated=sum(pool.map(safe,manifest["files"].items()))
    print(f"Dan artwork: {updated} copied, {len(errors)} unavailable. Missing badges use text.")
    for err in errors[:5]:print(err)
    if args.strict:
        if errors:raise SystemExit("Required Dan artwork unavailable")
        verify_directory(dest)
if __name__=="__main__":main()
