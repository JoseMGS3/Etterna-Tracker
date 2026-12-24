"""Validate R41 diagnostics against a prior publication in an isolated rebuild.

Only expected presentation changes and pending-to-diagnostic transitions may
differ; historical Dan, candidate credits, and Etterna rating must be intact.
"""
import argparse
from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path

from scripts.desktop_audit import audit
from scripts.desktop_reproduce import reproduce
from tracker.desktop_api import readonly
from tracker.desktop_runtime import atomic_json

PROFILE_FIELDS=("profile_sha256","native_root","native_profile","ratings",
                "calculated_ratings","final_ratings","selected_scores","plays",
                "library_count","metadata_coverage")
SCORE_FIELDS=("chart_key","title","artist","charter","difficulty","pack","date_time",
              "rate","wife","wife_original","judge_scale","wife_grade","msd","msds",
              "ssr","ssrs","ssr_calc_version","dominant","rc","ln","dan",
              "dan_sides","dan_tiles","dan_labels","selected_sides","dan_detail",
              "judgments","side_judgments","accuracy_v1","accuracy_v2","native_judgments",
              "grade","modifiers","library_id","art_id","max_combo","played_seconds",
              "raw_dan","od","category","note_count","holds")
TABLES=("library","skill_scores","play_charts")
META=("progression","clears","contribution_inputs")


def read_plays(db):
    with readonly(db,check=True) as con:
        con.execute("BEGIN")
        profile=json.loads(con.execute("SELECT value FROM meta WHERE key='profile'").fetchone()[0])
        rows={}
        for row in con.execute("SELECT * FROM plays"):
            p=json.loads(row["payload"])
            # Validate ranking columns as well as the display model.
            for name in ("chart_key","rate","rc","ln","dan","status"):
                if p.get(name)!=row[name]:
                    raise ValueError(f"{row['score_key']}: {name} differs from ranking column")
            sides=set(p.get("dan_sides") or [])
            if (bool(row["has_rc"])!=("rc" in sides) or bool(row["has_ln"])!=("ln" in sides)
                    or bool(row["unrated"])!= (not sides)):
                raise ValueError(f"{row['score_key']}: ranking side flags differ")
            rows[row["score_key"]]=p
    return profile,rows


def credited(p):
    return bool(p.get("dan_sides") or p.get("selected_sides")
                or any(p.get(k) is not None for k in ("rc","ln","dan")))


def compare_publications(before,after,old,new):
    """Return bounded regression evidence, preserving exact numeric values."""
    base,old_rows=old
    candidate,new_rows=new
    issues=[]
    if before["issues"] or after["issues"]:
        issues.append("Database integrity audit failed")
    if not base.get("profile_sha256") or base.get("profile_sha256")!=candidate.get("profile_sha256"):
        return {"passed":False,"comparable":False,"issues":issues+["Different or missing native profile SHA256"]}
    if not base.get("published_at") or not candidate.get("published_at") or base["published_at"]==candidate["published_at"]:
        issues.append("Distinct candidate publication required")
    for field in PROFILE_FIELDS:
        if field not in base or field not in candidate or base[field]!=candidate[field]:
            issues.append("Profile changed or absent: "+field)
    for key in TABLES:
        if key not in before["tables"] or before["tables"].get(key)!=after["tables"].get(key):
            issues.append("Table changed or absent: "+key)
    for key in META:
        if key not in before["meta"] or before["meta"].get(key)!=after["meta"].get(key):
            issues.append("Historical or credential data changed: "+key)
    if set(old_rows)!=set(new_rows):
        issues.append("Score identity inventory changed")
    details=[]
    field_counts=Counter()
    transitions=Counter()
    diagnostics=Counter()
    for key in sorted(old_rows.keys() & new_rows.keys()):
        a,b=old_rows[key],new_rows[key]
        changes=[name for name in SCORE_FIELDS if a.get(name)!=b.get(name)]
        transition=a["status"]+" -> "+b["status"]
        if a["status"]!=b["status"]:
            transitions[transition]+=1
            if not (a["status"]=="pending" and b["status"]=="diagnostic_simulated"
                    and not credited(a) and not credited(b)):
                changes.append("status")
        # A new diagnostic may gain a display only. Never permit verified
        # simulations to change their counts, mode or reference OD.
        a_display=a.get("display_simulations") or {}
        b_display=b.get("display_simulations") or {}
        if a["status"]=="simulated":
            if a_display!=b_display:
                changes.append("display_simulations")
            for name in ("variant_key","geometry_policy","geometry_transform","cached_osu_source_rows"):
                if a.get(name)!=b.get(name):
                    changes.append(name)
        if b["status"]!="simulated" and any(v.get("scope")=="verified"
                for v in b_display.values()):
            changes.append("verified_scope")
        if b["status"] in ("pending","diagnostic_simulated") and credited(b):
            changes.append("diagnostic_credit")
        if any("Fixed recorded tap estimate:" in v for v in b.get("simulation_reasons") or []):
            diagnostics["fixed_tap_estimates"]+=1
            if b["status"]!="pending" or credited(b):
                changes.append("recorded_estimate_published_as_credit")
        if a.get("simulation_reasons")!=b.get("simulation_reasons"):
            diagnostics["reason_changes"]+=1
        if changes:
            field_counts.update(set(changes))
            if len(details)<12:
                details.append({"score_key":key,"title":b.get("title"),"fields":sorted(set(changes))})
    return {"passed":not issues and not field_counts,"comparable":True,
            "issues":issues,"score_count":len(new_rows),"regression_fields":dict(field_counts),
            "examples":details,"status_transitions":dict(transitions),"diagnostics":dict(diagnostics)}


def validate(db,out):
    # Reuse independent replay validation with new inventory/state/desktop
    # files. Its strict whole-payload hash comparison is reported separately.
    before=audit(db)
    original=read_plays(db)
    result=reproduce(db,out)
    after_path=Path(result["new_db"])
    after=audit(after_path)
    current=audit(db)
    comparison=compare_publications(before,after,original,read_plays(after_path))
    unchanged=bool(result["original_unchanged"] and current==before)
    independent=bool(result["scores_reused"]==0 and not result["issues"])
    comparison.update(original_unchanged=unchanged,independent_replay=independent,
                      output_dir=str(out),exact_payload_match=result["comparison"].get("identical",False))
    comparison["passed"]=bool(comparison["passed"] and unchanged and independent)
    atomic_json(Path(out)/"r42-validation.json",comparison)
    return comparison


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    default=Path(os.environ.get("LOCALAPPDATA",Path.home()))/"Etterna-Tracker"
    parser.add_argument("--db",type=Path,default=default/"dev-r40-recovered"/"desktop-ui.db")
    parser.add_argument("--output-dir",type=Path,default=None)
    args=parser.parse_args()
    db=args.db.resolve(strict=True)
    out=(args.output_dir or db.parent.parent/("r42-validation-"+datetime.now().strftime("%Y%m%d-%H%M%S-%f"))).resolve()
    result=validate(db,out)
    print(json.dumps(result,indent=2,ensure_ascii=True))
    return 0 if result["passed"] else 1


if __name__=="__main__":
    raise SystemExit(main())
