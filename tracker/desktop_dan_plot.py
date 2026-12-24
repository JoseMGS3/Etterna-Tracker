"""On-demand display-only reconstruction of the published Dan judgments.

Use ordinary geometry or independently verified cached OSU geometry. Never infer note positions from aggregate
counts, never replace published ratings, and refuse unmatched reconstructions.
"""
from bisect import bisect_left
import json
import math
from pathlib import Path
import subprocess
from types import SimpleNamespace
from .charts import build_index,normalize
from .chart_variant import variant_key
from .replay_geometry import full_geometry,validate_full_markers
from .replay_clock import clock_residuals
from .replay_events import load_input_timeline,canonicalize_cross_lane_order
from .replay_judge import prepare_request,UPSTREAM_REV
from .replay_transform import mirror_enabled, mirrored_geometry
from .__main__ import replay_paths
from .incremental_store import file_hash
from .bundled_runtime import node_binary,child_flags

SCRIPT=Path(__file__).resolve().parents[1]/"scripts/desktop-dan-plot.mjs"

def validate_trace(trace,request,expected):
    if trace.get("revision")!=UPSTREAM_REV or trace.get("mode")!=("stable" if request["chart_category"]=="rice" else "stable-scorev2"):
        raise ValueError("Dan reference mode differs")
    counts=trace.get("counts")
    if counts!=expected:raise ValueError("Reconstructed counts differ from published Dan judgments")
    events=trace.get("events")
    if not isinstance(events,list) or len(events)>100000:raise ValueError("Trace exceeds display limit")
    actual=[0]*7;seen=set()
    for e in events:
        i,j,k=e["index"],e["judgment"],e["kind"]
        if type(i) is not int or not 0<=i<len(request["notes"]) or type(j) is not int or not 1<=j<=6:
            raise ValueError("Invalid Dan event")
        hold=request["notes"][i][2] is not None
        allowed=("hold-combined",) if hold and trace["mode"]=="stable" else ("hold-head","hold-tail") if hold else ("note",)
        if k not in allowed or (i,k) in seen:raise ValueError("Invalid Dan event components")
        seen.add((i,k));actual[j]+=1
        for field in ("offset","time","note_time","head_offset","tail_offset","release_time","tail_time","body_break"):
            value=e.get(field)
            if value is not None and (type(value) not in (int,float) or not math.isfinite(value)):raise ValueError("Invalid Dan timing")
    total=sum(2 if n[2] is not None and trace["mode"]!="stable" else 1 for n in request["notes"])
    if actual!=counts or len(seen)!=total:raise ValueError("Dan trace coverage differs")
    return trace

# Only used by the display trace. A simulator timestamp is not necessarily
# an observed input (for example an initialized zero on a missed head).
# Do not infer a release from the nearest key-up or from the scored offset.
RELEASE_EPSILON_MS=1e-6

def release_evidence(request,trace):
    """Annotate the reference's association with physical key-up evidence.

    Use the same song clock conversion as desktop-dan-plot.mjs. Keep raw
    release_time, judgments and scored offsets unchanged. Accept a genuine
    timestamp of zero if it is supported by a matching key-up and note
    timing. An unmatched/implausibly early timestamp is not an offset.
    """
    releases=[[] for _ in range(4)]
    for event in request["events"]:
        if not event["is_press"]:
            releases[event["column"]].append(
                (event["song_seconds"]+request["global_offset"]*request["rate"])*1000)
    for times in releases:times.sort()
    # The reference windows are already in song-clock milliseconds.
    window=(trace.get("windows") or {}).get("miss")
    if type(window) not in (int,float) or not math.isfinite(window) or window<0:window=0.
    out=[]
    for e in trace["events"]:
        lane,start,tail=request["notes"][e["index"]]
        raw=e.get("release_time")
        status="not_applicable" if tail is None else "unavailable"
        offset=None
        if tail is not None and raw is not None:
            if raw<start-window-RELEASE_EPSILON_MS:status="before_head"
            else:
                times=releases[lane]
                i=bisect_left(times,raw-RELEASE_EPSILON_MS)
                if i<len(times) and abs(times[i]-raw)<=RELEASE_EPSILON_MS:
                    status="matched";offset=raw-tail
                else:status="unmatched"
        out.append(dict(e,release_evidence=status,recorded_release_offset=offset))
    return out

def plot_geometry(root,chart,timeline,play,*,mirror=False):
    """Replay a verified cached OSU geometry path without guessing note types.

    Older publications omit geometry_policy. Permit the exact cached
    fallback only for the known ordinary parser rejection; all native
    source, typed inventory and clock gates still apply.
    """
    from .replay_cached_timing import POLICY,prepare_cached_geometry,verify_cached_replay
    policy=play.get("geometry_policy")
    if mirror or policy!=POLICY:
        try:
            return full_geometry(chart)
        except ValueError as exc:
            if (mirror or policy is not None or chart.get("format")!="osu"
                    or str(exc)!="unsupported osu object type"):
                raise
    if chart.get("format")!="osu":
        raise ValueError("Cached OSU geometry requires an OSU source")
    source_rows=play.get("cached_osu_source_rows")
    candidate,proof=prepare_cached_geometry(root,chart,source_rows=source_rows is True)
    try:
        verify_cached_replay(timeline,candidate,proof)
    except ValueError as exc:
        if (source_rows is not None or proof.get("precision_recovery") or
                not proof.get("source_playback_head_row_difference") or
                str(exc) not in ("alternate osu press reference differs",
                                 "alternate osu miss reference differs")):
            raise
        candidate,proof=prepare_cached_geometry(root,chart,source_rows=True)
        verify_cached_replay(timeline,candidate,proof)
    return candidate


def detail(root,play,side,upstream):
    if side not in ("rc","ln"):raise ValueError("Invalid Dan side")
    display=(play.get("display_simulations") or {}).get(side)
    expected=(play.get("side_judgments") or {}).get(side)
    od=play.get("od")
    scope="verified"
    if not expected and isinstance(display,dict):
        scope=display.get("scope")
        if scope not in ("simulation_only","diagnostic"):
            raise ValueError("Unknown simulation display scope")
        expected=display.get("counts")
        od=display.get("od")
    allowed=("diagnostic_simulated","simulated") if scope=="diagnostic" else ("simulated",)
    if not expected or play.get("status") not in allowed or not play.get("variant_key"):
        raise ValueError("No unambiguous published simulation source for this side")
    if not root or not upstream:raise ValueError("Configure the native installation and Mania Hub reference")
    root=Path(root).resolve()
    matches=[]
    for entry in build_index(root).get(play["chart_key"],[]):
        try:
            if not Path(entry.path).resolve(strict=True).is_relative_to(root/"Songs"):continue
            chart=normalize(entry)
            if variant_key(chart["file_sha256"],chart["chart_index"])==play["variant_key"]:matches.append(chart)
        except (OSError,ValueError,KeyError,TypeError):continue
    if not matches:raise ValueError("Published source variant not found in native cache")
    chart=matches[0]
    paths=replay_paths(root,play["score_key"])
    path=paths.get("InputDataCompressed") or paths.get("InputData")
    if not path:raise ValueError("Physical InputData unavailable")
    path=Path(path).resolve(strict=True)
    if not path.is_relative_to(root/"Save"):raise ValueError("InputData outside Save")
    sha=file_hash(path)
    score=SimpleNamespace(score_key=play["score_key"],chart_key=play["chart_key"],rate=play["rate"])
    timeline=load_input_timeline(path,score,compressed=bool(paths.get("InputDataCompressed")))
    if play.get("r41_diagnostic"):
        if scope!="diagnostic" or play["status"]!="diagnostic_simulated" or play.get("geometry_transform"):
            raise ValueError("Unexpected diagnostic replay scope")
        from .replay_r41 import reconstruct
        timeline,geometry,clock,proof=reconstruct(root,timeline,chart,play.get("modifiers"))
        if proof!=play["r41_diagnostic"]:
            raise ValueError("Diagnostic replay evidence changed")
    else:
        timeline=canonicalize_cross_lane_order(timeline)
        mirror=mirror_enabled(play.get("modifiers"),timeline.header.modifiers)
        geometry=plot_geometry(root,chart,timeline,play,mirror=mirror)
        if mirror:
            if play.get("geometry_transform")!="mirror_4k_v1":
                raise ValueError("Mirror simulation has no verified transform evidence")
            geometry=mirrored_geometry(geometry)
        elif play.get("geometry_transform"):
            raise ValueError("Published geometry transform differs")
        validate_full_markers(timeline,geometry)
        clock=clock_residuals(timeline,geometry.anchors,mine_rows=geometry.mines,lift_rows=geometry.lifts)
    request=prepare_request(timeline,geometry.notes,od,clock,chart_category="rice" if side=="rc" else "ln",profile_modifiers=play.get("modifiers"))
    # Use a distinct trace worker; the normal scoring worker and its caches
    # are not modified. Comparison is against the currently published side.
    run=subprocess.run([node_binary(),str(SCRIPT),str(upstream)],input=json.dumps(request,allow_nan=False),
        capture_output=True,text=True,encoding="utf-8",timeout=45,check=True,**child_flags())
    trace=validate_trace(json.loads(run.stdout),request,expected)
    if file_hash(path)!=sha or file_hash(Path(chart["path"]))!=chart["file_sha256"]:raise ValueError("Replay or chart changed during trace")
    # Plot by chart song-clock milliseconds, preserving negative origins.
    events=[]
    for e in release_evidence(request,trace):
        n=geometry.notes[e["index"]]
        events.append({**e,"lane":n[0],"start_ms":n[1],"end_ms":n[2]})
    events.sort(key=lambda e:(e["note_time"],e["lane"],e["index"]))
    return {**trace,"events":events,"side":side,"od":od,"rate":play["rate"],"complete":True,"scope":scope}
