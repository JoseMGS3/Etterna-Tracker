"""Source-independent recorded judgment evidence, not a map simulation."""
from collections import Counter, defaultdict
import hashlib
import math
from .replay_events import inspect_timeline, inspect_same_lane_order
from .replay_historical_timing import read_score_v2


def audit_inventory(timeline, v2_text, *, key_count=4):
    """Check every recorded tap/hold head, X and H against InputData.

    Other typed V2 records (e.g. mines) are counted separately; this
    policy does not certify their ownership or map completeness.
    """
    if type(key_count) is not int or not 1<=key_count<=32:
        raise ValueError("unsupported inventory key count")
    heads={}
    drops=Counter()
    others=Counter()
    for line_number,line in enumerate(v2_text.splitlines(),1):
        a=line.split()
        if a and a[0]=="H":
            if len(a) not in (3,4):
                raise ValueError("invalid recorded H")
            c,row,subtype=int(a[2]),int(a[1]),int(a[3]) if len(a)==4 else 0
            if not 0<=c<key_count:
                raise ValueError("invalid recorded H reference")
            drops[c,row,subtype]+=1
            continue
        if len(a) not in (3,4):
            raise ValueError("invalid recorded V2 record")
        r,o,c=int(a[0]),float(a[1]),int(a[2])
        typ=int(a[3]) if len(a)==4 else 1
        if r<0 or not 0<=c<key_count or not math.isfinite(o):
            raise ValueError(f"invalid recorded V2 reference: line={line_number}, row={r}, column={c}, type={typ}, offset={o!r}")
        if typ not in (1,2):
            others[typ]+=1
            continue
        k=c,r
        if k in heads:
            raise ValueError("duplicate recorded head")
        heads[k]=(o,typ)
    if not heads:
        raise ValueError("no recorded V2 heads")
    presses=defaultdict(list)
    for e in timeline.events:
        if e.is_press and e.nearest_row>=0 and e.note_type in (1,2):
            presses[e.column,e.nearest_row,e.note_type].append(e.nearest_offset_seconds)
    misses=Counter((m.column,m.row,m.note_type) for m in timeline.markers
                   if m.kind=="miss" and m.note_type in (1,2))
    h=Counter((m.column,m.row,m.note_subtype) for m in timeline.markers
              if m.kind=="hold_drop")
    expected={(c,r,t) for (c,r),(o,t) in heads.items() if o==1}
    if expected!=set(misses) or any(n!=1 for n in misses.values()) or h!=drops:
        raise ValueError("recorded V2 X/H evidence differs")
    for (c,r),(o,t) in heads.items():
        if o!=1 and not any(abs(p-o)<=.000002 for p in presses[c,r,t]):
            raise ValueError("recorded V2 hit offset differs")
    diag=inspect_timeline(timeline,key_count)
    if diag["outside_columns"] or diag["outside_marker_columns"]:
        raise ValueError("recorded V2 unsupported columns")
    evidence={"policy":"source_independent_v2_inventory_v1",
        "chart_key":timeline.header.chart_key,"score_key":timeline.header.score_key,
        "v2_sha256":hashlib.sha256(v2_text.encode("utf-8")).hexdigest(),
        "recorded_heads":len(heads),"recorded_hits":len(heads)-len(expected),
        "recorded_misses":len(expected),"recorded_hold_heads":sum(t==2 for o,t in heads.values()),
        "recorded_hold_drops":sum(drops.values()),"other_typed_records":dict(others),
        "input_diagnostic":diag,"complete_chart_verified":False,
        **({"inventory_key_count":key_count} if key_count!=4 else {}),
        "physical_input_simulated":False,"credit_eligible":False}
    return evidence,heads


def attach_inventory(root,play,result):
    """Keep status and grade unchanged; never derive Dan from counts."""
    from pathlib import Path
    from types import SimpleNamespace
    from .replay_events import load_input_timeline
    path=play["replay_paths"].get("InputDataCompressed")
    compressed=bool(path)
    path=path or play["replay_paths"].get("InputData")
    if not path:
        raise ValueError("InputData unavailable")
    path=Path(path).resolve(strict=True)
    if not path.is_relative_to(Path(root).resolve()/"Save"):
        raise ValueError("input outside Save")
    timeline=load_input_timeline(path,SimpleNamespace(**play),compressed=compressed)
    v2=read_score_v2(root,timeline)
    columns=sorted({e.column for e in timeline.events}|{m.column for m in timeline.markers})
    v2_columns=sorted({int(a[2]) for line in v2.splitlines() if len(a:=line.split()) in (3,4)})
    modes=play.get("non_4k_stepstypes",[])
    known={"dance-solo":6,"dance-double":8,"dance-couple":8,"dance-threepanel":3,
           "pump-single":5,"pump-double":10,"pump-halfdouble":6,"kb7-single":7}
    count=known.get(modes[0]) if len(modes)==1 and play.get("chart_status")=="non_4k" else None
    if modes or any(c<0 or c>=4 for c in columns+v2_columns):
        result["key_count_evidence"]={"chart_status":play.get("chart_status"),
            "cache_stepstypes":modes,"cache_key_count":count,
            "input_columns":columns,"v2_columns":v2_columns,
            "observed_minimum_keys":max(columns+v2_columns,default=-1)+1,
            "outside_4k_scope":play.get("chart_status")=="non_4k"}
    order=inspect_same_lane_order(timeline)
    if order["count"]:
        result["same_lane_order_audit"]=order
    evidence,_=audit_inventory(timeline,v2,key_count=count or 4)
    result["recorded_inventory"]=evidence
    result["credit_eligible"]=False


def non_4k_scope(root,play):
    """Known non-4K cache mode, or corroborated higher lanes in both replay files.
    A known 4K chart with contradictory replay evidence remains an error.
    Do not calculate or audit inventories for excluded modes.
    """
    if play.get("chart_status")=="non_4k":
        return {"policy":"cache_non_4k","cache_stepstypes":play.get("non_4k_stepstypes",[])}
    if play.get("chart_status")!="missing_chart":
        return None
    from pathlib import Path
    from types import SimpleNamespace
    from .replay_events import load_input_timeline
    path=play.get("replay_paths",{}).get("InputDataCompressed")
    compressed=bool(path)
    path=path or play.get("replay_paths",{}).get("InputData")
    if not path:
        return None
    path=Path(path).resolve(strict=True)
    if not path.is_relative_to(Path(root).resolve()/"Save"):
        raise ValueError("input outside Save")
    timeline=load_input_timeline(path,SimpleNamespace(**play),compressed=compressed)
    input_lanes={e.column for e in timeline.events if e.is_press and e.nearest_row>=0}
    if not any(c>=4 for c in input_lanes) or min(input_lanes,default=0)<0:
        return None
    presses=defaultdict(list)
    for e in timeline.events:
        if e.is_press and e.nearest_row>=0 and e.note_type in (1,2) and e.column>=4:
            presses[e.column,e.nearest_row,e.note_type].append(e.nearest_offset_seconds)
    v2_lanes=set()
    confirmed=set()
    for line in read_score_v2(root,timeline).splitlines():
        a=line.split()
        if len(a) in (3,4) and a[0]!="H" and int(a[0])>=0:
            row,offset,lane=int(a[0]),float(a[1]),int(a[2])
            typ=int(a[3]) if len(a)==4 else 1
            v2_lanes.add(lane)
            if (offset!=1.0 and math.isfinite(offset) and any(
                    abs(offset-p)<=.000002 for p in presses.get((lane,row,typ),()))):
                confirmed.add(lane)
    if not confirmed or min(v2_lanes,default=0)<0:
        return None
    return {"policy":"corroborated_non_4k_replay_lanes",
            "input_columns":sorted(input_lanes),"v2_columns":sorted(v2_lanes),
            "corroborated_extra_columns":sorted(confirmed),
            "observed_minimum_keys":max(input_lanes|v2_lanes)+1}
