"""6O.5: native player-rating candidate from a read-only live score snapshot.

Exact source: ScoreManager.cpp SetTopScores, SortTopSSRPtrs,
MinaCalcHelpers.h aggregate_skill at Etterna 0.75.1. No desktop writes.
"""
import argparse
from collections import defaultdict
import json
from itertools import combinations
import math
from pathlib import Path
import sys
import uuid

if __package__:
    from .native_mina_export import ROOT,SKILLS,load_manifest,parse_export,digest,write_new,f32,lua_string
    from .native_mina_normalizer import add,sub,mul,div
else:
    from native_mina_export import ROOT,SKILLS,load_manifest,parse_export,digest,write_new,f32,lua_string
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

MAX_SELECTION_VARIANTS=64

def select_chart(scores,*,diagnostics=None,strict_identity=False,alternatives=None):
    """Accept only ties invariant in their final rating contributions.
    The representative is not a claim of native TopScore identity.
    """
    def note(kind,items,equivalent):
        if diagnostics is not None:
            diagnostics.append({"chart_key":items[0]["chart_key"],"kind":kind,
                "equivalent":equivalent,"candidates":[{"rate":s["rate"],"goal":s["goal"],
                "pb":s["pb"],"no_cc":s["no_cc"],"eligible":eligible(s),
                "values":s["values"]} for s in items]})
        if strict_identity or (not equivalent and not (alternatives is not None and kind=="top-two Overall SSR cutoff")):
            raise NotImplementedError("Ambiguous "+kind)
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
            else:
                # These candidates are all non-overall-PBs. Their only
                # possible influence is eligibility and Overall rank.
                equivalent=len({(eligible(s),s["values"]["Overall"] if eligible(s) else None) for s in top})==1
                note("equal-accuracy non-CC PB",top,equivalent)
                nc=min(top,key=lambda s:s["score_key"])
        else:nc=None
        slots.append((pb,nc))
    candidates=[nc for pb,nc in slots if eligible(nc)]
    if len(candidates)<2:candidates.extend(pb for pb,nc in slots if eligible(pb) and not pb["no_cc"])
    ordered=sorted(candidates,key=lambda s:(-s["values"]["Overall"],rate_key(s["rate"]),s["score_key"]))
    if len(ordered)>2 and ordered[1]["values"]["Overall"]==ordered[2]["values"]["Overall"]:
        cutoff=ordered[1]["values"]["Overall"]
        tied=[s for s in ordered if s["values"]["Overall"]==cutoff]
        # SortTopSSRPtrs aggregates only eligible non-CC overall PBs.
        # The candidate may be a non-PB or a CC fallback, in which
        # case selecting it contributes nothing. Otherwise all seven
        # axis values must match exactly, not just Overall.
        contribution_ids={pb["score_key"] for pb,nc in slots if pb["no_cc"] and eligible(pb)}
        signatures={tuple(s["values"][k] for k in AXES) if s["score_key"] in contribution_ids else None for s in tied}
        note("top-two Overall SSR cutoff",tied,len(signatures)==1)
        if len(signatures)!=1 and alternatives is not None:
            fixed=[s for s in ordered if s["values"]["Overall"]>cutoff]
            take=2-len(fixed)
            if math.comb(len(tied),take)>MAX_SELECTION_VARIANTS:
                raise NotImplementedError("Too many top-two cutoff alternatives")
            for choice in combinations(tied,take):
                ids={s["score_key"] for s in fixed+list(choice)}
                alternatives.append([pb for pb,nc in slots if pb["score_key"] in ids and pb["no_cc"] and eligible(pb)])
    selected={s["score_key"] for s in ordered[:2]}
    return [pb for pb,nc in slots if pb["score_key"] in selected and pb["no_cc"] and eligible(pb)]

def select_all(scores,*,diagnostics=None,alternative_groups=None):
    by_chart=defaultdict(list);seen=set()
    for s in scores:
        if s["score_key"] in seen:raise ValueError("Duplicate score")
        seen.add(s["score_key"]);by_chart[s["chart_key"]].append(s)
    selected={};blocked=[]
    for k,v in by_chart.items():
        try:
            choices=[] if alternative_groups is not None else None
            selected[k]=select_chart(v,diagnostics=diagnostics,alternatives=choices)
            if choices:alternative_groups[k]=choices
        except (ValueError,NotImplementedError) as exc:
            if diagnostics is None:raise
            blocked.append({"chart_key":k,"reason":str(exc)})
    if blocked:
        diagnostics.extend(dict(x,kind="blocked_chart",equivalent=False) for x in blocked)
        raise NotImplementedError(f"{len(blocked)} chart(s) have unresolved score selection; see selection_diagnostics")
    return selected

def ratings(selected):
    pool=[s for group in selected.values() for s in group]
    v={k:aggregate_skill([s["values"][k] for s in pool]) for k in AXES}
    total=0.
    for k in AXES:total=add(total,v[k])
    v["Overall"]=div(total,len(AXES))
    return v

def selection_variants(scores,*,diagnostics=None):
    """Enumerate possible rating pools without using the expected rating.
    Equal-contribution ties are already invariant; other ambiguity fails
    closed unless every cutoff combination can be evaluated.
    """
    groups={}
    base=select_all(scores,diagnostics=diagnostics,alternative_groups=groups)
    variants=[base]
    for key,choices in sorted(groups.items()):
        if len(variants)*len(choices)>MAX_SELECTION_VARIANTS:
            raise NotImplementedError("Too many combined rating selections")
        variants=[dict(v,**{key:c}) for v in variants for c in choices]
    return variants

def invariant_ratings(variants):
    if not variants:raise ValueError("Empty selection alternatives")
    first=ratings(variants[0])
    for v in variants[1:]:
        if ratings(v)!=first:raise NotImplementedError("Rating depends on ambiguous score selection")
    return first

def load_snapshot(folder):
    manifest=load_manifest(folder)
    if "matrix" not in manifest:raise ValueError("Expected matrix export")
    root=Path(manifest["root"]).resolve(strict=True)
    data=(root/manifest["destination"]).read_bytes();metadata={}
    native=parse_export(data.decode("utf-8"),manifest["token"],metadata=metadata)
    if set(native)!={c["id"] for c in manifest["cases"]}:raise ValueError("Export inventory differs")
    return manifest,native,metadata,digest(data)

def verify_matrix_profile(metadata,expected_guid):
    """Only a successful native score snapshot binds a matrix to a profile.
    An A record from ScreenTitleMenu can precede a failed B record and
    identify an inactive/default profile. Chart geometry is independent.
    """
    if not isinstance(expected_guid,str) or not expected_guid:
        raise ValueError("Published profile GUID missing")
    if metadata.get("score_snapshot",{}).get("status")=="ok":
        if metadata.get("profile_guid")!=expected_guid:
            raise ValueError("Original successful matrix profile differs")
        return "verified"
    return "unavailable_or_absent"


def prepare_rating(folder,matrix_folder,desktop_db):
    """Capture only ratings and PBs, on ScreenSelectMusic, not 2400 SSRs."""
    manifest,_,meta,export_hash=load_snapshot(matrix_folder)
    if meta.get("osu_lifts") is not False:raise ValueError("Unexpected matrix lift setting")
    sys.path.insert(0,str(ROOT))
    from tracker.desktop_api import readonly
    with readonly(desktop_db,check=True) as db:
        row=db.execute("SELECT value FROM meta WHERE key='profile'").fetchone()
        if row is None:raise ValueError("Published profile missing")
        profile=json.loads(row[0])
    root=Path(manifest["root"]).resolve(strict=True)
    if Path(profile["native_root"]).resolve(strict=True)!=root:raise ValueError("Profile root differs from matrix")
    guid=profile.get("avatar_guid")
    profile_binding=verify_matrix_profile(meta,guid)
    if profile_binding!="verified":print("Previous rating snapshot unavailable; use the published profile GUID for the new capture.")
    token=uuid.uuid4().hex;destination="Save/native-mina-"+token+".tsv"
    snapshot={"schema":"mina527-export-v1","rating_only":True,"token":token,"root":str(root),
              "destination":destination,"cases":[],"matrix_token":manifest["token"],
              "matrix_export_sha256":export_hash,"expected_profile_guid":guid,
              "matrix_profile_binding":profile_binding}
    template=(ROOT/"scripts/native_mina_export.lua").read_text(encoding="utf-8")
    actor=template.replace("__CASES__","{}").replace("__DESTINATION__",lua_string(destination)).replace("__TOKEN__",lua_string(token))
    folder.mkdir(parents=True,exist_ok=False)
    write_new(folder/"manifest.json",json.dumps(snapshot,ensure_ascii=True,allow_nan=False).encode())
    write_new(folder/"actor.lua",actor.encode())
    print("Prepared rating-only export. Select the same published profile in song selection.")

def rating_metadata(folder,manifest,metadata,export_hash):
    if folder is None:return metadata,{}
    snapshot=load_manifest(folder)
    if (snapshot.get("schema")!="mina527-export-v1" or snapshot.get("rating_only") is not True or snapshot.get("cases")!=[]
        or snapshot.get("matrix_token")!=manifest["token"] or snapshot.get("matrix_export_sha256")!=export_hash
        or Path(snapshot["root"]).resolve(strict=True)!=Path(manifest["root"]).resolve(strict=True)):
        raise ValueError("Rating snapshot does not belong to this matrix")
    verify_matrix_profile(metadata,snapshot["expected_profile_guid"])
    path=Path(snapshot["root"])/snapshot["destination"]
    data=path.read_bytes();rating={}
    if parse_export(data.decode("utf-8"),snapshot["token"],metadata=rating):raise ValueError("Rating-only export contains chart cases")
    binding={"rating_token":snapshot["token"],"rating_export_sha256":digest(data),
             "rating_manifest_sha256":digest((folder/"manifest.json").read_bytes())}
    if rating.get("score_snapshot",{}).get("status")=="ok":
        if not rating.get("profile_guid") or rating["profile_guid"]!=snapshot["expected_profile_guid"]:
            raise ValueError("Selected profile differs from published Tracker profile")
    if rating.get("osu_lifts") is not metadata.get("osu_lifts"):raise ValueError("Lift setting differs from matrix")
    return rating,binding

def audit(folder,rating_folder=None):
    manifest,native,metadata,export_hash=load_snapshot(folder)
    report={"kind":"native_mina_6o5_rating","token":manifest["token"],"export_sha256":export_hash,
            "snapshot":metadata.get("score_snapshot",{"status":"unavailable","reason":"Missing live inventory"}),
            "tolerance":TOLERANCE,"passed":False,"native_parity_proven":False}
    try:
        metadata,binding=rating_metadata(rating_folder,manifest,metadata,export_hash)
        report.update(binding,snapshot=metadata.get("score_snapshot",{"status":"unavailable","reason":"Missing live inventory"}))
        scores=metadata.get("score_rows",[])
        if report["snapshot"]["status"]!="ok" or not scores or not metadata.get("profile_guid") or not metadata.get("live_ratings"):
            raise ValueError(report["snapshot"].get("reason","Missing live profile rating or score inventory"))
        if metadata.get("osu_lifts") is not False:raise ValueError("Unexpected lift setting")
        expected=metadata["live_ratings"]
        report.update(scores=len(scores),charts=len({s["chart_key"] for s in scores}),
                      expected=expected,selection_diagnostics=[])
        variants=selection_variants(scores,diagnostics=report["selection_diagnostics"])
        possible=[ratings(v) for v in variants]
        report.update(selection_variants=len(variants),selection_rating_invariant=all(x==possible[0] for x in possible),
                      selection_rating_candidates=possible)
        if not report["selection_rating_invariant"]:raise NotImplementedError("Rating depends on ambiguous score selection")
        selected=variants[0];actual=possible[0]
        delta={k:actual[k]-expected[k] for k in SKILLS}
        report.update(scores=len(scores),charts=len(selected),selected_scores=sum(map(len,selected.values())),
                      expected=expected,actual=actual,delta=delta,max_abs_error=max(map(abs,delta.values())),
                      exact=all(v==0 for v in delta.values()))
        report["passed"]=report["max_abs_error"]<=TOLERANCE
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:
        report["reason"]=str(exc)
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--folder",type=Path,required=True);p.add_argument("--output",type=Path)
    p.add_argument("--rating-folder",type=Path)
    p.add_argument("--prepare-rating",action="store_true");p.add_argument("--desktop-db",type=Path)
    a=p.parse_args()
    if a.prepare_rating:
        if a.rating_folder is None or a.desktop_db is None or a.output is not None:p.error("Prepare requires --rating-folder and --desktop-db, without --output")
        prepare_rating(a.rating_folder,a.folder,a.desktop_db);return 0
    if a.output is None:p.error("--output required")
    if a.output.exists():raise FileExistsError(a.output)
    report=audit(a.folder,a.rating_folder)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    write_new(a.output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps(report,indent=2))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
