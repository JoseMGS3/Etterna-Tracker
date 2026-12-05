"""Copy only pinned 4K Dan art into the local frontend, with Git blob verification."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import urllib.request

def main():
    front=Path(__file__).resolve().parents[1]
    manifest=json.loads((front/"tools/dan-assets.json").read_text())
    reference=front.parent/"reference-mania-hub/public/images/dans"
    dest=front/"public/images/dans"
    rev=manifest["revision"]
    def verified(raw,entry):
        return len(raw)==entry["size"] and hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()==entry["sha"]
    def sync(item):
        name,entry=item
        out=dest/name
        if out.is_file() and verified(out.read_bytes(),entry):return False
        local=reference/name
        data=local.read_bytes() if local.is_file() else b""
        if not verified(data,entry):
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
if __name__=="__main__":main()
