"""Read-only audit of published desktop data; optional exact semantic comparison."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tracker.desktop_api import readonly

def encoded(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(",",":")).encode("utf-8")

def audit(path):
    result={"tables":{},"meta":{},"issues":[]}
    with readonly(path,check=True) as db:
        db.execute("BEGIN")
        if [r[0] for r in db.execute("PRAGMA quick_check")]!=["ok"]:
            result["issues"].append("SQLite quick_check failed")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            result["issues"].append("Foreign key check failed")
        for table,order in (("plays","score_key"),("library","chart_id"),("skill_scores","skill,score_key"),("play_charts","score_key")):
            digest=hashlib.sha256();n=0
            for row in db.execute("SELECT * FROM "+table+" ORDER BY "+order):
                data=dict(row)
                if "payload" in data:
                    payload=json.loads(data["payload"])
                    key="score_key" if table=="plays" else "chart_id"
                    if payload.get(key)!=data[key] and "Payload identity mismatch: "+table not in result["issues"]:
                        result["issues"].append("Payload identity mismatch: "+table)
                    data["payload"]=payload
                digest.update(encoded(data)+b"\n");n+=1
            result["tables"][table]={"rows":n,"sha256":digest.hexdigest()}
        for row in db.execute("SELECT key,value FROM meta ORDER BY key"):
            key=row[0];value=json.loads(row[1])
            if key=="profile":
                result["profile_sha256"]=value.get("profile_sha256")
                result["published_at"]=value.get("published_at")
                if value.get("plays")!=result["tables"]["plays"]["rows"]:
                    result["issues"].append("Profile play count mismatch")
                if value.get("library_count")!=result["tables"]["library"]["rows"]:
                    result["issues"].append("Profile library count mismatch")
                # Omit publication timestamp only; retain actual ratings and identity.
                value.pop("published_at",None)
            elif key=="clears":
                value.pop("published_at",None)
            result["meta"][key]=hashlib.sha256(encoded(value)).hexdigest()
        for key in ("profile","clears","progression","contribution_inputs"):
            if key not in result["meta"]:result["issues"].append("Missing meta: "+key)
    return result

def compare(before,after):
    if not before.get("profile_sha256") or before.get("profile_sha256")!=after.get("profile_sha256"):
        return {"comparable":False,"reason":"Different or missing native profile hash"}
    changes=[key+"."+name for key in ("tables","meta") for name in sorted(set(before[key])|set(after[key])) if before[key].get(name)!=after[key].get(name)]
    identical=not changes and not before["issues"] and not after["issues"]
    distinct=bool(before.get("published_at") and after.get("published_at") and before["published_at"]!=after["published_at"])
    return {"comparable":True,"identical":identical,"differences":changes,
            "distinct_publication":distinct,"reproduction_candidate":identical and distinct}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,default=Path(__file__).resolve().parents[1]/"pruebasgpt/cache/desktop-ui.db")
    p.add_argument("--compare",type=Path,help="Earlier JSON report from this tool")
    p.add_argument("--require-new-publication",action="store_true",help="Reject comparison with the same publication timestamp")
    args=p.parse_args()
    if args.require_new_publication and not args.compare:p.error("--require-new-publication needs --compare")
    current=audit(args.db)
    if args.compare:
        try:
            raw=args.compare.read_bytes()
            encoding="utf-16" if raw.startswith((b"\xff\xfe",b"\xfe\xff")) else "utf-8-sig"
            current["comparison"]=compare(json.loads(raw.decode(encoding)),current)
        except (OSError,ValueError,KeyError,TypeError) as exc:p.error("Cannot read reference audit: "+str(exc))
    print(json.dumps(current,indent=2,ensure_ascii=True))
    if current["issues"] or (args.compare and not current["comparison"].get("identical")) or (args.require_new_publication and not current["comparison"].get("distinct_publication")):raise SystemExit(1)

if __name__=="__main__":main()
