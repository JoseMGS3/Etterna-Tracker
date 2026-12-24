"""Additional read-only evidence; no eligibility or historical judgments inferred."""
from collections import defaultdict
import math

from tracker.dan import chart_source, synthetic_osu


def cut_source(source, od):
    """Cut the same original object lines as upstream; keep their clock."""
    kind, text, points, notes=source
    if kind!="original_osu":
        text=synthetic_osu(notes,points,od)
    lines=text.splitlines()
    start=next((i for i,line in enumerate(lines) if line.strip()=="[HitObjects]"),None)
    if start is None or not notes:
        raise ValueError("no section objects")
    objects=[]
    for line in lines[start+1:]:
        if not line.strip():
            continue
        parts=line.split(",")
        try:
            time=float(parts[2])
        except (ValueError,IndexError):
            continue
        if not math.isfinite(time):
            continue
        try:
            hold=bool(int(parts[3])&128)
        except (ValueError,IndexError):
            raise ValueError("unsupported section object type")
        objects.append((line,time,hold))
    if sorted((h,t is not None) for _,h,t in notes)!=sorted((h,a) for _,h,a in objects):
        raise ValueError("section object inventory differs")
    first=min(h for _,h,_ in objects)
    def window(h):return math.floor((h-first)/10000)
    counts=defaultdict(lambda:[0,0])
    for _,h,hold in objects:
        n=counts[window(h)]
        n[0]+=1
        n[1]+=hold
    kept={w for w,(n,h) in counts.items() if n>=8 and h/n>=.45}
    cut=[line for line,h,_ in objects if window(h) in kept]
    selected=[n for n in notes if window(n[1]) in kept]
    return ("original_osu","\n".join(lines[:start+1]+cut)+"\n",None,selected)


def inspect_ln_cut(chart, engine, od, expected):
    source=cut_source(chart_source(chart),od)
    if len(source[3])!=expected["kept_notes"]:
        raise ValueError("section cut count differs")
    if len(source[3])<100:
        return {"status":"too_few_notes"}
    result=engine.estimate(source,od,1.)
    ln=result.get("ln") or {}
    parsed=(result.get("tile_base") or {}).get("classification") or {}
    return {"status":"classified_cut_diagnostic","od":od,
            "category":result.get("category"),"ln_ratio":parsed.get("lnRatio"),
            "effective_ln_ratio":parsed.get("lnEffectiveRatio"),
            "ln":{k:ln.get(k) for k in ("raw_dan","raw","source","boundary")},
            "credit_eligible":False}
