"""Display-only native score judgments and recorded V2 offset plot.

Source: pinned Etterna HighScore.cpp, Replay.cpp, RageUtil.h and Rebirth
offsetplot.lua. No scoring/eligibility changes. Coordinates are native rows
(48 per beat), not estimated song seconds.
"""
import math
from pathlib import Path
from .profile import read_profile
from .replay_audit import read_text

NAMES=("W1","W2","W3","W4","W5","Miss")
MAX_EVENTS=100000

def native_summary(score):
    def count(d,k):
        v=d.get(k)
        return v if type(v) is int and v>=0 else None
    return {"counts":[count(score.tap_scores,k) for k in NAMES],
            "normalized":[count(score.normalized_tap_scores,k) for k in NAMES],
            "held":count(score.hold_scores,"Held"),"let_go":count(score.hold_scores,"LetGo"),
            "hold_missed":count(score.hold_scores,"Missed"),"mines":count(score.tap_scores,"HitMine"),
            "wife":score.wife_score,"wife_version":score.wife_version,"judge_scale":score.judge_scale}

def wife3(ms):
    # Native J4 curve; double precision evaluation of the documented curve.
    x=abs(ms)
    if x<=5:return 2.
    if x<=65:return 2*math.erf((65-x)/22.7)
    if x<=180:return (x-65)*-5.5/115
    return -5.5

def classify(ms):
    return next((i for i,v in enumerate((22.5,45,90,135,180)) if abs(ms)<=v),5)

def parse_v2(text):
    events=[];heads=set();counts=[0]*6;drops=mines=0
    for line in text.splitlines():
        a=line.split()
        if not a:raise ValueError("Empty V2 record")
        if a[0]=="H":
            if len(a) not in (3,4):raise ValueError("Invalid hold record")
            row,lane=int(a[1]),int(a[2])
            if len(a)==4:int(a[3])
            event=[row,None,lane,6,-4.5];drops+=1
        else:
            if len(a) not in (3,4):raise ValueError("Typed ReplaysV2 required")
            row,offset,lane=int(a[0]),float(a[1]),int(a[2])
            typ=int(a[3]) if len(a)==4 else 1
            if not math.isfinite(offset):raise ValueError("Invalid replay offset")
            if typ==4:
                event=[row,None,lane,7,-7.];mines+=1
            elif typ in (1,2,5):
                if (row,lane) in heads:raise ValueError("Duplicate replay head")
                heads.add((row,lane))
                ms=offset*1000
                j=5 if offset==1 else classify(ms)
                counts[j]+=1
                event=[row,None if offset==1 else ms,lane,j,wife3(ms)]
            else:raise ValueError("Unsupported replay note type")
        if row<0 or not 0<=lane<4:raise ValueError("Invalid 4K replay coordinate")
        events.append(event)
        if len(events)>MAX_EVENTS:raise ValueError("Replay exceeds display event limit")
    if not heads:raise ValueError("No recorded tap/hold-head/lift judgments")
    events.sort(key=lambda e:(e[0],e[2],e[3]))
    return events,counts,drops,mines

def detail(root,profile,play):
    # New publications carry native summary; old publications can read the
    # original XML entry on demand with score identity and saved metadata checks.
    native=play.get("native_judgments")
    if native is None:
        if not profile:return {"native":None,"events":[],"reason":"Native profile path unavailable","complete":False}
        try:
            scores,_=read_profile(Path(profile))
            score=next((s for s in scores if s.score_key==play["score_key"]),None)
            if not score or (score.chart_key,score.rate,score.date_time,score.wife_score)!=(play["chart_key"],play["rate"],play["date_time"],play.get("wife_original")):
                raise ValueError("Saved score differs from published score")
            native=native_summary(score)
        except (OSError,ValueError,KeyError) as e:
            return {"native":None,"events":[],"reason":str(e),"complete":False}
    out={"native":native,"events":[],"complete":False,"reason":None}
    try:
        key=play["score_key"]
        if not key or key in (".","..") or "/" in key or "\\" in key or Path(key).name!=key:raise ValueError("Invalid ScoreKey")
        if not root:raise ValueError("Native installation unavailable")
        save=Path(root).resolve()/"Save"
        directory=(save/"ReplaysV2").resolve()
        path=(directory/key).resolve()
        if not path.is_relative_to(save.resolve()) or path.parent!=directory:raise ValueError("Replay outside Save")
        events,counts,drops,mines=parse_v2(read_text(path))
        expected=native["normalized"]
        if native["judge_scale"]==1 and any(x is None for x in expected):expected=native["counts"]
        hold_counts=(native["let_go"],native["hold_missed"])
        complete=(counts==expected and all(x is not None for x in hold_counts)
                  and drops==sum(hold_counts) and mines==native["mines"])
        # V2 has no identity header. Matching native totals is a coverage
        # check, not a proof of exact chart geometry or physical input.
        out.update(events=events,complete=complete,reason=None if complete else
                   "Replay totals differ from saved native judgments; section values describe recorded events only.")
    except (OSError,ValueError,KeyError,OverflowError) as e:
        out["reason"]="Replay unavailable: "+str(e)
    return out
