"""Compact, publication-time statistics from native and validated replay evidence."""
from collections import Counter
from datetime import datetime, timedelta
import math
import json
import re

# Explicit gameplay allowlist; unknown and cosmetic tokens are never guessed.
GAMEPLAY_MODS = (
    "Mirror", "Left", "Right", "Shuffle", "SoftShuffle", "SuperShuffle",
    "NoMines", "NoHolds", "NoRolls", "NoJumps", "NoHands", "NoQuads",
    "NoStretch", "Little", "Wide", "Big", "Quick", "BMRize", "Skippy",
    "Mines", "AttackMines", "Echo", "Stomp", "Planted", "Floored", "Twister",
    "HoldsToRolls", "NoLifts", "NoFakes", "Autoplay", "FailOff",
    "FailImmediateContinue", "FailAtEnd",
)
MOD_NAMES = {m.casefold(): m for m in GAMEPLAY_MODS}
SKILLS = ("Stream", "Jumpstream", "Handstream", "Stamina", "JackSpeed", "Chordjack", "Technical")
SESSION_GAP_SECONDS = 30 * 60
W1 = (0, 300, 300, 200, 100, 50, 0)
W2 = (0, 305, 300, 200, 100, 50, 0)


def modifier_set(value):
    if not isinstance(value, str):
        return None
    # Native modifier strings are comma-separated; only exact enabled tokens.
    result = set()
    for token in value.split(","):
        token = token.strip().casefold()
        token = re.sub(r"^100%\s+", "", token)
        if token in MOD_NAMES:
            result.add(MOD_NAMES[token])
    return result


def timestamp(value):
    if not isinstance(value, str) or not re.match(r"^\d{4}-\d\d-\d\d[ T]\d\d:\d\d", value):
        return None
    try:
        # Preserve the wall-clock time recorded in the local profile.
        return datetime.fromisoformat(value).replace(tzinfo=None)
    except ValueError:
        return None


def duration(value):
    return float(value) if type(value) in (int, float) and math.isfinite(value) and 0 < value <= 86400 else None


def judgment_counts(sim):
    """Accept counts only after caller validates the primary side with accuracy_for."""
    if not isinstance(sim, dict):
        return None
    c = sim.get("counts")
    if not isinstance(c, list) or len(c) != 7 or any(type(n) is not int or n < 0 for n in c) or c[0] or not sum(c):
        return None
    if sim.get("total_judgments") != sum(c):
        return None
    # Both worker fields are the respective weights on this same judgment vector.
    for weights, field in ((W1, "accuracy_v1_percent"), (W2, "accuracy_v2_percent")):
        expected = 100 * sum(n*w for n,w in zip(c,weights)) / (max(weights)*sum(c))
        actual = sim.get(field)
        if type(actual) not in (int,float) or not math.isfinite(actual) or abs(actual-expected) > 1e-8:
            return None
    return c


def session_summary(dated):
    # Approximate native DateTime as score completion. Where the duration is
    # unavailable use the observed timestamp for grouping, not a fabricated
    # duration. Duration statistics require a duration for the first score.
    groups = []
    for end, seconds in sorted(dated, key=lambda x: x[0]):
        start = end - timedelta(seconds=seconds) if seconds is not None else end
        if not groups or (start-groups[-1]["end"]).total_seconds() > SESSION_GAP_SECONDS:
            groups.append({"start":start,"end":end,"plays":1,"known_start":seconds is not None})
        else:
            g = groups[-1]
            g["plays"] += 1
            if start < g["start"]:
                g["start"] = start
                g["known_start"] = seconds is not None
            g["end"] = max(g["end"],end)
    spans = [(max(0,(g["end"]-g["start"]).total_seconds()),g) for g in groups if g["known_start"]]
    longest = max(spans,key=lambda x:x[0],default=None)
    return {"total":len(groups),"dated_plays":len(dated),"duration_sessions":len(spans),
            "avg_seconds":sum(s for s,_ in spans)/len(spans) if spans else None,
            "avg_plays":len(dated)/len(groups) if groups else None,
            "longest": {"seconds":longest[0],"plays":longest[1]["plays"],
                        "day":longest[1]["start"].date().isoformat()} if longest else None,
            "gap_minutes":SESSION_GAP_SECONDS//60}


def insights(rows):
    skill_counts, mods, weekdays = Counter(), Counter(), Counter()
    hours = [0]*24
    dated = []
    mod_sample = 0
    judged = 0
    counts = [0]*7
    for row in rows:
        skill = row.get("dominant")
        if skill in SKILLS:
            skill_counts[skill] += 1
        ts = timestamp(row.get("date_time"))
        if ts is not None:
            hours[ts.hour] += 1
            weekdays[ts.weekday()] += 1
            dated.append((ts,duration(row.get("played_seconds"))))
        used = modifier_set(row.get("modifiers"))
        if used is not None:
            mod_sample += 1
            mods.update(used)
        c = row.get("insight_judgments")
        if c is not None:
            judged += 1
            counts = [a+b for a,b in zip(counts,c)]
    analyzed = sum(skill_counts.values())
    top = sorted(skill_counts.items(),key=lambda x:(-x[1],SKILLS.index(x[0])))[:5]
    topmods = sorted(mods.items(),key=lambda x:(-x[1],x[0].casefold()))[:4]
    total = sum(counts)
    return {
        "diet":{"analyzed":analyzed,"rows":[{"skill":s,"plays":n,"pct":100*n/analyzed} for s,n in top]},
        "rhythm":{"sample":len(dated),"hours":hours,
                  "peak_hour":max(range(24),key=lambda h:hours[h]) if dated else None,
                  "peak_weekday":min(weekdays,key=lambda d:(-weekdays[d],d)) if weekdays else None},
        "mods":{"sample":mod_sample,"rows":[{"mod":m,"plays":n,"pct":100*n/mod_sample} for m,n in topmods]},
        "sessions":session_summary(dated),
        "judgements":{"plays":judged,"events":total,
                      "max_ratio":counts[1]/counts[2] if counts[2] else None,
                      "miss_per_1k":1000*counts[6]/total if total else None,
                      "accuracy_v1":100*sum(n*w for n,w in zip(counts,W1))/(300*total) if total else None,
                      "accuracy_v2":100*sum(n*w for n,w in zip(counts,W2))/(305*total) if total else None},
    }


# 6N.7: read-only personal evidence. Separate from native/Dan rating formulas.
PERSONAL_POLICY="personal-best-envelope-v1"
RECENT_DAYS=180
HALF_LIFE_DAYS=90
MIN_MAPS=5
RATE_BANDS=("slow","base","fast")
DAN_POOLS=("rc","ln","hybrid_rc","hybrid_ln","speed","stamina","jack","tech")

def model_number(value):
    return type(value) in (int,float) and math.isfinite(value)

def model_rate(rate):
    if not model_number(rate) or not .7<=rate<=2:return None
    return "slow" if rate<.95 else "fast" if rate>1.05 else "base"

def clean_model_score(p):
    # Only linked source identities; deduplicate by ChartKey for independent
    # sample counts. Do not treat an ambiguous replay trial as source proof.
    if not p.get("library_id") or not p.get("chart_key") or not p.get("score_key"):return False
    if p.get("status")=="simulated_ambiguous_variant" or p.get("wife_grade")=="F" or str(p.get("grade") or "").casefold().endswith("failed"):return False
    mods=modifier_set(p.get("modifiers"))
    if mods is None or mods-{"Mirror"}:return False
    return model_rate(p.get("rate")) is not None

def model_dan_accuracy(p,side):
    # Published side judgments already passed accuracy_for; independently
    # check their inventory before using them. Never use primary v1/v2 fields
    # as the accuracy of a secondary Hybrid side.
    if p.get("status")!="simulated" or side not in (p.get("dan_sides") or []):return None
    c=(p.get("side_judgments") or {}).get(side)
    n=p.get("note_count");h=p.get("holds")
    if (not isinstance(c,list) or len(c)!=7 or any(type(x) is not int or x<0 for x in c)
        or c[0] or type(n) is not int or n<=0 or type(h) is not int or not 0<=h<=n
        or sum(c)!=n+(h if side=="ln" else 0)):return None
    w=W1 if side=="rc" else W2
    return sum(x*y for x,y in zip(c,w))/(max(w)*sum(c))

def weighted_quantile(samples,q):
    rows=sorted((x["accuracy"],x["weight"]) for x in samples)
    target=q*sum(w for _,w in rows);seen=0
    for value,w in rows:
        seen+=w
        if seen>=target:return value
    return rows[-1][0]

def best_distinct(rows,field):
    selected={}
    for p in rows:
        key=p["chart_key"];old=selected.get(key)
        rank=(p[field],p["weight"],p["score_key"])
        if old is None or rank>(old[field],old["weight"],old["score_key"]):selected[key]=p
    return list(selected.values())

def model_curve(rows,width):
    # Each difficulty/rate cell receives at most one PB from a given ChartKey,
    # not one vote per retry or duplicate map. The curve is an observed best
    # envelope, not the probability that a first attempt will succeed.
    groups={}
    for p in rows:
        index=math.floor(p["difficulty"]/width)
        groups.setdefault(index,[]).append(p)
    result=[]
    for i,group in sorted(groups.items()):
        sample=best_distinct(group,"accuracy");n=len(sample)
        row={"lower":i*width,"upper":(i+1)*width,"maps":n,"observations":len(group),
             "observed_min":min(x["difficulty"] for x in sample),
             "observed_max":max(x["difficulty"] for x in sample),
             "q25":None,"median":None,"q75":None,
             "confidence":"high" if n>=20 else "moderate" if n>=MIN_MAPS else "insufficient"}
        if n>=MIN_MAPS:
            row.update(q25=weighted_quantile(sample,.25),median=weighted_quantile(sample,.5),q75=weighted_quantile(sample,.75))
        result.append(row)
    return result

def describe_pool(rows,width):
    from statistics import median
    top=sorted(best_distinct(rows,"strength"),key=lambda x:(-x["strength"],-x["weight"],x["score_key"]))[:15]
    return {"observations":len(rows),"maps":len({x["chart_key"] for x in rows}),
            "anchor":median(x["difficulty"] for x in top) if len(top)>=MIN_MAPS else None,
            "anchor_maps":len(top),"curve":model_curve(rows,width),
            "by_rate":{band:model_curve([x for x in rows if x["rate_band"]==band],width) for band in RATE_BANDS}}

def estimate_personal(pool,difficulty,rate):
    # Explicitly local empirical estimates; no extrapolation or mixing of
    # rate bands, native skillsets, RC/LN, or Hybrid secondary metrics.
    band=model_rate(rate)
    if band is None or not model_number(difficulty):return None
    for row in pool["by_rate"].get(band,[]):
        if (row["median"] is not None and row["lower"]<=difficulty<row["upper"]
            and row["observed_min"]<=difficulty<=row["observed_max"]):
            return {k:row[k] for k in ("maps","q25","median","q75","confidence","observed_min","observed_max")}
    return None

def build_personal_model(plays):
    rows=[p for p in plays if clean_model_score(p)]
    dated=[(p,timestamp(p.get("date_time"))) for p in rows]
    dated=[(p,t) for p,t in dated if t is not None]
    anchor=max((t for _,t in dated),default=None)
    native={s:[] for s in ("Overall",*SKILLS)}
    dan={s:[] for s in DAN_POOLS}
    history={}
    recent=0;native_count=0;dan_count=0
    for p,t in dated:
        age=(anchor-t).total_seconds()/86400
        is_recent=age<=RECENT_DAYS
        recent+=is_recent
        rate=p["rate"];band=model_rate(rate)
        weight=2**(-age/HALF_LIFE_DAYS)
        base={"chart_key":p["chart_key"],"chart_id":p["library_id"],"score_key":p["score_key"],
              "date_time":p["date_time"],"rate":rate,"rate_band":band,"weight":weight}
        wife=p.get("wife");ssr=p.get("ssr");values=p.get("msds") or {}
        valid_native=model_number(wife) and 0<=wife<=1 and model_number(ssr) and ssr>0
        if valid_native:
            # Exact-rate PBs for Improve PB, never merge near rates.
            key=(p["library_id"],rate)
            h=history.setdefault(key,{"chart_id":p["library_id"],"rate":rate,"attempts":0,"best_wife":None,"best_ssr":None,"last_play":None})
            h["attempts"]+=1
            if h["best_wife"] is None or (wife,ssr,p["score_key"])>(h["best_wife"]["wife"],h["best_wife"]["ssr"],h["best_wife"]["score_key"]):
                h["best_wife"]={"wife":wife,"ssr":ssr,"score_key":p["score_key"],"date_time":p["date_time"]}
            if h["best_ssr"] is None or (ssr,wife,p["score_key"])>(h["best_ssr"]["ssr"],h["best_ssr"]["wife"],h["best_ssr"]["score_key"]):
                h["best_ssr"]={"wife":wife,"ssr":ssr,"score_key":p["score_key"],"date_time":p["date_time"]}
            h["last_play"]=max(h["last_play"] or p["date_time"],p["date_time"])
            if is_recent:
                native_count+=1
                for skill in dict.fromkeys(("Overall",p.get("dominant"))):
                    if skill not in native:continue
                    difficulty=values.get(skill);strength=(p.get("ssrs") or {}).get(skill)
                    if skill=="Overall":strength=ssr
                    if model_number(difficulty) and difficulty>0 and model_number(strength) and strength>0:
                        native[skill].append(dict(base,difficulty=difficulty,strength=strength,accuracy=wife))
        if not is_recent:continue
        for side in ("rc","ln"):
            acc=model_dan_accuracy(p,side)
            detail=(p.get("dan_detail") or {}).get(side) or {}
            raw=detail.get("raw");credit=detail.get("credit");od=p.get("od");cat=p.get("category")
            if (acc is None or not model_number(raw) or not model_number(od) or not 0<=od<=10
                or cat not in ("rice","ln","hybrid") or cat!="hybrid" and side!=("rc" if cat=="rice" else "ln")):continue
            # A high raw chart is not equivalent to a strong clear. Use
            # actual credited strength for anchors; otherwise the accuracy
            # observations remain usable but cannot create a credit anchor.
            item=dict(base,difficulty=raw,strength=credit if model_number(credit) else -1e9,accuracy=acc,credited=model_number(credit),od=od)
            pool="hybrid_"+side if cat=="hybrid" else side
            dan[pool].append(item);dan_count+=1
            if cat=="rice" and side=="rc":
                tiles=p.get("dan_tiles") or []
                if tiles and tiles[0] in DAN_POOLS[4:]:dan[tiles[0]].append(item)
    native_summary={s:describe_pool(pool,2) for s,pool in native.items()}
    dan_summary={}
    for s,pool in dan.items():
        value=describe_pool(pool,1)
        credited=[p for p in pool if p["credited"]]
        anchor_data=describe_pool(credited,1)
        value.update(anchor=anchor_data["anchor"],anchor_maps=anchor_data["anchor_maps"],credited_maps=anchor_data["maps"])
        dan_summary[s]=value
    return {"policy":PERSONAL_POLICY,"as_of":anchor.isoformat() if anchor else None,
            "recent_days":RECENT_DAYS,"half_life_days":HALF_LIFE_DAYS,
            "total_plays":len(plays),"eligible_dated_plays":len(dated),"recent_plays":recent,
            "native_observations":native_count,"dan_side_observations":dan_count,
            "native":native_summary,"dan":dan_summary,"pb":history}

def personal_model_query(db,args):
    # Pure derivation from one immutable published score snapshot. No
    # persistent model DB, external population data, or changes to ratings.
    if set(args)-{"chart_id","difficulty","rate","pool","mode"}:raise ValueError("Invalid model request")
    rows=[]
    for payload,cid in db.execute("SELECT p.payload,pc.chart_id FROM plays p JOIN play_charts pc ON p.score_key=pc.score_key"):
        p=json.loads(payload)
        if p.get("library_id")!=cid:p["library_id"]=None
        rows.append(p)
    # Keep the denominator meaningful even when source linkage is incomplete.
    model=build_personal_model(rows)
    model["linked_plays"]=model["total_plays"]
    model["total_plays"]=db.execute("SELECT count(*) FROM plays").fetchone()[0]
    history=model.pop("pb")
    model["pb_combinations"]=len(history)
    if "chart_id" in args:
        cid=args["chart_id"]
        if not isinstance(cid,str) or re.fullmatch("[0-9a-f]{64}",cid) is None:raise ValueError("Invalid chart ID")
        model["chart_history"]=sorted([v for (key,_),v in history.items() if key==cid],key=lambda x:x["rate"])
    if any(k in args for k in ("difficulty","pool","mode","rate")):
        mode=args.get("mode");pool=args.get("pool")
        if mode not in ("native","dan") or pool not in model[mode]:raise ValueError("Invalid model pool")
        model["estimate"]=estimate_personal(model[mode][pool],args.get("difficulty"),args.get("rate"))
    return model
