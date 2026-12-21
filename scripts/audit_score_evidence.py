"""Inspect saved backend evidence for one score without recalculating or writing anything."""
import argparse
import json
from pathlib import Path

from tracker.desktop_runtime import config_path,published

def audit(db, key, limit=12):
    db=Path(db).resolve(strict=True)
    config=json.loads(config_path(db).read_text(encoding="utf-8"))
    path=Path(config["last_report"])
    report=json.loads(path.read_text(encoding="utf-8"))
    pub=published(db)
    if not pub or report.get("incremental",{}).get("profile_sha256")!=pub.get("profile_sha256"):
        raise ValueError("Last backend report does not match the published score snapshot")
    score=report.get("scores",{}).get(key)
    if not isinstance(score,dict):raise ValueError("ScoreKey absent from published backend report")
    fields=("song","chart_key","rate","status","reason","date_time","chart_category","od",
            "variant_key","note_count","source_holds","source_rolls",
            "early_hold_miss_failure","native_row_offset_failure","input_edge_recovery_failure",
            "input_sequence_diagnostic_unavailable","recorded_v2_failure","recorded_v2_tap_estimate_unavailable")
    out={k:score.get(k) for k in fields if k in score}
    out["score_key"]=key
    markers=score.get("hold_marker_associations") or []
    if markers:
        unresolved=[m for m in markers if m.get("policy") in ("unresolved","ambiguous_global_assignment","no_unique_global_assignment")]
        out["hold_marker_counts"]={"records":len(markers),"unresolved":len(unresolved)}
        # On an early failure, previously queued records can also be marked
        # unresolved. The most recent record is therefore important evidence.
        out["hold_marker_examples"]=(unresolved or markers)[-limit:] if limit else []
    for k in ("input_anomaly_details","input_sequence_diagnostic","recorded_v2_evidence"):
        v=score.get(k)
        if isinstance(v,dict):
            out[k]={a:b for a,b in v.items() if isinstance(b,(str,int,float,bool)) or b is None}
            out[k]["nested_fields"]=[a for a,b in v.items() if isinstance(b,(dict,list))]
        elif isinstance(v,list):
            out[k]={"count":len(v),"examples":v[:limit]}
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True)
    p.add_argument("--score-key",required=True)
    p.add_argument("--examples",type=int,default=12)
    a=p.parse_args()
    if a.examples<0:p.error("examples must be nonnegative")
    print(json.dumps(audit(a.db,a.score_key,a.examples),indent=2,ensure_ascii=True))
if __name__=="__main__":main()
