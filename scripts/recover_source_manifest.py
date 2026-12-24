"""Recover only the exact source manifest pinned by a desktop publication."""
import argparse
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import re
import time

from tracker import desktop_runtime as rt

def sha(data):
    return hashlib.sha256(data).hexdigest()

def candidates(db, c, searches):
    current=Path(c["manifest"]) if c.get("manifest") else None
    directories=[rt.REPO, db.parent, db.parent.parent]
    if c.get("index"):directories.append(Path(c["index"]).parent)
    if current:directories.append(current.parent)
    directories.extend(Path(x) for x in c.get("source_dirs", []))
    files=[current] if current else []
    for path in searches:
        (directories if path.is_dir() else files).append(path)
    patterns=["*manifest*.json", "external-osu-sources*.json"]
    if current:patterns.append(current.name)
    for directory in directories:
        if directory.is_dir():
            for pattern in patterns:files.extend(sorted(directory.glob(pattern)))
    return list(dict.fromkeys(x.resolve() for x in files if x and x.is_file()))

def recover(db, searches=(), *, apply=False):
    db=Path(db).resolve(strict=True)
    cfg=rt.config_path(db)
    with rt.exclusive(rt.update_lock(db)) if apply else nullcontext():
        original=cfg.read_bytes()
        c=json.loads(original)
        expected=(c.get("baseline") or {}).get("manifest_sha256")
        if not isinstance(expected,str) or not re.fullmatch("[0-9a-fA-F]{64}",expected):
            raise ValueError("No validated source manifest hash in the saved publication")
        expected=expected.lower()
        current=Path(c["manifest"]) if c.get("manifest") else None
        actual=sha(current.read_bytes()) if current and current.is_file() else None
        result={"expected_sha256":expected,"current_sha256":actual,"current_path":str(current) if current else None}
        if actual==expected:return dict(result,status="already_valid")
        files=candidates(db,c,searches);result["candidates_checked"]=len(files)
        matched=None
        for path in files:
            try:
                if path.stat().st_size>32*1024*1024:continue
                data=path.read_bytes()
            except OSError:continue
            # Git on Windows may have changed only the newline representation.
            # Never accept the conversion unless the original pinned hash matches.
            lf=data.replace(b"\r\n",b"\n")
            for mode,content in (("exact",data),("LF",lf),("CRLF",lf.replace(b"\n",b"\r\n"))):
                if sha(content)==expected:
                    matched=(path,mode,content);break
            if matched:break
        if not matched:return dict(result,status="not_found")
        path,mode,content=matched
        result.update(status="recoverable",candidate=str(path),conversion=mode)
        if not apply:return result
        # Store an independent frozen copy; do not modify a version-controlled
        # manifest, source installation, score database or baseline hash.
        destination=db.parent/"validated-manifests"/(expected+".json")
        for k in ("root","upstream"):
            if c.get(k) and destination.resolve().is_relative_to(Path(c[k]).resolve()):
                raise ValueError("Recovery destination is inside a protected installation")
        destination.parent.mkdir(parents=True,exist_ok=True)
        if not destination.exists():
            with destination.open("xb") as f:f.write(content)
        if sha(destination.read_bytes())!=expected:raise ValueError("Recovered manifest hash differs")
        if cfg.read_bytes()!=original:raise ValueError("Settings changed during recovery")
        backup=cfg.with_name(cfg.name+".manifest-backup-"+str(time.time_ns()))
        with backup.open("xb") as f:f.write(original)
        c["manifest"]=str(destination)
        rt.atomic_json(cfg,c)
        return dict(result,status="recovered",path=str(destination),settings_backup=str(backup))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True)
    p.add_argument("--search",type=Path,action="append",default=[])
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    report=recover(a.db,a.search,apply=a.apply)
    print(json.dumps(report,indent=2,ensure_ascii=True))
    return 1 if report["status"]=="not_found" else 0

if __name__=="__main__":raise SystemExit(main())
