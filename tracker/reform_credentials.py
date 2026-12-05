"""Version-independent Reform credentials; no player rating effects."""
from collections import defaultdict
import hashlib
import json
import math

LEVELS=tuple(str(i) for i in range(1,11))+("alpha","beta","gamma","delta","epsilon","zeta","eta","theta","iota","kappa")
SKILLS=("jack","tech","speed","stamina")
CLEAR="local_archive_clear"
NEAR="local_archive_near_clear"


def identity(row):
    kind,skill,level=row["kind"],row["skillset"],row["level"]
    if kind=="course" and skill is None: category="rice"
    elif kind=="practice" and skill in SKILLS: category=skill
    else: raise ValueError("unsupported Reform credential category")
    if level not in LEVELS: raise ValueError("unsupported Reform level")
    return category,level


def validate(row):
    if row["archive_version"] not in ("V1","V2") or row["status"] not in (CLEAR,NEAR):
        raise ValueError("non-creditable archive attempt")
    if row.get("player_dan_credit") is not None or row.get("registry_membership_inferred") is not False:
        raise ValueError("local archive attempt cannot modify Dan or infer registry")
    if row.get("ordinary_simulation_reproduced") is not True:
        raise ValueError("ordinary simulation not reproduced")
    for k in ("accuracy","bar","course_raw_dan","played_rate","required_rate"):
        v=row[k]
        if type(v) not in (int,float) or not math.isfinite(v): raise ValueError("nonfinite credential field")
    if row["bar"]!=.96 or not 0<=row["accuracy"]<=1 or (row["accuracy"]+1e-9>=row["bar"])!=(row["status"]==CLEAR):
        raise ValueError("credential threshold mismatch")
    if row["played_rate"]+1e-9<row["required_rate"] or row["required_rate"]<=0:
        raise ValueError("rate below reference")
    if not all(isinstance(row[k],str) and row[k] for k in ("score_key","reference_id")):
        raise ValueError("missing score/reference identity")
    return identity(row)


def best_key(row):
    # Pass always wins over near at the same tier. For same status choose
    # upstream numeric course credit, then accuracy, then stable IDs.
    return (row["status"]!=CLEAR,-row["course_raw_dan"],-row["accuracy"],
            row["score_key"],row["reference_id"])


def unify(attempts):
    """One credential per category/level across V1/V2.

    Preserve every evidence row (including alternate version/difficulty)
    in the caller's local_attempts. A score is counted once globally and
    once in each legitimately distinct category/level, never once/version.
    """
    groups=defaultdict(list);seen=set()
    for row in attempts:
        key=validate(row)
        pair=(row["score_key"],row["reference_id"])
        if pair in seen: raise ValueError("duplicate score/reference evidence")
        seen.add(pair);groups[key].append(row)
    credentials=[]
    for (category,level),rows in sorted(groups.items(),key=lambda kv:(kv[0][0],LEVELS.index(kv[0][1]))):
        best=min(rows,key=best_key)
        credentials.append({"category":category,"level":level,"status":best["status"],
            "best_attempt":best,"versions":sorted({r["archive_version"] for r in rows}),
            "clear_versions":sorted({r["archive_version"] for r in rows if r["status"]==CLEAR}),
            "unique_scores":len({r["score_key"] for r in rows}),
            "evidence_count":len(rows),
            "evidence":[{"score_key":r["score_key"],"reference_id":r["reference_id"],
                         "version":r["archive_version"],"status":r["status"]}
                        for r in sorted(rows,key=best_key)]})
    headline={}
    for cat in ("rice",*SKILLS):
        rows=[r for r in credentials if r["category"]==cat]
        clears=[r for r in rows if r["status"]==CLEAR]
        highest=max(clears,key=lambda r:LEVELS.index(r["level"]),default=None)
        near=max((r for r in rows if r["status"]==NEAR and
                  (highest is None or LEVELS.index(r["level"])>LEVELS.index(highest["level"]))),
                  key=lambda r:LEVELS.index(r["level"]),default=None)
        headline[cat]={"highest_clear":highest,"higher_near_clear":near}
    return {"schema":"reform-unified-v1","group":"Dan Reform (V1 + V2)",
            "evidence_rows":len(attempts),"unique_scores":len({r["score_key"] for r in attempts}),
            "unique_clear_scores":len({r["score_key"] for r in attempts if r["status"]==CLEAR}),
            "credential_count":len(credentials),
            "clear_credentials":sum(r["status"]==CLEAR for r in credentials),
            "near_only_credentials":sum(r["status"]==NEAR for r in credentials),
            "credentials":credentials,"headline":headline,
            "mania_hub_registry_inferred":False,"player_dan_credit":None}


def evidence_digest(rows):
    return hashlib.sha256(json.dumps(sorted(rows,key=lambda r:(r["score_key"],r["reference_id"])),
           sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode()).hexdigest()


def regression(baseline,current):
    """Require exact old evidence; new qualifying rows may be added."""
    old={(r["score_key"],r["reference_id"]):r for r in baseline}
    new={(r["score_key"],r["reference_id"]):r for r in current}
    if len(old)!=len(baseline) or len(new)!=len(current): raise ValueError("duplicate regression identity")
    missing=sorted(old.keys()-new.keys())
    changed=sorted(k for k in old.keys()&new.keys() if old[k]!=new[k])
    return {"baseline_rows":len(old),"preserved":len(old)-len(missing)-len(changed),
            "missing":missing,"changed":changed,"added":len(new.keys()-old.keys()),
            "baseline_sha256":evidence_digest(baseline),
            "passed":not missing and not changed}
