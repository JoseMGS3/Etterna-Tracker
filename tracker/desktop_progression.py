"""Historical desktop presentation. Never run scoring engines or modify ratings."""
from collections import defaultdict
from datetime import datetime
from bisect import bisect_right
import math
from .player_dan import progression
from .ssr import SKILLSETS

AXES=SKILLSETS[1:]

def day_of(value):
    try:
        return datetime.strptime(value,"%Y-%m-%d %H:%M:%S").date().isoformat()
    except (TypeError,ValueError):
        return None

def dan_history(aggregation,final):
    result=progression(aggregation)
    points=[]
    for point in result["points"]:
        rc=point["ratings"].get("rc") or {}
        axes=rc.get("skillsets") or {}
        verdicts={"rice":rc,"ln":point["ratings"].get("ln"),**axes}
        ratings={k:(verdicts.get(k) or {}).get("raw_dan") for k in ("rice","ln","jack","tech","speed","stamina")}
        labels={k:(verdicts.get(k) or {}).get("label") for k in ratings}
        points.append({"date":point["date"],"ratings":ratings,"labels":labels,
                       "changes":point["changes"],"selected":point["selected_side_clears"],
                       "added":point["candidate_side_clears_added"]})
    return {"points":points,"undated":len(result["undated_candidate_clears"]),
            "terminal_matches_current":result["terminal_matches_current"],
            "policy":result["policy"],"current":final}

def native_aggregate(values):
    """Pinned MinaCalcHelpers aggregate_skill, double approximation of float grid.
    11 resolution steps, erfc, multiplier 1.05, capped 0..100.
    Values at or below rating contribute exactly zero; skip via binary search.
    """
    ordered=sorted(v for v in values if math.isfinite(v) and v>0)
    if not ordered:return 0.0
    rating,resolution=0.,10.24
    for _ in range(11):
        while True:
            rating+=resolution
            total=0.
            for value in ordered[bisect_right(ordered,rating):]:
                denominator=math.erfc(.1*(value-rating))
                total+=2/denominator-2 if denominator else math.inf
            if 2**(.1*rating)>=total:break
        rating-=resolution
        resolution/=2
    return min(100.,max(0.,(rating+resolution*2)*1.05))

def complete(s):
    return (type(s.calc_version) is int and s.calc_version>0 and
            type(s.ssr_norm_percent) in (float,int) and math.isfinite(s.ssr_norm_percent) and
            all(type(s.stored_ssrs.get(k)) in (int,float) and
                math.isfinite(s.stored_ssrs[k]) and 0<=s.stored_ssrs[k]<=1000 for k in SKILLSETS))

def better(a,b):
    return b is None or (-a.ssr_norm_percent,a.score_key)<(-b.ssr_norm_percent,b.score_key)

def chart_selection(slots,version):
    # Native SetTopScores first takes the non-CC PB at each rate, optionally
    # fills vacant top slots from CC PBs, then SortTopSSRPtrs counts only
    # overall PBs which are non-CC, valid, current-version and top-ranked.
    def eligible(s):
        return s is not None and s.calc_version==version and complete(s) and s.valid is True and not str(s.grade or "").casefold().endswith("failed")
    candidates=[nc for pb,nc in slots.values() if eligible(nc)]
    if len(candidates)<2:
        candidates += [pb for pb,nc in slots.values() if eligible(pb) and pb.no_chord_cohesion is not True]
    ranked=sorted(candidates,key=lambda s:(-s.stored_ssrs["Overall"],s.rate,s.score_key))[:2]
    selected={s.score_key for s in ranked}
    return [pb for pb,nc in slots.values() if pb is not None and pb.score_key in selected and pb.no_chord_cohesion is True]

def native_history(scores,native,current):
    # The installed binary's CalcVersion is not recorded at profile level.
    # Use the version of the most recent eligible dated saved score; do not
    # blend SSR versions. This is a retrospective approximation, not the
    # native GetPlayerRatingOverTime (which uses today's PBs retrospectively).
    dated=[];undated=0
    for s in scores:
        if s.chart_key not in native:continue
        if not complete(s):continue
        day=day_of(s.date_time)
        if day is None:undated+=1;continue
        dated.append((s.date_time,s))
    eligible=[(stamp,s) for stamp,s in dated if s.valid is True and s.no_chord_cohesion is True and not str(s.grade or "").casefold().endswith("failed")]
    version=max(eligible,key=lambda x:(x[0],x[1].score_key))[1].calc_version if eligible else None
    by_day=defaultdict(list)
    for stamp,s in dated:by_day[stamp[:10]].append(s)
    slots=defaultdict(dict);selected={};points=[];previous=None
    for day,entries in sorted(by_day.items()):
        touched=set()
        for s in sorted(entries,key=lambda x:(x.date_time,x.score_key)):
            pb,nc=slots[s.chart_key].get(s.rate,(None,None))
            if better(s,pb):pb=s
            if s.no_chord_cohesion is True and better(s,nc):nc=s
            slots[s.chart_key][s.rate]=(pb,nc);touched.add(s.chart_key)
        changes=[]
        for ck in sorted(touched):
            old={s.score_key for s in selected.get(ck,[])}
            selected[ck]=chart_selection(slots[ck],version)
            changes.extend({"score_key":s.score_key} for s in selected[ck] if s.score_key not in old)
        pool=[s for group in selected.values() for s in group]
        if not pool:continue
        # Reuse unchanged point values rather than recomputing each date.
        signature=frozenset(s.score_key for s in pool)
        if previous is not None and signature==previous[0]:
            ratings=previous[1]
        else:
            ratings={k:native_aggregate([s.stored_ssrs[k] for s in pool]) for k in AXES}
            ratings["Overall"]=sum(ratings.values())/len(AXES)
            ratings={k:round(v,2) for k,v in ratings.items()}
            previous=(signature,ratings)
        points.append({"date":day,"ratings":ratings,"changes":changes,"selected":len(pool)})
    terminal=points[-1]["ratings"] if points else {}
    delta={k:round(terminal[k]-current[k],3) if k in terminal and current.get(k) is not None else None for k in SKILLSETS}
    return {"points":points,"current":current,"undated":undated,"calc_version":version,
            "reference_calc_version":527,"terminal_delta":delta,
            "terminal_matches_current":bool(points and all(v is not None and abs(v)<=.015 for v in delta.values())),
            "policy":"retrospective_native_ssr_prefix_approximation_v1",
            "eligible_dated_scores":sum(s.calc_version==version for _,s in eligible)}
