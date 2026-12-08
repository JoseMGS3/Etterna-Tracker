"""6O.5: native player-rating candidate from a read-only live score snapshot.

Exact source: ScoreManager.cpp SetTopScores, SortTopSSRPtrs,
MinaCalcHelpers.h aggregate_skill at Etterna 0.75.1. No desktop writes.
"""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path

if __package__:
    from .native_mina_export import SKILLS,load_manifest,parse_export,digest,write_new,f32
    from .native_mina_normalizer import add,sub,mul,div
else:
    from native_mina_export import SKILLS,load_manifest,parse_export,digest,write_new,f32
    from native_mina_normalizer import add,sub,mul,div

AXES=SKILLS[1:]
TOLERANCE=1e-5

def rate_key(rate):
    return math.floor(mul(f32(rate),10000.)+.5)

def aggregate_skill(values):
    """Float32 search variables; double erfc, pow and summation.
    Preserve the source's empty-vector behavior (no special zero shortcut).
    """
    values=sorted(f32(v) for v in values)
    if any(not 0<=v<=100 for v in values):raise ValueError("Rating input outside bounded native range")
    rating=0.;resolution=f32(10.24)
    for _ in range(11):
        for step in range(100000):
            rating=add(rating,resolution)
            total=0.
            for v in values:
                if v<=rating:continue
                den=math.erfc(.1*sub(v,rating))
                total+=max(0.,2./den-2.) if den else math.inf
            if math.pow(2.,rating*.1)>=total:break
        else:raise ValueError("Rating search did not converge")
        rating=sub(rating,resolution);resolution=div(resolution,2.)
    return min(100.,max(0.,mul(add(rating,mul(resolution,2.)),f32(1.05))))

def eligible(s):
    return s is not None and s["calc_version"]==527 and s["valid"] and not s["failed"]

def select_chart(scores):
    """Use native observed overall PB identity; derive nocc PB where unique.
    Reject order-dependent nocc or top cutoff instead of inventing ties.
    """
    by_rate=defaultdict(list)
    for s in scores:by_rate[rate_key(s["rate"])].append(s)
    slots=[]
    for rate,group in by_rate.items():
        pb=[s for s in group if s["pb"]]
        if len(pb)!=1 or pb[0]["goal"]!=max(s["goal"] for s in group):raise ValueError("Live PB inventory inconsistent")
        pb=pb[0];nc=[s for s in group if s["no_cc"]]
        if nc:
            high=max(s["goal"] for s in nc);top=[s for s in nc if s["goal"]==high]
            if pb["no_cc"]:nc=pb
            elif len(top)==1:nc=top[0]
            else:raise NotImplementedError("Ambiguous equal-accuracy non-CC PB")
        else:nc=None
        slots.append((pb,nc))
    candidates=[nc for pb,nc in slots if eligible(nc)]
    if len(candidates)<2:candidates.extend(pb for pb,nc in slots if eligible(pb) and not pb["no_cc"])
    ordered=sorted(candidates,key=lambda s:-s["values"]["Overall"])
    if len(ordered)>2 and ordered[1]["values"]["Overall"]==ordered[2]["values"]["Overall"]:
        raise NotImplementedError("Ambiguous top-two Overall SSR cutoff")
    selected={s["score_key"] for s in ordered[:2]}
    return [pb for pb,nc in slots if pb["score_key"] in selected and pb["no_cc"] and eligible(pb)]

def select_all(scores):
    by_chart=defaultdict(list);seen=set()
    for s in scores:
        if s["score_key"] in seen:raise ValueError("Duplicate score")
        seen.add(s["score_key"]);by_chart[s["chart_key"]].append(s)
    return {k:select_chart(v) for k,v in by_chart.items()}

def ratings(selected):
    pool=[s for group in selected.values() for s in group]
    v={k:aggregate_skill([s["values"][k] for s in pool]) for k in AXES}
    total=0.
    for k in AXES:total=add(total,v[k])
    v["Overall"]=div(total,len(AXES))
    return v

def load_snapshot(folder):
    manifest=load_manifest(folder)
    if "matrix" not in manifest:raise ValueError("Expected matrix export")
    root=Path(manifest["root"]).resolve(strict=True)
    data=(root/manifest["destination"]).read_bytes();metadata={}
    native=parse_export(data.decode("utf-8"),manifest["token"],metadata=metadata)
    if set(native)!={c["id"] for c in manifest["cases"]}:raise ValueError("Export inventory differs")
    return manifest,native,metadata,digest(data)

def audit(folder):
    manifest,native,metadata,export_hash=load_snapshot(folder)
    report={"kind":"native_mina_6o5_rating","token":manifest["token"],"export_sha256":export_hash,
            "snapshot":metadata.get("score_snapshot",{"status":"unavailable","reason":"Missing live inventory"}),
            "tolerance":TOLERANCE,"passed":False,"native_parity_proven":False}
    scores=metadata.get("score_rows",[])
    try:
        if report["snapshot"]["status"]!="ok" or not scores or not metadata.get("profile_guid") or not metadata.get("live_ratings"):
            raise ValueError(report["snapshot"].get("reason","Missing live profile rating or score inventory"))
        if metadata.get("osu_lifts") is not False:raise ValueError("Unexpected lift setting")
        selected=select_all(scores);actual=ratings(selected)
        expected=metadata["live_ratings"]
        delta={k:actual[k]-expected[k] for k in SKILLS}
        report.update(scores=len(scores),charts=len(selected),selected_scores=sum(map(len,selected.values())),
                      expected=expected,actual=actual,delta=delta,max_abs_error=max(map(abs,delta.values())),
                      exact=all(v==0 for v in delta.values()))
        report["passed"]=report["max_abs_error"]<=TOLERANCE
    except (ValueError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:
        report["reason"]=str(exc)
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--folder",type=Path,required=True);p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    report=audit(a.folder)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    write_new(a.output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps(report,indent=2))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
