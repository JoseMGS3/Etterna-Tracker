"""Independent post-conflict suffix, never a full historical replay."""
import math
from dataclasses import replace
from .replay_events import inspect_timeline
from .replay_clock import clock_residuals
from .replay_judge import prepare_request


def neutral_suffix(timeline):
    """Only a single file-order time inversion and a real neutral boundary."""
    events=timeline.events
    bad=[i for i in range(1,len(events)) if events[i].song_seconds<events[i-1].song_seconds]
    if len(bad)!=1:
        raise ValueError("suffix requires exactly one time inversion")
    before=inspect_timeline(timeline,4)
    if any(before[k] for k in ("duplicate_presses","orphan_releases","outside_columns",
                               "outside_marker_columns","held_at_end")):
        raise ValueError("file-order input state not complete")
    down=set()
    latest=-math.inf
    for i,e in enumerate(events,1):
        latest=max(latest,e.song_seconds)
        if e.is_press: down.add(e.column)
        else: down.remove(e.column)
        if i>bad[0] and i<len(events) and not down:
            # Require the first retained event to be after every omitted
            # timestamp, even if the clock jumped backwards across a chord.
            if events[i].song_seconds<latest:
                continue
            candidate=replace(timeline,events=events[i:])
            d=inspect_timeline(candidate,4)
            if any(d[k] for k in ("backwards_events","duplicate_presses","orphan_releases",
                                  "outside_columns","outside_marker_columns","held_at_end")):
                continue
            return candidate,i,latest
    raise ValueError("no neutral chronological suffix")


def select_suffix_notes(notes,start,end,prefix_indices,guard):
    """Do not split holds at the start boundary or count a note twice."""
    if not all(math.isfinite(x) for x in (start,end,guard)) or guard<=0:
        raise ValueError("invalid suffix bounds")
    lower=start+guard
    # An omitted hold may extend into the resumed section. Exclude its
    # entire span and a further guard before resuming selected judgments.
    while True:
        crossing=[tail+guard for _,head,tail in notes
                  if tail is not None and head<lower<=tail]
        if not crossing:
            break
        lower=max(crossing)
    upper=end-guard
    used=set(prefix_indices)
    selected=[i for i,(_,head,tail) in enumerate(notes)
              if head>=lower and (head if tail is None else tail)<upper]
    if not selected:
        raise ValueError("no fully observable suffix notes")
    if used.intersection(selected):
        raise ValueError("prefix and suffix overlap")
    return selected,lower,upper


def diagnose_suffix(play,timeline,geometry,proof,verdict,row,prefix,judge):
    if (proof.get("policy")!="recorded_full_judgment_inventory_v1" or
            proof.get("recorded_heads")!=len(geometry.notes) or
            proof.get("source_heads")!=len(geometry.notes)):
        raise ValueError("suffix requires complete corroborated inventory")
    suffix,cut,latest=neutral_suffix(timeline)
    h=timeline.header
    guard=1000*max(1.,h.rate,1./h.rate)
    start=(max(latest,suffix.events[0].song_seconds)+h.global_offset*h.rate)*1000
    end=(suffix.events[-1].song_seconds+h.global_offset*h.rate)*1000
    initial=prefix["simulation"]["partial_note_indices"]
    indices,lower,upper=select_suffix_notes(geometry.notes,start,end,initial,guard)
    clock=clock_residuals(suffix,geometry.anchors,mine_rows=geometry.mines,lift_rows=geometry.lifts)
    request=prepare_request(suffix,geometry.notes,verdict["reference_od"],clock,
        chart_category=row["category"],profile_modifiers=play.get("modifiers"))
    request["partial_note_indices"]=indices
    simulation=judge.judge(request)
    counts=[a+b for a,b in zip(prefix["simulation"]["counts"],simulation["counts"])]
    total=sum(counts)
    return {"policy":"independent_neutral_suffix_v1","cut_event_index":cut,
            "retained_events":len(suffix.events),"guard_ms":guard,
            "selection_start_ms":lower,"selection_end_ms":upper,
            "prefix_heads":len(initial),"suffix_heads":len(indices),
            "combined_heads":len(initial)+len(indices),
            "source_heads":len(geometry.notes),
            "unobserved_heads":len(geometry.notes)-len(initial)-len(indices),
            "combined_counts":counts,"combined_judgments":total,
            "combined_accuracy_v1_percent":sum(c*w for c,w in zip(counts,(0,300,300,200,100,50,0)))/(300*total)*100,
            "combined_accuracy_v2_percent":sum(c*w for c,w in zip(counts,(0,305,300,200,100,50,0)))/(305*total)*100,
            "simulation":simulation,"timestamps_modified":0,"events_added":0,
            "full_attempt":False,"historical_performance_confirmed":False,
            "credit_eligible":False,"player_dan_credit":None}
