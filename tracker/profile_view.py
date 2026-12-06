"""Small last-published profile view; independent credentials never alter history."""
import argparse
from datetime import datetime,timezone
import json
import math
from pathlib import Path
import sqlite3
from contextlib import closing
from .incremental_store import APP_ID,VERSION,canonical_path
from .player_dan import label
from .verified_clears import local_practice_status

CATEGORIES=("rice","ln","jack","tech","speed","stamina")

def compose(ratings,reform=None,registry=None):
    rc=ratings.get("rc") or {}
    calc={"rice":rc,"ln":ratings.get("ln"),**(rc.get("skillsets") or {})}
    evidence={c:[] for c in CATEGORIES}
    for row in (reform or {}).get("local_attempts",[]):
        if (row.get("status")!="local_archive_clear" or row.get("ordinary_simulation_reproduced") is not True
            or row.get("player_dan_credit") is not None):continue
        category="rice" if row.get("kind")=="course" else row.get("skillset")
        if category in evidence:evidence[category].append(("reform",row))
    for row in (registry or {}).get("all_qualifying_attempts",[]):
        if row.get("status")=="local_practice_clear" and local_practice_status(row)=="local_practice_clear":
            category=row.get("skillset")
            if category in evidence:evidence[category].append(("reform_public_practice",row))
            continue
        if (row.get("status")!="verified_clear" or row.get("verified_registry_credential") is not True
            or row.get("ordinary_simulation_reproduced") is not True or row.get("player_dan_credit") is not None):continue
        category=("ln" if row.get("side")=="ln" else "rice") if row.get("kind")=="course" else row.get("skillset")
        if category in evidence:evidence[category].append(("mania_hub",row))
    output={}
    for c in CATEGORIES:
        raw=(calc.get(c) or {}).get("raw_dan")
        candidates=[(scope,row) for scope,row in evidence[c] if type(row.get("course_raw_dan")) in (int,float)
                    and math.isfinite(row["course_raw_dan"])]
        winner=max(candidates,key=lambda x:(x[1]["course_raw_dan"],x[1]["accuracy"],x[0],x[1]["score_key"]),default=None)
        accredited=winner[1]["course_raw_dan"] if winner else None
        final=max((x for x in (raw,accredited) if x is not None),default=None)
        output[c]={"calculated_raw":raw,"verified_clear_raw":accredited,"final_raw":final,
                   "final_label":label(final,"ln" if c=="ln" else "rc") if final is not None else None,
                   "final_source":("calculated" if raw is not None and final==raw else winner[0] if winner else None),
                   "best_clear":None if winner is None else {"scope":winner[0],"score_key":winner[1]["score_key"],
                     "reference_id":winner[1].get("reference_id",winner[1].get("beatmap_id")),
                     "accuracy":winner[1]["accuracy"],"raw_dan":accredited}}
    return output

def make_view(report,aggregation,reform=None,registry=None):
    return {"schema":"last-published-profile-v1","published_at":datetime.now(timezone.utc).isoformat(),
            "profile_sha256":report["incremental"]["profile_sha256"],
            "summary":aggregation["summary"],"calculated_ratings":aggregation["ratings"],
            "final_ratings":compose(aggregation["ratings"],reform,registry),
            "reform_evaluated":reform is not None,"mania_hub_evaluated":registry is not None,
            "ordinary_ratings_modified":False,"history_modified":False}

def read_view(index,profile):
    p=Path(index).resolve(strict=True)
    with closing(sqlite3.connect(p.as_uri()+"?mode=ro",uri=True)) as db:
        if db.execute("PRAGMA application_id").fetchone()[0]!=APP_ID or db.execute("PRAGMA user_version").fetchone()[0]!=VERSION:
            raise ValueError("not a Tracker inventory")
        row=db.execute("SELECT payload FROM artifacts WHERE kind='profile_view' AND key=?",
                      (str(canonical_path(profile,strict=False)),)).fetchone()
        if row is None:raise ValueError("no published view for profile")
        data=json.loads(row[0])
        if data.get("schema")!="last-published-profile-v1":raise ValueError("unsupported stored view")
        return dict(data, freshness="last_published_not_revalidated")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--index",type=Path,required=True);p.add_argument("--profile",type=Path,required=True)
    a=p.parse_args();print(json.dumps(read_view(a.index,a.profile),indent=2,ensure_ascii=False))

if __name__=="__main__":main()
