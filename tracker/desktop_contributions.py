"""On-demand, chronological marginal gains for the reconstructed histories.

Only published score inputs; no replay judging and no persisted rating changes.
A gain is the difference immediately before/after incorporation of one score,
not its SSR/Dan credit and not its counterfactual share of the final rating.
"""
from collections import defaultdict
from datetime import date
from types import SimpleNamespace
import heapq
from .desktop_progression import day_of, complete, better, chart_selection, native_aggregate, AXES
from .player_dan import aggregate_side, rank_key
from .ssr import SKILLSETS

DAN_AXES=("rice","ln","jack","tech","speed","stamina")
NATIVE_FIELDS=("score_key","chart_key","date_time","rate","calc_version","ssr_norm_percent",
               "stored_ssrs","valid","no_chord_cohesion","grade")
DAN_FIELDS=("score_key","chart_key","date_time","rate","side","credited_dan","tiles","family_key")

def contribution_inputs(aggregation,scores,native,history):
    dan=[{k:c[k] for k in DAN_FIELDS if k in c}
         for c in aggregation["candidate_clears"] if day_of(c.get("date_time"))]
    # Include all PB competitors, even invalid or other-version scores:
    # they can displace a valid PB in the existing historical selection.
    saved=[{k:getattr(s,k) for k in NATIVE_FIELDS} for s in scores
           if s.chart_key in native and complete(s) and day_of(s.date_time)]
    return {"dan":dan,"native":saved,"calc_version":history["native"]["calc_version"]}

def dan_value(best,axis):
    side="ln" if axis=="ln" else "rc"
    v=aggregate_side(sorted(best.values(),key=rank_key),side) or {}
    if axis not in ("rice","ln"):v=(v.get("skillsets") or {}).get(axis) or {}
    return v.get("raw_dan")

def native_value(selected,axis):
    pool=[s for group in selected.values() for s in group]
    if not pool:return None
    if axis=="Overall":
        return round(sum(native_aggregate([s.stored_ssrs[k] for s in pool]) for k in AXES)/len(AXES),2)
    return round(native_aggregate([s.stored_ssrs[axis] for s in pool]),2)

def contributions(inputs,mode,axis,start,end):
    if mode not in ("dan","native") or axis not in (DAN_AXES if mode=="dan" else SKILLSETS):
        raise ValueError("Invalid contribution metric")
    try:
        if not isinstance(start,str) or not isinstance(end,str) or date.fromisoformat(start).isoformat()!=start or date.fromisoformat(end).isoformat()!=end or start>end:
            raise ValueError("Invalid selection")
    except (TypeError,ValueError):
        raise ValueError("Invalid selection")
    # Same date = that recorded day. Range = after the start day's closing
    # snapshot, through the end day's close, as on the progression graph.
    def included(day):return day==start if start==end else start<day<=end
    def before_period(day):return day<start if start==end else day<=start
    best={};slots=defaultdict(dict);selected={}
    if mode=="dan":
        side="ln" if axis=="ln" else "rc"
        entries=sorted((r for r in inputs["dan"] if r["side"]==side and r["date_time"][:10]<=end),
                       key=lambda r:(r["date_time"],rank_key(r),r["side"]))
        def update(r):
            key=r.get("family_key",r["chart_key"])
            old=best.get(key)
            if old is None or rank_key(r)<rank_key(old):
                best[key]=r
                return True
            return False
        def value():return dan_value(best,axis)
    else:
        version=inputs["calc_version"]
        entries=sorted((r for r in inputs["native"] if r["date_time"][:10]<=end),
                       key=lambda r:(r["date_time"],r["score_key"]))
        def update(r):
            s=SimpleNamespace(**r);ck=s.chart_key
            pb,nc=slots[ck].get(s.rate,(None,None))
            next_pb=s if better(s,pb) else pb
            next_nc=s if s.no_chord_cohesion is True and better(s,nc) else nc
            if next_pb is pb and next_nc is nc:return False
            slots[ck][s.rate]=(next_pb,next_nc)
            old={s.score_key for s in selected.get(ck,[])}
            selected[ck]=chart_selection(slots[ck],version)
            return old!={s.score_key for s in selected[ck]}
        def value():return native_value(selected,axis)
    pos=0
    # Build the preceding selection once, without recalculating its rating
    # for every score outside the requested interval.
    while pos<len(entries) and before_period(entries[pos]["date_time"][:10]):
        update(entries[pos]);pos+=1
    initial=value();current=initial
    positive=[];unrated=0;gains=0;losses=0
    for row in entries[pos:]:
        if not included(row["date_time"][:10]) or not update(row):continue
        next_value=value()
        if current is None or next_value is None:
            if current!=next_value:unrated+=1
        else:
            delta=round(next_value-current,2)
            if delta>0:
                gains+=1
                positive.append({"score_key":row["score_key"],"date_time":row["date_time"],
                                 "before":current,"after":next_value,"gain":delta})
            elif delta<0:losses+=1
        current=next_value
    return {"mode":mode,"axis":axis,"start":start,"end":end,"before":initial,"after":current,
            "positive_count":gains,"negative_count":losses,"unrated_transitions":unrated,
            "items":heapq.nsmallest(10,positive,key=lambda r:(-r["gain"],r["date_time"],r["score_key"])),
            "policy":"chronological_marginal_gain_v1"}
