"""Phase 4A-E: offline 4K player Dan from verified Phase 3 replay evidence.

Port of Mania Hub ed96e534: dan-clears.ts, dan-credit.ts, labels.ts.
Local adaptation: ChartKey and exact selected source identity define chart family,
exact played rate, frozen OD,
already validated physical replay currency and tile assignment. No osu
ranked OD exception, SSR assumptions, or official course credentials.
The input report is trusted output of Phase 3, not an arbitrary score API.
Never mutate it, and never promote diagnostic/theoretical simulations.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import json
import math
import re
from pathlib import Path
import zipfile

REV="ed96e5341fa5d73d13dbccbb2556c1aedee14a68"
POLICY="etterna_4k_player_dan_v1"
TILES=("jack","tech","speed","stamina")
LABELS=tuple(map(str,range(1,11)))+("alpha","beta","gamma","delta","epsilon","zeta","eta","theta","iota","kappa")
RC_ABOVE=((0,0),(.25,0),(.675,.2),(.75,.7),(.875,1.1),(1,1.5))
RC_BELOW=((0,0),(.2,-.5075),(.8,-1.25),(1,-1.5))
LN_ABOVE=((0,0),(.01,0),(.015,.15),(.02,.3),(.025,.5),(.027,.7))
LN_BELOW=((0,0),(1/6,-.5075),(4/6,-1.25),(5/6,-1.5),(1,-1.75))


def finite(x):
    return type(x) in (int,float) and math.isfinite(x)


def jsround(x):
    # Math.round(x): avoid x + .5 rounding a second time near the edge.
    lower=math.floor(x)
    return lower+int(x-lower>=.5)


def js_sum(values):
    # Python >=3.12 sum(float) is compensated; the upstream JS reduce
    # adds binary64 numbers sequentially. Match its exact operation order.
    total=0.
    for v in values:
        total+=v
    return total


def interpolate(points,x):
    if x<=points[0][0]: return points[0][1]
    for (a,u),(b,v) in zip(points,points[1:]):
        if x<=b: return u+(v-u)*((x-a)/(b-a))
    return points[-1][1]


def label(raw,side):
    # Mania Tracker display bands start at the integer, not at n-0.5.
    # Preserve the numerical credit/OD policies and the pre-existing floor.
    scaled=jsround(raw*1e6)
    level=max(1,min(17 if side=="ln" else len(LABELS),scaled//1000000))
    d=scaled-level*1000000
    suffix="--" if d<200000 else "-" if d<400000 else "" if d<600000 else "+" if d<800000 else "++"
    if side=="ln" or level<=10:
        name=str(level)+{1:"st",2:"nd",3:"rd"}.get(level if not 11<=level<=13 else 0,"th")
    else:
        name=LABELS[level-1].capitalize()
    return name+(" "+suffix if suffix else "")


def credited_dan(raw,accuracy,side,primary=None):
    if side not in ("rc","ln") or not finite(raw) or not finite(accuracy) or not 0<=accuracy<=1:
        raise ValueError("invalid clear target")
    if side=="rc" and primary not in TILES: raise ValueError("unresolved Rice tile")
    bar,window=(.96,.05) if side=="rc" else (.97,.06)
    delta=accuracy-bar
    if delta < -window-1e-9: return None
    if delta < -1e-9:
        offset=interpolate(RC_BELOW if side=="rc" else LN_BELOW,min(1,-delta/window))
    elif side=="ln":
        offset=interpolate(LN_ABOVE,max(0,delta))
    else:
        offset=interpolate(RC_ABOVE,min(1,max(0,delta)/max(1-bar,.04)))*(.5 if primary=="jack" else 1)
    return max(.5,min(raw+offset,17.5) if side=="ln" else raw+offset)


def select_trial(r):
    if r.get("status")=="simulated":
        if r.get("credit_eligible") is False: raise ValueError("explicitly excluded score")
        return r
    if r.get("status")!="simulated_ambiguous_variant": raise ValueError("excluded_status:"+str(r.get("status")))
    p=r.get("variant_selection") or {}
    ev=r.get("variant_evidence") or {}
    trials=ev.get("variant_simulations",[])
    if (r.get("policy_selected_for_future_credit") is not True or
        p.get("policy")!="maximum_category_accuracy_v2" or p.get("source_identity_resolved") is not False or
        ev.get("source_identity_resolved") is not False or len(trials)<2):
        raise ValueError("unverified variant selection")
    matches=[t for t in trials if t.get("variant_key")==p.get("variant_key")]
    if len(matches)!=1: raise ValueError("ambiguous selected trial")
    t=matches[0]
    metric="accuracy_v1_percent" if t.get("chart_category")=="rice" else "accuracy_v2_percent"
    if (p.get("metric")!=metric or any(a.get("status")!="simulated" or
            any(a.get(k)!=t.get(k) for k in ("chart_key","rate","od","chart_category","note_count","source_holds"))
            for a in trials) or t["simulation"][metric]!=max(a["simulation"][metric] for a in trials) or
            p.get("selected_accuracy_percent")!=t["simulation"][metric] or
            any(r.get("selected_"+k)!=t.get(k) for k in ("simulation","variant_key","raw_dan","chart_category","od")) or
            r.get("selected_rice_tile_evidence")!=t.get("rice_tile_evidence") or
            r.get("selected_hybrid_side_evidence")!=t.get("hybrid_side_evidence") or
            t.get("credit_eligible") is False or t.get("chart_key")!=r.get("chart_key") or t.get("rate")!=r.get("rate")):
        raise ValueError("variant selection evidence differs")
    return t


def validate_trial(t):
    if (t.get("status")!="simulated" or t.get("player_dan_credit") is not None or
        t.get("credit_eligible") is False or not finite(t.get("rate")) or not .4<t["rate"]<2.5 or
        not finite(t.get("od")) or not 0<=t["od"]<=10 or not isinstance(t.get("od_source"),str) or
        t["od_source"].startswith(("fallback","diagnostic")) or
        t.get("chart_category") not in ("rice","ln","hybrid") or
        not isinstance(t.get("variant_key"),str) or not t["variant_key"].startswith("V1:") or
        not isinstance(t.get("chart_key"),str) or not t["chart_key"]):
        raise ValueError("unverified full 4K source or OD")
    if (not re.fullmatch(r"V1:[0-9a-f]{64}:(?:single|[0-9]+)",t["variant_key"]) or
            t["variant_key"].split(":")[1]!=t.get("file_sha256")):
        raise ValueError("source variant hash differs")
    c=t.get("clock") or {}
    if not c.get("anchors") or c.get("unmatched_press_references")!=0 or not finite(c.get("global_corrected_max_abs_ms")) or not 0<=c["global_corrected_max_abs_ms"]<=1:
        raise ValueError("unverified clock")


def accuracy_for(sim,t,side):
    if (not isinstance(sim,dict) or sim.get("status")!="simulated" or sim.get("upstream_revision")!=REV or
        sim.get("version")!="replay-judge-v2" or sim.get("full_attempt") is False or
        "partial_note_indices" in sim or sim.get("theoretical_rate") or sim.get("player_dan_credit") is not None or
        sim.get("rate")!=t["rate"] or sim.get("od")!=t["od"] or
        sim.get("accuracy_mode")!=("stable" if side=="rc" else "stable-scorev2") or
        sim.get("chart_category") not in (("rice",) if side=="rc" else ("ln","hybrid"))):
        raise ValueError("incompatible side-specific simulation")
    counts=sim.get("counts")
    n=t.get("note_count")
    h=t.get("source_holds")
    if (type(n) is not int or n<=0 or type(h) is not int or not 0<=h<=n or
        not isinstance(counts,list) or len(counts)!=7 or any(type(c) is not int or c<0 for c in counts) or
        counts[0]!=0 or sum(counts)!=sim.get("total_judgments") or sum(counts)!=n+(h if side=="ln" else 0)):
        raise ValueError("judgment inventory differs")
    w=(0,300,300,200,100,50,0) if side=="rc" else (0,305,300,200,100,50,0)
    acc=sum(a*b for a,b in zip(counts,w))/(max(w)*sum(counts))
    reported=sim.get("accuracy_v1_percent" if side=="rc" else "accuracy_v2_percent")
    if not finite(reported) or abs(acc*100-reported)>1e-8 or abs(reported-sim.get("accuracy_percent",-1))>1e-8:
        raise ValueError("accuracy differs from judgments")
    return reported/100


def tiles_for(tile,t):
    if (not isinstance(tile,dict) or tile.get("policy")!="upstream_4k_rice_tiles_v1" or
        tile.get("upstream_revision")!=REV or tile.get("rate")!=t["rate"] or tile.get("od")!=t["od"] or
        tile.get("values_policy")!="etterna_chart_msd_at_exact_rate_v1" or
        tile.get("primary_tile") not in TILES or not isinstance(tile.get("secondary_tiles"),list) or
        tile.get("jack_damping") is not (tile["primary_tile"]=="jack")):
        raise ValueError("unverified Rice tile")
    result=[tile["primary_tile"],*tile["secondary_tiles"]]
    if any(x not in TILES for x in result) or len(set(result))!=len(result): raise ValueError("invalid tile assignment")
    return result


def side_targets(t):
    cat=t["chart_category"]
    if cat!="hybrid":
        side="rc" if cat=="rice" else "ln"
        return [(side,{"role":"primary","raw_dan":t["raw_dan"],"simulation":t["simulation"],
                        "rice_tile_evidence":t.get("rice_tile_evidence")})],{}
    h=t.get("hybrid_side_evidence") or {}
    if (h.get("policy")!="hybrid_4k_side_evidence_v1" or h.get("upstream_revision")!=REV or
        h.get("reference_od")!=t["od"] or h.get("rate")!=t["rate"] or h.get("primary_side") not in ("rc","ln") or
        not isinstance(h.get("sides"),dict)):
        raise ValueError("unverified Hybrid side evidence")
    targets=[]
    for side,item in h["sides"].items():
        role="primary" if side==h["primary_side"] else "secondary"
        if side not in ("rc","ln") or item.get("side")!=side or item.get("role")!=role:
            raise ValueError("Hybrid side identity differs")
        if role=="secondary" and (t["rate"] not in (1.,1.5,.75) if side=="rc" else t["rate"]!=1):
            raise ValueError("Hybrid secondary rate unsupported")
        targets.append((side,item))
    return targets,dict(h.get("unavailable_sides",{}))


def score_clears(key,r):
    t=select_trial(r)
    validate_trial(t)
    targets,rejected=side_targets(t)
    clears=[]
    for side,item in targets:
        try:
            if item.get("unavailable"): raise ValueError(str(item["unavailable"]))
            if t["od"] < (5.5 if side=="rc" else 7.): raise ValueError("low_od")
            raw=item.get("raw_dan")
            if not finite(raw): raise ValueError("no_chart_dan")
            raw=max(.5,raw) if item.get("difficulty_source")!="ln_sections" else raw
            acc=accuracy_for(item.get("simulation"),t,side)
            tiles=tiles_for(item.get("rice_tile_evidence"),t) if side=="rc" else []
            if side=="rc" and item["role"]=="secondary": tiles=[tiles[0]]+[x for x in tiles[1:] if x!="speed"]
            credit=credited_dan(raw,acc,side,tiles[0] if tiles else None)
            if credit is None: raise ValueError("below_bar")
            clears.append({"score_key":key,"chart_key":t["chart_key"],"variant_key":t["variant_key"],
                "song":t.get("song",r.get("song")),"pack":t.get("pack",r.get("pack")),
                "date_time":t.get("date_time"),"rate":t["rate"],"played_rate":t["rate"],
                "od":t["od"],"od_source":t["od_source"],
                "od_reference_rate":1.0 if t["od_source"] in ("estimated_at_1x","floored_to_dan1_at_1x") else None,
                "side":side,
                "role":item["role"],"chart_dan":raw,"chart_dan_label":label(raw,side),
                "credited_dan":credit,"credited_dan_label":label(credit,side),"accuracy":acc,
                "bar":.96 if side=="rc" else .97,"currency":"stable" if side=="rc" else "v2",
                "tiles":tiles,"variant_policy_selected":r["status"]=="simulated_ambiguous_variant"})
        except (ValueError,TypeError,KeyError,ArithmeticError) as e:
            rejected[side]=str(e)
    return clears,rejected


def exact_chart_families(clears):
    """Union native keys only through identical verified source variants.

    Never merge by title, pack, rate alone, or an unselected alternative.
    A source variant identifies the exact file bytes and chart difficulty.
    """
    parents={c["chart_key"]:c["chart_key"] for c in clears}
    def root(k):
        while parents[k]!=k:
            parents[k]=parents[parents[k]]
            k=parents[k]
        return k
    seen={}
    for c in clears:
        v=c.get("variant_key")
        if not isinstance(v,str) or not re.fullmatch(r"V1:[0-9a-f]{64}:(?:single|[0-9]+)",v):
            continue
        k=c["chart_key"]
        if v in seen:
            a,b=sorted((root(k),root(seen[v])))
            parents[b]=a
        else:
            seen[v]=k
    return {k:root(k) for k in sorted(parents)}


def rank_key(c):
    return (-c["credited_dan"],c["chart_key"],-c["rate"],c["score_key"])


def select_clears(clears):
    """Original sorted slot then family cap, with corroborated local family."""
    slots=set();families=set();kept=[];rejected=[]
    for c in sorted(clears,key=rank_key):
        slot=(c["side"],c["chart_key"],c["rate"])
        family=(c["side"],c.get("family_key",c["chart_key"]))
        if slot in slots:
            rejected.append(dict(c,repeat_reason="rating_slot"));continue
        slots.add(slot)
        if family in families:
            rejected.append(dict(c,repeat_reason="chart_family"));continue
        families.add(family);kept.append(c)
    return kept,rejected


def window(clears):
    ordered,_=select_clears(clears)
    top=ordered[:20]
    ref=top[:5]
    cut=js_sum(c["credited_dan"] for c in ref)/len(ref)-5 if ref else None
    n=0
    while n<len(top)-4 and top[-1-n]["credited_dan"]<cut: n+=1
    counted=top[:len(top)-n]
    return ordered,top,counted,n


def verdict(clears,side):
    ordered,top,counted,n=window(clears)
    if len(ordered)<4: return None
    raw=jsround(js_sum(c["credited_dan"] for c in counted)/len(counted)*100)/100
    return {"raw_dan":raw,"label":label(raw,side),"clears":sum(c["credited_dan"]>=raw-.005 for c in ordered),
        "clear_window":{"have":len(top),"need":20},"unique_clears":len(ordered),
        "ignored_strays":n,"window_score_keys":[c["score_key"] for c in counted],
        **({"beyond_table":True} if side=="ln" and raw>=17.5 else {})}


def aggregate_side(clears,side):
    overall=verdict(clears,side)
    if overall is None: return None
    if side=="ln": return dict(overall,headline_method="clear_window")
    pools={t:[c for c in clears if t in c["tiles"]] for t in TILES}
    primary={t:[c for c in pools[t] if c["tiles"][0]==t] for t in TILES}
    skillsets={t:verdict(pools[t],side) if len(primary[t])>=4 else None for t in TILES}
    rated=[v for v in skillsets.values() if v is not None]
    raw=jsround(js_sum(v["raw_dan"] for v in rated)/len(rated)*100)/100 if len(rated)>=2 else overall["raw_dan"]
    headline=dict(overall)
    if len(rated)>=2:
        for key in ("window_score_keys","ignored_strays"): headline.pop(key,None)
    return dict(headline,raw_dan=raw,label=label(raw,side),
        clears=sum(c["credited_dan"]>=raw-.005 for c in clears),
        headline_method="skillset_mean" if len(rated)>=2 else "clear_window",
        global_clear_window_verdict=overall,skillsets=skillsets,
        primary_counts={t:len(primary[t]) for t in TILES},
        clear_window={"have":sum(min(20,len(primary[t])) for t in TILES),"need":80,
                      "skills":{"full":sum(len(primary[t])>=20 for t in TILES),"total":4}})


def aggregate(report):
    if (report.get("schema")!="replay-profile-pilot-v12" or report.get("upstream_revision")!=REV or
        report.get("provisional") is not True or not isinstance(report.get("scores"),dict)):
        raise ValueError("expected Phase 3 v12 pilot report")
    scores=report["scores"]
    if report.get("summary",{}).get("considered")!=len(scores): raise ValueError("incomplete score inventory")
    candidates=[];audit={};reasons=Counter()
    for key,r in scores.items():
        try:
            if r.get("player_dan_credit") is not None: raise ValueError("input already accredited")
            clears,rejects=score_clears(key,r)
        except (ValueError,TypeError,KeyError,ArithmeticError) as e:
            clears=[];rejects={"score":str(e)}
        candidates.extend(clears)
        reasons.update(rejects.values())
        audit[key]={"source_status":r.get("status"),"played_rate":r.get("rate"),
                    "candidate_sides":[c["side"] for c in clears],"rejections":rejects,
                    "kept_sides":[],"repeat_rejections":{}}
    families=exact_chart_families(candidates)
    for c in candidates: c["family_key"]=families[c["chart_key"]]
    kept,duplicates=select_clears(candidates)
    for c in kept: audit[c["score_key"]]["kept_sides"].append(c["side"])
    for c in duplicates: audit[c["score_key"]]["repeat_rejections"][c["side"]]=c["repeat_reason"]
    by_side={s:[c for c in kept if c["side"]==s] for s in ("rc","ln")}
    return {"schema":"player-dan-4k-v1","policy":POLICY,"upstream_revision":REV,
            "parity_validation_pending":True,
            "label_policy":"mania_tracker_integer_start_five_bands_v1",
            "od_policy":"unchanged_frozen_reference_od_from_phase3",
            "identity_policy":"native_ChartKey_and_exact_selected_source_variant_per_side",
            "family_aliases":{k:v for k,v in families.items() if k!=v},
            "course_policy":"no_verified_official_course_catalog",
            "ln_skillset_policy":"global_only_in_phase_4a_e",
            "summary":{"scores":len(scores),"candidate_scores":sum(bool(x["candidate_sides"]) for x in audit.values()),
              "candidate_side_clears":len(candidates),"selected_side_clears":len(kept),
              "selected_scores":sum(bool(x["kept_sides"]) for x in audit.values()),
              "repeated_side_clears":len(duplicates),"reasons":dict(reasons),
              "selected_by_side":{s:len(v) for s,v in by_side.items()}},
            "ratings":{s:aggregate_side(v,s) for s,v in by_side.items()},
            "candidate_clears":candidates,"selected_clears":kept,"repeat_rejected_clears":duplicates,"score_audit":audit}


def selection_digest(clears):
    return hashlib.sha256("\n".join(c["score_key"]+"|"+c["side"] for c in clears).encode("utf-8")).hexdigest()


def progression(result):
    """Retrospective cumulative history, recomputed from ALL dated clears.

    Fixed final-profile source identity and selected variant policy are
    retrospective. No future score credit enters an earlier time point.
    Group equal timestamps atomically; publish end-of-day snapshots.
    Missing dates are not guessed. The final point must reproduce current
    ratings if all candidate clears have dates.
    """
    by_day=defaultdict(list)
    undated=[]
    for c in result["candidate_clears"]:
        try:
            stamp=datetime.strptime(c.get("date_time") or "", "%Y-%m-%d %H:%M:%S")
        except (ValueError,TypeError):
            undated.append({"score_key":c["score_key"],"side":c["side"]})
            continue
        by_day[stamp.date().isoformat()].append((stamp,c))
    best={}
    points=[]
    for day,entries in sorted(by_day.items()):
        changed=[]
        for stamp,c in sorted(entries,key=lambda x:(x[0],rank_key(x[1]),x[1]["side"])):
            k=c["side"],c.get("family_key",c["chart_key"])
            old=best.get(k)
            if old is None or rank_key(c)<rank_key(old):
                best[k]=c
                changed.append({"score_key":c["score_key"],"side":c["side"],"played_rate":c["rate"],
                                "replaces_score_key":old["score_key"] if old else None})
        # One winner per family is equivalent to the upstream slot + family
        # filter because each slot belongs to one fixed family.
        kept=sorted(best.values(),key=rank_key)
        ratings={side:aggregate_side([c for c in kept if c["side"]==side],side) for side in ("rc","ln")}
        points.append({"date":day,"candidate_side_clears_added":len(entries),
                       "selected_side_clears":len(kept),"selection_sha256":selection_digest(kept),
                       "changes":changed,"ratings":ratings})
    if not undated and points and points[-1]["ratings"]!=result["ratings"]:
        raise ValueError("history terminal ratings differ from current profile")
    return {"policy":"cumulative_end_of_recorded_day_v1","timestamp_policy":"native_profile_wall_clock_no_timezone_inferred",
            "identity_policy":"fixed_final_profile_family_and_variant_selection_retrospective",
            "undated_candidate_clears":undated,"terminal_matches_current":bool(points and points[-1]["ratings"]==result["ratings"]),
            "points":points}


def load_report(path):
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            if z.testzip() is not None: raise ValueError("invalid ZIP CRC")
            raw=z.read("full-candidate.json")
            meta=json.loads(z.read("run-metadata.json"))
            comp=json.loads(z.read("comparison-full.json"))
            if (meta.get("status")!="full_regression_completed" or comp.get("regressions")!=[] or
                not meta.get("profile_before") or meta["profile_before"]!=meta.get("profile_after") or
                not meta.get("cache_before") or meta["cache_before"]!=meta.get("cache_after")):
                raise ValueError("unvalidated Phase 3 closure")
            report=json.loads(raw)
            if comp.get("score_count")!=len(report["scores"]): raise ValueError("closure count differs")
    else:
        raw=Path(path).read_bytes();report=json.loads(raw)
    return report,hashlib.sha256(raw).hexdigest()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("report",type=Path,help="Phase 3 closure ZIP or trusted full-candidate JSON")
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    report,digest=load_report(a.report)
    result=aggregate(report)
    result["source_report_sha256"]=digest
    result["history"]=progression(result)
    with a.output.open("x",encoding="utf-8") as f: json.dump(result,f,ensure_ascii=True,indent=2,allow_nan=False)
    print(json.dumps({"summary":result["summary"],"ratings":result["ratings"]},indent=2))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
