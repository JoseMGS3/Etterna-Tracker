"""R26 feature and replay interval helpers; exact R25 legacy cache migration."""
from bisect import bisect_right
from collections import defaultdict
import json
import math
from statistics import mean
from pathlib import Path
from tracker.incremental_store import file_hash
from .native_mina_leoblack import canonical
from .native_mina_export import digest

NAMES=("Stream","Rolls","Trills","Minitrills","Chordstream","Handstream","Split Trill","Jumptrill",
       "Jumpstream","Jacks","Longjacks","Quadstream","Gluts","Chordjacks","Minijacks")

def restore_r25(features):
    # R25 hashed integer histogram keys BEFORE serialization; sorting after
    # reading JSON compares lexicographic strings. Restore only known bins.
    f=json.loads(json.dumps(features,allow_nan=False))
    for p in f["patterns"]["patterns"].values():
        b=p["bins"]
        if any(str(int(k))!=k or int(k)<0 for k in b):raise ValueError("Invalid R25 BPM bin")
        p["bins"]={int(k):v for k,v in b.items()}
    return f

def load_r25(path,expected_sha,identity):
    if file_hash(path)!=expected_sha:raise ValueError("Original R25 feature file differs")
    raw=json.loads(path.read_text(encoding="utf-8"))
    if raw["kind"]!="native527_temporal_history_v1" or raw["passed"] is not True or raw["feature_identity"]!=identity:
        raise ValueError("R25 feature identity differs")
    corrected=0;out={}
    for k,e in raw["cells"].items():
        f=e["features"];same=digest(canonical(f))==e["payload_sha256"]
        restored=restore_r25(f)
        if digest(canonical(restored))!=e["payload_sha256"]:raise ValueError("R25 original payload hash differs")
        corrected+=not same
        out[k]=e  # Original JSON string keys, no mutation, verified by restored hash.
    return out,corrected

def union(intervals):
    out=[]
    for a,b in sorted(intervals):
        if b<=a:continue
        if out and a<=out[-1][1]:out[-1]=(out[-1][0],max(out[-1][1],b))
        else:out.append((a,b))
    return out

def interval_groups(found,duration):
    groups=defaultdict(list)
    for p in found:
        name=p["name"]
        if name not in NAMES:raise ValueError("Unexpected 4K rice pattern subtype: "+name)
        a,b=max(0.,p["start_ms"]),min(duration,p["end_ms"])
        m=p["ms_per_beat"]
        if m<=0 or b<=a:continue
        bpm=60000./m
        if not math.isfinite(bpm):raise ValueError("Invalid detected BPM")
        # Matches can overlap across subtypes and BPM bins. Deduplicate only
        # inside a label, not across labels.
        key=(name,20*math.floor(bpm/20+.5),p["mixed"])
        groups[key].append((a,b))
    return {k:union(v) for k,v in sorted(groups.items())}

def vector(report,groups):
    d=report["duration_ms"];out=[]
    for name in NAMES:
        subset=[(k,iv) for k,iv in groups.items() if k[0]==name]
        present=union([x for _,iv in subset for x in iv])
        coverage=sum(b-a for a,b in present)/d
        # BPM statistics use union time within each bin; across bins they
        # need not be disjoint. Median/P90 are descriptive detection weights.
        weights=defaultdict(float)
        for k,iv in subset:weights[k[1]]+=sum(b-a for a,b in iv)
        total=sum(weights.values())
        def q(p):
            acc=0.
            for bpm,w in sorted(weights.items()):
                acc+=w
                if acc>=total*p:return bpm
            return 0
        out.extend((coverage,math.log1p(q(.5)) if total else 0.,math.log1p(q(.9)) if total else 0.))
    return out

def replay_bins(heads,anchors,groups,first,rate):
    # Input replay event type 5 denotes a recorded miss. Each label uses
    # half-open union intervals, so a head is counted at most once per label.
    ordered=sorted((anchors[k]*1000/rate-first,e[3]==5) for k,e in heads.items())
    times=[t for t,_ in ordered];prefix=[0]
    for _,miss in ordered:prefix.append(prefix[-1]+int(miss))
    from bisect import bisect_left
    result=[]
    for (name,bpm,mixed),ivs in groups.items():
        n=m=0
        for a,b in ivs:
            i,j=bisect_left(times,a),bisect_left(times,b)
            n+=j-i;m+=prefix[j]-prefix[i]
        if n:result.append({"pattern":name,"bpm_bin":bpm,"mixed":mixed,"heads":n,"misses":m})
    return result

def curves(rows):
    grouped=defaultdict(lambda:defaultdict(lambda:[0,0,0]))
    for r in rows:
        for b in r["bins"]:
            k=(b["pattern"],b["bpm_bin"],b["mixed"])
            v=grouped[k][r["chart_key"]];v[0]+=b["heads"];v[1]+=b["misses"];v[2]+=1
    out=[]
    for (pattern,bpm,mixed),bykey in sorted(grouped.items()):
        n=sum(x[0] for x in bykey.values());m=sum(x[1] for x in bykey.values())
        out.append({"pattern":pattern,"bpm_bin":bpm,"mixed":mixed,"independent_keys":len(bykey),"scores":sum(x[2] for x in bykey.values()),
                    "heads":n,"misses":m,"pooled_miss_share":m/n,
                    "chart_balanced_miss_share":mean(x[1]/x[0] for x in bykey.values()),"min_support":len(bykey)>=20 and n>=1000})
    return out
