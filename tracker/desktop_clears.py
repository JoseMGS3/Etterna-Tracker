"""Read-only presentation of the published independent course audits."""
from collections import defaultdict
import json
import math
from .reform_credentials import unify, LEVELS, SKILLS, CLEAR, NEAR
from .verified_clears import CATALOG, REGISTERED, credit, local_practice_status, LOCAL_PRACTICE_SCOPES
from .player_dan import label

CATEGORIES=("rice","ln",*SKILLS)
LN_LEVELS=tuple(str(i) for i in range(1,18))

def level_order(cat,level):
    return (LN_LEVELS if cat=="ln" else LEVELS).index(level)

def finite(v):
    return v if type(v) in (float,int) and math.isfinite(v) else None

def category(row):
    if row.get("kind")=="course":
        return "ln" if row.get("side")=="ln" else "rice"
    if row.get("kind")=="practice" and row.get("skillset") in SKILLS:
        return row["skillset"]
    return None

def course_level(row):
    level=row.get("registered_level",row.get("level"))
    return level if level in (LN_LEVELS if category(row)=="ln" else LEVELS) else None

def attempt(row,scope,plays):
    key=row.get("score_key")
    p=plays.get(key,{})
    status=row.get("status")
    return {"score_key":key,"score_available":key in plays,"reference_id":str(row.get("reference_id",row.get("beatmap_id",""))),
            "name":row.get("course_name") or p.get("title") or row.get("song"),
            "title":p.get("title"),"date_time":p.get("date_time"),"art_id":p.get("art_id") or p.get("library_id"),
            "version":row.get("archive_version"),"status":status,"accuracy":finite(row.get("accuracy")),
            "bar":finite(row.get("bar")),"credit":finite(row.get("course_raw_dan")),"rate":finite(row.get("played_rate")),
            "required_rate":finite(row.get("required_rate")),"relative_rate":finite(row.get("relative_rate")),
            "reference_od":finite(row.get("reference_od")),"reference_hp":finite(row.get("reference_hp")),
            "ordinary_od":finite(row.get("ordinary_od")),"currency":row.get("currency") or ("stable" if scope=="reform" else None),
            "scope":row.get("credential_scope") or ("local_reform_archive" if scope=="reform" else None),
            "relation":row.get("identity_relation") or row.get("relationship"),
            "registration":row.get("registration"),"reason":row.get("reason"),
            "registry_verified":scope=="registry" and status=="verified_clear" and row.get("verified_registry_credential") is True}

def registry_valid(row):
    # Display credit only if the same evidence conditions remain true.
    if row.get("ordinary_simulation_reproduced") is not True or row.get("player_dan_credit") is not None:
        return False
    if row.get("credential_scope") in LOCAL_PRACTICE_SCOPES:
        expected=local_practice_status(row)
        return expected is not None and expected==row.get("status")
    if row.get("status") not in ("verified_clear","near_clear","candidate_clear","candidate_near_clear"):
        return False
    acc=finite(row.get("accuracy"))
    try:
        expected=credit({"side":row["side"],"kind":row["kind"],"level":row["registered_level"]},acc)
    except (ValueError,TypeError,KeyError,ArithmeticError):
        return False
    if expected is None or any(expected[k]!=row.get(k) for k in ("bar","course_raw_dan","currency")):return False
    candidate=row.get("credential_scope") in ("unconfirmed_catalog_candidate","local_reform_rate_candidate") or row.get("registration") not in REGISTERED
    status=expected["status"]
    if candidate:status="candidate_clear" if status=="verified_clear" else "candidate_near_clear"
    return row["status"]==status and (row.get("verified_registry_credential") is True)==(status=="verified_clear")

def sort_key(row):
    priority={CLEAR:0,"verified_clear":0,"local_practice_clear":0,NEAR:1,"near_clear":1,"local_practice_near_clear":1,"candidate_clear":2,"candidate_near_clear":3,
              "pending":4,"awaiting_rejudge":4,"below_credit_window":5,"below_required_rate":5,
              "timing_diagnostic_only":5,"OD_HP_mismatch":5,"historical_reference_only":5}
    return (priority.get(row.get("status"),6),-(row.get("credit") or 0),-(row.get("accuracy") or 0),
            row.get("score_key") or "",row.get("reference_id") or "")

def groups_view(groups):
    out=[]
    for (cat,level),g in sorted(groups.items(),key=lambda kv:(CATEGORIES.index(kv[0][0]),level_order(*kv[0]))):
        rows=sorted(g["attempts"],key=sort_key)
        status=rows[0]["status"] if rows else "no_evidence"
        out.append({"category":cat,"level":level,"status":status,"attempts":rows,
                    "references":sorted(g["references"].values(),key=lambda r:r["id"]),
                    "best":rows[0] if rows else None})
    return out

def bucket(groups,cat,level):
    return groups.setdefault((cat,level),{"attempts":[],"references":{}})

def ref_view(row,ref,scope,loaded=None):
    return {"id":str(ref),"name":row.get("name") or row.get("course_name") or row.get("archive_path") or str(ref),
            "version":row.get("archive_version"),"registration":row.get("registration"),
            "loaded":loaded,"reference_od":finite(row.get("reference_od"))}

def reform_view(audit,plays):
    groups={};issues=[]
    if audit is None:
        return {"evaluated":False,"catalog_complete":False,"groups":[],"pending":[],"issues":[],"headline":{}}
    attempts=audit.get("local_attempts",[])
    unified=unify(attempts)
    known={(r["score_key"],r["reference_id"]) for r in attempts}
    for row in attempts:
        cat=category(row);level=course_level(row)
        if cat not in CATEGORIES or level is None:continue
        g=bucket(groups,cat,level)
        ref=str(row["reference_id"])
        g["references"][ref]=ref_view(row,ref,"reform",True)
        g["attempts"].append(attempt(row,"reform",plays))
    pending=audit.get("pending",[])
    reasons={(r.get("score_key"),r.get("reference_id")):r.get("reason") for r in pending}
    # Only actual matched references; the full historical archive catalog is
    # not embedded in the published report. Never invent missing V1/V2 tiers.
    for match in audit.get("matches",[]):
        cat=category(match);level=course_level(match)
        if cat not in CATEGORIES or level is None or match.get("archive_version") not in ("V1","V2"):continue
        g=bucket(groups,cat,level);ref=str(match["reference_id"])
        g["references"].setdefault(ref,ref_view(match,ref,"reform",True))
        for s in match.get("scores",[]):
            pair=(s.get("score_key"),match["reference_id"])
            if pair in known:continue
            row=dict(match,**s)
            row["reason"]=reasons.get(pair)
            g["attempts"].append(attempt(row,"reform",plays))
    # Reuse canonical grouping verdicts; independent noncredit matches cannot
    # replace a qualifying clear or near clear.
    result=groups_view(groups)
    for group in result:
        canon=next((c for c in unified["credentials"] if c["category"]==group["category"] and c["level"]==group["level"]),None)
        if canon:
            group["status"]=canon["status"]
            group["best"]=attempt(canon["best_attempt"],"reform",plays)
            group["versions"]=canon["versions"];group["clear_versions"]=canon["clear_versions"]
    return {"evaluated":True,"catalog_complete":False,"groups":result,
            "pending":[attempt(r|{"status":"pending"},"reform",plays) for r in pending],
            "issues":issues,"headline":{k:{"highest_clear":v["highest_clear"]["level"] if v["highest_clear"] else None,
                        "higher_near_clear":v["higher_near_clear"]["level"] if v["higher_near_clear"] else None} for k,v in unified["headline"].items()},
            "unique_clear_scores":unified["unique_clear_scores"],"clear_credentials":unified["clear_credentials"]}

def registry_view(audit,plays):
    catalog=json.loads(CATALOG.read_text(encoding="utf-8"))
    groups={};issues=[]
    a=audit or {}
    loaded={str(r["beatmap_id"]):r for r in a.get("reference_catalog",[]) if "beatmap_id" in r}
    known={str(r["beatmap_id"]):r for r in catalog["entries"]}
    known.update(loaded)
    for ref,row in known.items():
        cat=category(row);level=course_level(row)
        if cat not in CATEGORIES or level is None:continue
        g=bucket(groups,cat,level)
        g["references"][ref]=ref_view(row,ref,"registry",ref in loaded)
    for row in a.get("all_qualifying_attempts",[]):
        cat=category(row);level=course_level(row);ref=str(row.get("beatmap_id",""))
        if cat not in CATEGORIES or level is None or not registry_valid(row):
            issues.append("Unpublishable registry evidence: "+ref)
            continue
        g=bucket(groups,cat,level)
        g["references"][ref]=ref_view(known.get(ref,row),ref,"registry",True)
        g["attempts"].append(attempt(row,"registry",plays))
    pending=[]
    for row in a.get("pending",[]):
        item=attempt(dict(row,status="pending"),"registry",plays)
        pending.append(item)
        refs=[row.get("beatmap_id")] if row.get("beatmap_id") is not None else row.get("beatmap_ids",[])
        for ref in refs:
            ref=str(ref);entry=known.get(ref)
            if entry:
                cat=category(entry);level=course_level(entry)
                if cat in CATEGORIES and level is not None:
                    bucket(groups,cat,level)["attempts"].append(dict(item,reference_id=ref))
    result=groups_view(groups)
    headline={}
    for cat in CATEGORIES:
        passed=[g for g in result if g["category"]==cat and g["status"] in ("verified_clear","local_practice_clear")]
        near=[g for g in result if g["category"]==cat and g["status"] in ("near_clear","local_practice_near_clear")]
        highest=max(passed,key=lambda g:level_order(cat,g["level"]),default=None)
        higher=max((g for g in near if highest is None or level_order(cat,g["level"])>level_order(cat,highest["level"])),key=lambda g:level_order(cat,g["level"]),default=None)
        headline[cat]={"highest_clear":highest["level"] if highest else None,"higher_near_clear":higher["level"] if higher else None}
    errors=a.get("reference_errors") or {}
    return {"evaluated":audit is not None and a.get("status")!="reference_data_unavailable",
            "catalog_complete":False,"groups":result,"pending":pending,"headline":headline,
            "issues":issues+[str(k)+": "+str(v) for k,v in errors.items()],
            "clear_credentials":sum(g["status"] in ("verified_clear","local_practice_clear") for g in result),
            "unique_clear_scores":len({r["score_key"] for g in result for r in g["attempts"] if r["registry_verified"] or r["status"]=="local_practice_clear"})}

def clears_view(report,rows,final,published_at):
    plays={p["score_key"]:p for p in rows}
    return {"reform":reform_view(report.get("reform_audit"),plays),
            "registry":registry_view(report.get("mania_hub_audit"),plays),
            "final":final,"published_at":published_at}
