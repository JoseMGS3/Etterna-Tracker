"""Inspect saved backend evidence for one score without recalculating or writing anything."""
import argparse
import json
from pathlib import Path

from tracker.desktop_runtime import config_path,published

def audit(db, key, limit=12, *, simulation_display=False):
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
            "early_hold_miss_failure","native_row_offset_failure","input_order_recovery_failure","input_edge_recovery_failure",
            "input_sequence_diagnostic_unavailable","recorded_v2_failure","recorded_v2_tap_estimate_unavailable")
    out={k:score.get(k) for k in fields if k in score}
    out["score_key"]=key
    if simulation_display:
        from tracker.desktop_api import dispatch,display_simulations
        from tracker.player_dan import select_trial,validate_trial
        play=dispatch(db,"score",{"score_key":key})
        out["published_display"]={k:play.get(k) for k in (
            "status","category","od","side_judgments","display_simulations","simulation_reasons","rc","ln")}
        out["published_display"]["has_r40_fields"]="display_simulations" in play
        trial=score
        verified=False
        try:
            trial=select_trial(score);validate_trial(trial);verified=True
        except (ValueError,TypeError,KeyError,ArithmeticError) as exc:
            out["display_trial_validation_failure"]=str(exc)
        out["base_simulation"]=(trial.get("simulation") or {})
        out["base_simulation"]={k:out["base_simulation"].get(k) for k in (
            "status","version","upstream_revision","accuracy_mode","chart_category","rate","od","counts",
            "total_judgments","accuracy_percent","accuracy_v1_percent","accuracy_v2_percent")}
        errors=[]
        out["current_display_check"]=display_simulations(trial,{},verified=verified,diagnostics=errors)
        out["display_check_errors"]=errors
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

def nearby_holds(geometry,timeline,marker,heads,limit=6):
    """Describe source spans, without assigning the marker to any of them."""
    from collections import Counter
    col,row,subtype=marker.column,marker.row,marker.note_subtype
    spans=geometry.holds if subtype==0 else geometry.rolls if subtype==1 else {}
    candidates=[(head,tail) for (lane,head),tail in spans.items() if lane==col]
    candidates.sort(key=lambda ht:(max(ht[0]-row,row-ht[1],0),abs(row-ht[1]),ht[0]))
    misses=Counter((m.column,m.row,m.note_subtype) for m in timeline.markers if m.kind=="miss" and m.note_type==2)
    clock=geometry.row_clock
    marker_time=clock.seconds(row/48) if clock is not None else None
    output=[]
    for head,tail in candidates[:limit]:
        hit=heads.get((col,head))
        offsets=[round(e.nearest_offset_seconds*1000,4) for e in timeline.events
                 if e.column==col and e.nearest_row==head and e.is_press]
        elapsed=(marker_time-clock.seconds(tail/48))*1000/timeline.header.rate if marker_time is not None else None
        output.append({"head_row":head,"tail_row":tail,"marker_minus_tail_rows":row-tail,
            "marker_minus_tail_real_ms":round(elapsed,6) if elapsed is not None else None,
            "marker_inside_span":head<=row<=tail,"input_head_miss_count":misses[col,head,subtype],
            "v2_head_offset_ms":round(hit[0]*1000,4) if hit and hit[0]!=1. else None,
            "v2_head_missed":hit[0]==1. if hit else None,
            "input_head_press_offsets_ms":offsets[:12]})
    return output

def hold_context(db, evidence, limit=6):
    from dataclasses import asdict
    from types import SimpleNamespace
    from tracker.__main__ import replay_paths
    from tracker.charts import build_index,normalize
    from tracker.chart_variant import variant_key
    from tracker.replay_events import load_input_timeline,inspect_timeline,inspect_same_lane_order
    from tracker.replay_historical_timing import read_score_v2,verify_v2_inventory
    from tracker.replay_inventory import audit_inventory
    from tracker.replay_geometry import full_geometry
    from tracker.replay_clock import clock_residuals
    from tracker.replay_hold_association import associate_hold_markers

    pub=published(db)
    root=Path(pub["native_root"]).resolve(strict=True)
    key=evidence["score_key"]
    paths=replay_paths(root,key)
    path=paths.get("InputDataCompressed") or paths.get("InputData")
    if not path:raise ValueError("InputData not available")
    timeline=load_input_timeline(path,SimpleNamespace(score_key=key,chart_key=evidence["chart_key"],rate=evidence["rate"]),compressed=bool(paths.get("InputDataCompressed")))
    v2_text=None;heads={};v2_info={}
    try:
        v2_text=read_score_v2(root,timeline)
        proof,heads=audit_inventory(timeline,v2_text)
        v2_info={"readable":True,"inventory_matches_input":True,
                 "recorded_heads":proof["recorded_heads"],"recorded_hold_drops":proof["recorded_hold_drops"]}
    except (OSError,ValueError,TypeError,KeyError) as e:
        v2_info={"inventory_matches_input":False,"reason":str(e)}
    records=evidence.get("hold_marker_examples") or []
    wanted={(x["column"],x["row"],x["subtype"]) for x in records}
    markers=[m for m in timeline.markers if m.kind=="hold_drop" and (m.column,m.row,m.note_subtype) in wanted]
    if not markers:raise ValueError("Reported hold marker no longer matches InputData")
    out={"note":"Current local chart candidates, not proof of historical source; no hold ownership inferred.",
         "input_sequence":inspect_timeline(timeline,4),"same_lane_order":inspect_same_lane_order(timeline,max_examples=6),"v2":v2_info,"marker_count":len(markers),"sources":[]}
    entries=build_index(root).get(evidence["chart_key"],[])
    seen=set()
    for entry in entries:
        item={}
        try:
            chart=normalize(entry)
            ident=variant_key(chart["file_sha256"],chart["chart_index"])
            if ident in seen:continue
            seen.add(ident)
            if evidence.get("variant_key") and ident!=evidence["variant_key"]:continue
            item={"variant_key":ident,"format":chart["format"],"chart_index":chart["chart_index"]}
            geometry=full_geometry(chart)
            item["hold_count"]=len(geometry.holds)
            item["roll_count"]=len(geometry.rolls)
            item["markers"]=[]
            for marker in markers[:limit]:
                nearby=nearby_holds(geometry,timeline,marker,heads,limit)
                timing=geometry.row_clock.seconds(marker.row/48) if geometry.row_clock is not None else None
                events=[e for e in timeline.events if e.column==marker.column and
                        ((timing is not None and abs(e.song_seconds+timeline.header.global_offset*timeline.header.rate-timing)<=.35*timeline.header.rate)
                        or abs(e.nearest_row-marker.row)<=12 and e.nearest_row>=0)]
                item["markers"].append({"column":marker.column,"row":marker.row,"subtype":marker.note_subtype,
                    "marker_chart_seconds":timing,"nearby_holds":nearby,"nearby_input": [asdict(e) for e in events[:24]]})
            try:
                clock=clock_residuals(timeline,geometry.anchors,mine_rows=geometry.mines,lift_rows=geometry.lifts)
                item["clock"]={k:v for k,v in clock.items() if isinstance(v,(int,float,bool,str)) or v is None}
            except (ValueError,TypeError,KeyError,ArithmeticError) as e:item["clock_error"]=str(e)
            if v2_text is not None:
                try:
                    proof=verify_v2_inventory(timeline,geometry,v2_text,allow_early_hold_overlap=True,
                        allow_unhit_mines=chart["format"]=="sm" and bool(geometry.mines))
                    item["complete_v2_inventory"]={"matches":True,"press_miss_overlap":proof.get("press_miss_overlap",[])[:12]}
                except (ValueError,OSError,TypeError,KeyError,ArithmeticError) as e:item["complete_v2_inventory"]={"matches":False,"reason":str(e)}
            try:
                associate_hold_markers(timeline,geometry)
                item["ordinary_association"]="passed"
            except ValueError as e:item["ordinary_association"]=str(e)
        except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as e:item["error"]=str(e)
        out["sources"].append(item)
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True)
    p.add_argument("--score-key",required=True)
    p.add_argument("--examples",type=int,default=12)
    p.add_argument("--hold-context",action="store_true",help="Inspect nearby current chart holds and native inputs for the saved marker")
    p.add_argument("--simulation-display",action="store_true",help="Compare saved base simulation against the published display; read-only")
    a=p.parse_args()
    if a.examples<0:p.error("examples must be nonnegative")
    result=audit(a.db,a.score_key,a.examples,simulation_display=a.simulation_display)
    if a.hold_context:result["hold_context"]=hold_context(a.db,result)
    print(json.dumps(result,indent=2,ensure_ascii=True))
if __name__=="__main__":main()
