"""On-demand, chronological marginal gains for the reconstructed histories.

Only published score inputs; no replay judging and no persisted rating changes.
A gain is the difference immediately before/after incorporation of one score,
not its SSR/Dan credit and not its counterfactual share of the final rating.
"""
from collections import defaultdict
from datetime import date
from types import SimpleNamespace
import heapq
import json
import math
import re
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


# 6N.10 / 6N.11: counterfactual gain, isolated from publication and scoring.
# Native projection is the existing reconstructed native rating policy plus
# the existing Phase 2 MinaCalc engine, NOT the installed game's exact rating.
SSR_GAIN_LIMIT=24
DAN_GAIN_LIMIT=100

def gain_candidate(chart,a,pool):
    from .desktop_charts import recommendation_difficulty
    from .desktop_insights import estimate_personal
    from .player_dan import credited_dan,TILES
    difficulty=recommendation_difficulty(chart,a)
    if difficulty is None:return None
    rate=chart["analysis_rate"];estimate=estimate_personal(pool,difficulty,rate)
    if not estimate:return None
    target=estimate["median"]
    if a["mode"]=="native":
        # The engine caps and rounds goals. Never imply an uncapped score.
        target=math.floor(min(target,.9975)*10000+1e-9)/10000
        if target<=.8:return None
        priority=difficulty # cheap shortlist ordering, NOT gain/SSR calculation
        potential=None
    else:
        v=chart.get("analysis") or {};side="ln" if a["pool"]=="ln" else "rc"
        od=v.get("od");tiles=v.get("tiles") or []
        if type(od) not in (int,float) or not math.isfinite(od) or not (7. if side=="ln" else 5.5)<=od<=10:return None
        if side=="rc" and (v.get("tile_reason") is not None or not tiles or any(t not in TILES for t in tiles) or len(set(tiles))!=len(tiles)):return None
        potential=credited_dan(max(.5,difficulty),target,side,tiles[0] if side=="rc" else None)
        if potential is None:return None
        priority=potential
    anchor=pool.get("anchor")
    return {"chart":chart,"difficulty":difficulty,"anchor":anchor,"delta":None if anchor is None else difficulty-anchor,
            "estimate":estimate,"target_accuracy":target,"potential":potential,"reason":"rating_gain","pb":None,
            "_rank":(-priority,-estimate["maps"],-target,abs(rate-1),chart["chart_id"],rate)}

def native_gain_context(inputs,axis):
    version=inputs.get("calc_version")
    if version!=527:raise ValueError("SSR Gain currently requires the reconstructed CalcVersion 527 baseline")
    slots=defaultdict(dict)
    for row in inputs["native"]:
        s=SimpleNamespace(**row)
        if not complete(s):continue
        pb,nc=slots[s.chart_key].get(s.rate,(None,None))
        slots[s.chart_key][s.rate]=(s if better(s,pb) else pb,s if s.no_chord_cohesion is True and better(s,nc) else nc)
    selected={key:chart_selection(group,version) for key,group in slots.items()}
    baseline=native_value(selected,axis)
    if baseline is None:raise ValueError("No reconstructed native rating baseline")
    return slots,selected,version,baseline

def native_counterfactual(context,chart,target,values,axis):
    slots,selected,version,baseline=context
    key=chart["chart_key"];rate=chart["analysis_rate"]
    hypothetical=SimpleNamespace(score_key="~hypothetical",chart_key=key,rate=rate,
        calc_version=version,ssr_norm_percent=target,stored_ssrs=values,valid=True,
        no_chord_cohesion=True,grade="Tier01")
    group=dict(slots.get(key,{}));pb,nc=group.get(rate,(None,None))
    # Equal accuracy is not a verified improvement.
    if pb is not None and target<=pb.ssr_norm_percent:return None
    group[rate]=(hypothetical if better(hypothetical,pb) else pb,hypothetical if better(hypothetical,nc) else nc)
    replacement=chart_selection(group,version)
    if not any(s is hypothetical for s in replacement):return None
    trial=dict(selected);trial[key]=replacement
    after=native_value(trial,axis)
    return after if after is not None and round(after-baseline,2)>0 else None

def dan_metric(rating,axis):
    v=rating if axis in ("rice","ln") else (rating or {}).get("skillsets",{}).get(axis)
    return (v or {}).get("raw_dan")

def dan_gain_context(inputs,profile,variants,axis):
    from .player_dan import exact_chart_families,select_clears,aggregate_side
    side="ln" if axis=="ln" else "rc"
    clears=[]
    for row in inputs["dan"]:
        variant=variants.get(row["score_key"])
        if not isinstance(variant,str) or not re.fullmatch(r"V1:[0-9a-f]{64}:(?:single|[0-9]+)",variant):
            raise ValueError("Published Dan family source identity incomplete; reload the profile")
        clears.append(dict(row,variant_key=variant))
    families=exact_chart_families(clears)
    if any(families[c["chart_key"]]!=c.get("family_key",c["chart_key"]) for c in clears):
        raise ValueError("Published Dan family evidence differs")
    kept,_=select_clears(clears)
    # Verify BOTH sides/all axes, not only the requested rating. Undated or
    # otherwise missing contribution data must never silently shift baseline.
    calculated=profile["calculated_ratings"]
    for s in ("rc","ln"):
        rating=aggregate_side([c for c in kept if c["side"]==s],s)
        expected=calculated.get(s)
        axes=("ln",) if s=="ln" else ("rice","speed","stamina","jack","tech")
        if rating!=expected or any(dan_metric(rating,k)!=dan_metric(expected,k) for k in axes):
            raise ValueError("Dan baseline does not reproduce the published rating; incomplete evidence")
    published=profile["final_ratings"][axis]
    baseline=published.get("final_raw")
    if baseline is None:raise ValueError("No published rating for this Dan axis")
    floor=published.get("verified_clear_raw")
    calc=dan_metric(calculated.get(side),axis)
    if max((x for x in (calc,floor) if x is not None),default=None)!=baseline:
        raise ValueError("Published Dan credential floor differs")
    return clears,side,baseline,floor

def dan_counterfactual(context,chart,variant,potential,axis):
    from .player_dan import exact_chart_families,select_clears,aggregate_side
    clears,side,baseline,floor=context
    trial=dict(score_key="~hypothetical",chart_key=chart["chart_key"],variant_key=variant,rate=chart["analysis_rate"],
               side=side,credited_dan=potential,tiles=chart["analysis"]["tiles"] if side=="rc" else [])
    all_clears=[*clears,trial]
    families=exact_chart_families(all_clears)
    # Reuse the exact original slot/family rule, including a possible alias
    # introduced by a newly played map. Never fabricate replay evidence.
    kept,_=select_clears([dict(c,family_key=families[c["chart_key"]]) for c in all_clears])
    if not any(c["score_key"]=="~hypothetical" and c["side"]==side for c in kept):return None
    calculated=dan_metric(aggregate_side([c for c in kept if c["side"]==side],side),axis)
    if calculated is None:return None
    after=max(calculated,floor) if floor is not None else calculated
    return after if round(after-baseline,2)>0 else None

def gain_source_resolver(root):
    from .desktop_library_analysis import inventory
    from .desktop_charts import LibraryResolver
    from .charts import build_index,normalize
    rows=inventory(root);index=build_index(root);resolver=LibraryResolver(root);cache={}
    def resolve(chart,source):
        cid=chart["chart_id"]
        if cid in cache:return cache[cid]
        info=rows.get(cid)
        if not info or info[0]!=source:return None
        rel,raw,key,name,desc=info
        path=resolver.source(rel)
        if path is None:return None
        # Exact published library identity, not a title match.
        matches=list(dict.fromkeys(e for e in index.get(key,[]) if not e.index_error
            and e.stepstype.casefold()=="dance-single" and e.chart_name==(name or "")
            and e.description==(desc or "") and resolver.source(e.path)==path))
        if len(matches)!=1:return None
        try:
            c=normalize(matches[0])
            suffix="single" if c["chart_index"] is None else str(c["chart_index"])
            result=(c["notes"],"V1:"+c["file_sha256"]+":"+suffix,c["file_sha256"])
        except (OSError,ValueError,TypeError,KeyError,IndexError,NotImplementedError):return None
        cache[cid]=result
        return result
    return resolve

def evaluate_gain(db,root,a,result,candidates,resolver,source_hash,candidate_count=None):
    import time
    import threading
    from contextlib import ExitStack
    from .ssr import Engine,default_engine,SKILLSETS
    from .desktop_insights import model_number
    started=time.monotonic()
    native=a["mode"]=="native";axis=a["pool"] if native or a["pool"]!="rc" else "rice"
    limit=SSR_GAIN_LIMIT if native else DAN_GAIN_LIMIT
    result.update(gain_axis=axis,gain_policy="native_reconstruction_527_mina_0723_provisional" if native else "published_dan_credential_floor",
                  gain_baseline=None,gain_saved=None,gain_budget=limit,gain_evaluated=0,gain_skipped=0,
                  gain_candidates=len(candidates) if candidate_count is None else candidate_count,gain_truncated=False,gain_warning=None)
    def meta(key):
        row=db.execute("SELECT value FROM meta WHERE key=?",(key,)).fetchone()
        if row is None:raise ValueError("Missing published "+key+"; reload profile")
        return json.loads(row[0])
    try:
        inputs=meta("contribution_inputs");profile=meta("profile");progression=meta("progression")
        if native:
            if progression.get("native",{}).get("undated",0):raise ValueError("Undated native scores prevent a complete gain baseline")
            context=native_gain_context(inputs,axis);baseline=context[3]
            points=progression.get("native",{}).get("points",[])
            if not points or points[-1]["ratings"].get(axis)!=baseline:raise ValueError("Native reconstructed baseline differs from published progression")
            saved=profile.get("ratings",{}).get(axis)
            result.update(gain_baseline=baseline,gain_saved=saved)
            if not default_engine().is_file():
                return dict(result,reason="SSR engine missing. Build engine/Cargo.toml in release mode or use a packaged runtime.")
            if saved is not None and abs(saved-baseline)>.015:
                result["gain_warning"]="Reconstructed rating differs from saved Etterna rating. Gains are relative to reconstruction, not the game."
        else:
            if progression.get("dan",{}).get("undated",0):raise ValueError("Undated Dan clears prevent a complete gain baseline")
            variants={}
            for key,payload in db.execute("SELECT score_key,payload FROM plays"):
                variants[key]=json.loads(payload).get("variant_key")
            context=dan_gain_context(inputs,profile,variants,axis)
            baseline=context[2];result.update(gain_baseline=baseline,gain_saved=baseline)
        if not candidates:return dict(result,reason="No supported chart/rate candidates in this interval")
        resolve=gain_source_resolver(root)
    except (ValueError,OSError,KeyError,TypeError) as exc:
        return dict(result,reason=str(exc))
    selected=[];checked=set();warnings=[];per_key=defaultdict(int)
    class GainEngine(Engine):
        def __exit__(self,*exc):
            try:super().__exit__(*exc)
            except BrokenPipeError:
                if self.process.poll() is None:self.process.kill()
                self.process.wait();self.process.stdout.close()
    with ExitStack() as stack:
        engine=stack.enter_context(GainEngine(default_engine())) if native else None
        for item,source,evidence in candidates:
            if result["gain_evaluated"]>=limit or time.monotonic()-started>45:
                result["gain_truncated"]=True;break
            chart=item["chart"];key=(chart["chart_id"],chart["analysis_rate"])
            if key in checked:continue
            if per_key[chart["chart_key"]]>=3:
                result["gain_truncated"]=True;continue
            per_key[chart["chart_key"]]+=1
            checked.add(key);result["gain_evaluated"]+=1
            try:
                if resolver.source(source) is None:raise ValueError("source missing")
                if not native and (not evidence or source_hash(source)!=evidence[1]):raise ValueError("stale Dan source")
                normalized=resolve(chart,source)
                if normalized is None:raise ValueError("chart source unresolved")
                notes,variant,sha=normalized
                if source_hash(source)!=sha or not native and sha!=evidence[1]:raise ValueError("source changed")
                target=item["target_accuracy"]
                if native:
                    old=context[0].get(chart["chart_key"],{}).get(chart["analysis_rate"],(None,None))[0]
                    if old is not None and target<=old.ssr_norm_percent:continue
                    # Bound the synchronous engine call; the desktop read
                    # worker also owns descendants in a kill-on-close Job.
                    if engine.process.poll() is not None:
                        result["gain_truncated"]=True;break
                    remaining=45-(time.monotonic()-started)
                    if remaining<=0:result["gain_truncated"]=True;break
                    timer=threading.Timer(min(12,remaining),engine.process.kill);timer.daemon=True;timer.start()
                    try:response=engine.compute(notes,chart["analysis_rate"],[target])
                    finally:timer.cancel();timer.join()
                    row=(response.get("rows") or [{}])[0];values=row.get("values",{})
                    if (set(values)!=set(SKILLSETS) or any(not model_number(v) or v<0 or v>1000 for v in values.values())
                        or row.get("extrapolation_fallback") or row.get("vibro_adjusted") or row.get("vibro_status")=="excluded"
                        or not model_number(row.get("goal")) or abs(row["goal"]-target)>1e-7):raise ValueError("unsupported SSR engine result")
                    after=native_counterfactual(context,chart,target,values,axis)
                    potential=values[axis]
                else:
                    potential=item["potential"]
                    after=dan_counterfactual(context,chart,variant,potential,axis)
                if after is None:continue
                item.update(rating_gain=round(after-baseline,2),rating_before=baseline,rating_after=after,potential=potential)
                item.pop("_rank",None);selected.append(item)
            except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as exc:
                result["gain_skipped"]+=1
                if len(warnings)<3:warnings.append(str(exc)[:150])
                if engine and engine.process.poll() is not None:
                    result["gain_truncated"]=True;break
        # Engine.__exit__ closes stdin; a killed worker may have a broken pipe.
    selected.sort(key=lambda x:(-x["rating_gain"],-x["estimate"]["maps"],x["chart"]["chart_id"],x["chart"]["analysis_rate"]))
    unique=[];seen=set()
    for item in selected:
        key=item["chart"]["chart_key"]
        if key in seen:continue
        seen.add(key);unique.append(item)
    result["gain_truncated"]=result["gain_truncated"] or result["gain_evaluated"]<result["gain_candidates"]
    result.update(total=len(unique),items=unique[a["offset"]:a["offset"]+a["limit"]],capped=result["gain_truncated"],cap=limit)
    if warnings:result["gain_warning"]="; ".join(filter(None,[result["gain_warning"],*warnings]))
    if not unique:result["reason"]="No positive rating gain in the evaluated shortlist; try another interval or skill"
    return result
