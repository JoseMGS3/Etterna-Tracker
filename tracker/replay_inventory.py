"""Source-independent recorded judgment evidence, not a map simulation."""
from collections import Counter, defaultdict
import hashlib
import math
from .replay_events import inspect_timeline
from .replay_historical_timing import read_score_v2


def audit_inventory(timeline, v2_text):
    """Check every recorded tap/hold head, X and H against InputData.

    Other typed V2 records (e.g. mines) are counted separately; this
    policy does not certify their ownership or map completeness.
    """
    heads={}
    drops=Counter()
    others=Counter()
    for line_number,line in enumerate(v2_text.splitlines(),1):
        a=line.split()
        if a and a[0]=="H":
            if len(a) not in (3,4):
                raise ValueError("invalid recorded H")
            drops[int(a[2]),int(a[1]),int(a[3]) if len(a)==4 else 0]+=1
            continue
        if len(a) not in (3,4):
            raise ValueError("invalid recorded V2 record")
        r,o,c=int(a[0]),float(a[1]),int(a[2])
        typ=int(a[3]) if len(a)==4 else 1
        if r<0 or not 0<=c<4 or not math.isfinite(o):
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
    diag=inspect_timeline(timeline,4)
    if diag["outside_columns"] or diag["outside_marker_columns"]:
        raise ValueError("recorded V2 unsupported columns")
    evidence={"policy":"source_independent_v2_inventory_v1",
        "chart_key":timeline.header.chart_key,"score_key":timeline.header.score_key,
        "v2_sha256":hashlib.sha256(v2_text.encode("utf-8")).hexdigest(),
        "recorded_heads":len(heads),"recorded_hits":len(heads)-len(expected),
        "recorded_misses":len(expected),"recorded_hold_heads":sum(t==2 for o,t in heads.values()),
        "recorded_hold_drops":sum(drops.values()),"other_typed_records":dict(others),
        "input_diagnostic":diag,"complete_chart_verified":False,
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
    evidence,_=audit_inventory(timeline,read_score_v2(root,timeline))
    result["recorded_inventory"]=evidence
    result["credit_eligible"]=False
