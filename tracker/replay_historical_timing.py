"""Historical replay candidates, never automatic player-credit evidence.

Etterna reference 2d706147cc4bcf95a8ceb24dc4f4129be207f803:
Steps.cpp FillStringWithBPMs; NotesLoaderSM.cpp ProcessBPMsAndStops;
Replay.cpp WriteReplayData; Player.cpp input recording before judgment.
No residual fitting, modified input times, or new judgments from V2.
"""
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import replace
import hashlib
import math
from pathlib import Path

from .replay_audit import read_text
from .replay_clock import clock_residuals
from .replay_geometry import simfile_objects, validate_full_markers
from .replay_native_row_offset import recover_native_row_offset, _all_references_match
from .replay_origin import clock_passes
from .replay_osu_clock import f32, osu_bpms, sections
from .vendor import chart_loader as loader
from .vendor.stepmania_timing import SSCWarpTiming, note_row, FAST_BPM_WARP


def _head_types(geometry, *, allow_unhit_mines=False):
    if (geometry.mines and not allow_unhit_mines) or geometry.rolls:
        raise ValueError("historical candidate requires tap/hold source")
    return {k: 2 if k in geometry.holds else 1 for k in geometry.anchors}


def _chart_key(geometry, bpms, *, lifts=False, include_mines=False):
    rows = {}
    for (col, row), kind in _head_types(geometry,allow_unhit_mines=include_mines).items():
        rows.setdefault(row, [0]*4)[col] = kind
    if include_mines:
        for col,row in geometry.mines:
            cells=rows.setdefault(row,[0]*4)
            if cells[col]:
                raise ValueError("mine overlaps source head")
            cells[col]=4
    if lifts:
        for col, row in geometry.lifts:
            cells = rows.setdefault(row, [0]*4)
            if cells[col]:
                raise ValueError("historical lift collision")
            cells[col] = 5
    ordered = sorted(bpms)
    if not ordered or ordered[0] != 0:
        raise ValueError("historical BPM origin missing")
    pieces = []
    for row, cells in sorted(rows.items()):
        bpm = bpms[ordered[bisect_right(ordered, row)-1]]
        effective = f32(f32(bpm / 60) * 60)
        pieces.append("".join(map(str, cells)) + str(int(f32(effective + f32(.374643)))))
    return "X" + hashlib.sha1("".join(pieces).encode("ascii")).hexdigest()


def read_score_v2(root, timeline):
    """Use only the score-key basename under the installation's Save."""
    key = timeline.header.score_key
    if not key or key in (".", "..") or Path(key).name != key or "/" in key or "\\" in key:
        raise ValueError("invalid V2 score key")
    directory = (Path(root).resolve() / "Save" / "ReplaysV2").resolve()
    path = (directory / key).resolve()
    if not path.is_relative_to(Path(root).resolve() / "Save") or path.parent != directory:
        raise ValueError("V2 path outside Save")
    return read_text(path)


def verify_v2_inventory(timeline, geometry, v2_text, *, allow_early_hold_overlap=False,
                        allow_unhit_mines=False):
    """Complete typed inventory, exact misses/H multiset and hit offsets.

    V2 has no identity header. Caller binds the file to the score key; its
    complete agreement with InputData and source is required. Miss sentinel
    1.000000 is corroboration, not a replacement for physical input.
    """
    source = _head_types(geometry,allow_unhit_mines=allow_unhit_mines)
    mine_release_refs=0
    if not source:
        raise ValueError("empty historical inventory")
    misses = Counter()
    presses = defaultdict(list)
    for event in timeline.events:
        if event.nearest_row < 0:
            continue
        key = event.column, event.nearest_row
        if allow_unhit_mines and event.note_type==4 and key in geometry.mines:
            if event.is_press:
                raise ValueError("unhit mine proof requires release-only references")
            mine_release_refs+=1
            continue
        if (source.get(key) != event.note_type or
                (event.note_type == 2 and event.note_subtype != 0)):
            raise ValueError("historical event reference differs")
        if event.is_press:
            presses[key].append(event.nearest_offset_seconds)
    for marker in timeline.markers:
        if marker.kind == "miss":
            key = marker.column, marker.row
            if (source.get(key) != marker.note_type or
                    (marker.note_type == 2 and marker.note_subtype != 0)):
                raise ValueError("historical miss reference differs")
            misses[key] += 1
        elif marker.kind != "hold_drop":
            raise ValueError("unsupported historical marker")
    if any(n != 1 for n in misses.values()) or set(presses) | set(misses) != set(source):
        raise ValueError("historical head inventory incomplete or contradictory")
    v2 = {}
    v2_h = Counter()
    for line in v2_text.splitlines():
        t = line.split()
        if not t:
            raise ValueError("empty V2 record")
        if t[0] == "H":
            if len(t) not in (3,4):
                raise ValueError("invalid V2 H record")
            v2_h[int(t[2]), int(t[1]), int(t[3]) if len(t)==4 else 0] += 1
            continue
        if len(t) not in (3,4):
            raise ValueError("V2 requires full typed rows")
        row, offset, col = int(t[0]), float(t[1]), int(t[2])
        kind = int(t[3]) if len(t)==4 else 1
        key = col, row
        if key in v2 or source.get(key) != kind or not math.isfinite(offset):
            raise ValueError("V2 row inventory differs")
        v2[key] = offset
    if set(v2) != set(source):
        raise ValueError("V2 source inventory incomplete")
    if {k for k,v in v2.items() if v==1.0} != set(misses):
        raise ValueError("V2 miss inventory differs")
    for k, offset in v2.items():
        if offset != 1.0 and not any(abs(offset-p)<=.000002 for p in presses[k]):
            raise ValueError("V2 hit offset not corroborated")
    input_h = Counter((m.column,m.row,m.note_subtype)
                      for m in timeline.markers if m.kind=="hold_drop")
    if input_h != v2_h:
        raise ValueError("V2 H inventory differs")
    overlap = set(presses) & set(misses)
    hold_overlap = {k for k in overlap if source[k] == 2}
    if hold_overlap and not allow_early_hold_overlap:
        raise ValueError("historical hold press/miss overlap unsupported")
    # Require every associated press to be outside the native 180 ms
    # window on either side, with a 1 ms guard. The complete V2 miss inventory corroborates
    # this for ordinary holds; never infer a judgment from proximity alone.
    if any(not all(math.isfinite(p) and abs(p) > .181 for p in presses[k])
           for k in hold_overlap):
        raise ValueError("hold press/miss overlap is not exclusively outside native window")
    return {"policy":"native_v2_miss_corroboration_v1",
            "source_heads":len(source), "v2_heads":len(v2),
            "misses":len(misses), "hold_markers":sum(input_h.values()),
            "press_miss_overlap":[{"column":c,"row":r,"offsets":presses[c,r]}
                                  for c,r in sorted(overlap)],
            **({"source_unhit_mines":len(geometry.mines),
                "verified_mine_release_references":mine_release_refs} if allow_unhit_mines else {}),
            "v2_sha256":hashlib.sha256(v2_text.encode("utf-8")).hexdigest(),
            "credit_eligible":False}


def _all_event_clock(timeline, geometry, *, allow_unhit_mines=False):
    h = timeline.header
    errors = []
    for e in timeline.events:
        if e.nearest_row < 0:
            continue
        key=e.column,e.nearest_row
        if allow_unhit_mines and e.note_type==4 and key in geometry.mines and not e.is_press:
            expected=geometry.row_clock.seconds(e.nearest_row/48)
        else:
            expected = geometry.anchors[key]
        residual = (e.song_seconds-e.nearest_offset_seconds*h.rate
                    +h.global_offset*h.rate-expected)*1000
        if not math.isfinite(residual) or abs(residual)>1:
            raise ValueError("historical all-event clock exceeds 1ms")
        errors.append(abs(residual))
    if not errors:
        raise ValueError("empty historical clock")
    return {"references":len(errors),"max_abs_ms":max(errors)}


def verify_early_hold_misses(timeline, geometry, chart, v2_text):
    """A failed ordinary H gate may be retried with V2-confirmed early presses.

    Only ordinary tap/hold sources with an independently reproduced ChartKey,
    full V2 inventory and an unchanged <=1 ms clock are supported. The early
    press remains in the raw timeline and in all clock/marker checks.
    """
    if chart.get("source_ambiguous") or chart.get("od_ambiguous") or chart.get("warnings"):
        raise ValueError("ambiguous early hold source")
    path = Path(chart["path"])
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != chart["file_sha256"]:
        raise ValueError("early hold source changed")
    if chart["format"] == "osu":
        bpms = osu_bpms(sections(raw.decode("utf-8-sig"))["TimingPoints"])
    elif chart["format"] == "sm":
        data = loader.load_chart_file(path)
        timing = data.get("xdc1_sm_timing") or data
        if any(timing.get(k) or data.get(k) for k in ("stops","delays","warps","fakes")):
            raise ValueError("early hold SM pauses unsupported")
        pairs = [(note_row(b),f32(v)) for b,v in timing["bpms"]]
        if not pairs or len(dict(pairs)) != len(pairs) or any(
                r<0 or not 0<v<=FAST_BPM_WARP for r,v in pairs):
            raise ValueError("early hold SM BPM pattern unsupported")
        bpms = dict(pairs)
        if geometry.lifts:
            raise ValueError("early hold SM lifts unsupported")
    else:
        raise ValueError("early hold source format unsupported")
    allow_mines=chart["format"]=="sm" and bool(geometry.mines)
    if _chart_key(geometry,bpms,include_mines=allow_mines) != timeline.header.chart_key:
        raise ValueError("early hold ChartKey differs")
    if not _all_references_match(timeline,geometry,0):
        raise ValueError("early hold reference mismatch")
    v2 = verify_v2_inventory(timeline,geometry,v2_text,allow_early_hold_overlap=True,
                             allow_unhit_mines=allow_mines)
    heads = frozenset((p["column"],p["row"]) for p in v2["press_miss_overlap"]
                      if (p["column"],p["row"]) in geometry.holds)
    # A separate tap miss cannot own an H. Keep it in the V2 inventory
    # and require the same outside-window guard as the hold presses.
    if not heads or any(not math.isfinite(o) or abs(o) <= .181
                        for x in v2["press_miss_overlap"] for o in x["offsets"]):
        raise ValueError("early hold proof requires only corroborated hold overlaps")
    clock = clock_residuals(timeline,geometry.anchors,mine_rows=geometry.mines,
                            lift_rows=geometry.lifts)
    if not clock_passes(clock):
        raise ValueError("early hold clock not passed")
    all_clock = _all_event_clock(timeline,geometry,allow_unhit_mines=allow_mines)
    diagnostics = {}
    counts = validate_full_markers(timeline,geometry,diagnostics=diagnostics,
                                   corroborated_early_misses=heads)
    # Do not accept the fallback unless the new proof actually participates
    # in the assigned expiry owners (rather than hiding another failure).
    used = {(r["column"],r["head_row"]) for r in diagnostics["hold_marker_associations"]
            if any(c.get("head_press_nonhit_v2") and c["head_row"]==r["head_row"]
                   for c in r["miss_candidates"])}
    if used != heads:
        raise ValueError("early hold overlap not fully explained by expiry")
    return counts,diagnostics,{"policy":("native_v2_outside_window_hold_miss_v1"
        if any(p>0 for x in v2["press_miss_overlap"] for p in x["offsets"])
        else "native_v2_early_hold_miss_v1"),
        "chart_key":timeline.header.chart_key, "v2":v2,
        "all_event_clock":all_clock,"native_miss_window_ms":180,
        "guard_ms":1,"credit_eligible":False}


def recover_historical_sm(timeline, geometry, chart, v2_text):
    """Construct a separate per-score historical geometry; fail closed.

    Constant BPM uses original replay coordinates and header origin.
    The segment candidate is limited to a single leading negative BPM
    followed by positive segments (no stops/delays/fakes). Native SM
    ProcessBPMsAndStops does not initialize warpstart from that leading
    value; positive BPM segments retain their original rows. The first
    positive BPM is extended to row zero as a diagnostic candidate.
    Neither path is historical installation identity proof.
    """
    if chart["format"]!="sm" or geometry.lifts or geometry.mines or geometry.rolls:
        raise ValueError("unsupported historical SM source")
    if chart.get("source_ambiguous") or chart.get("od_ambiguous") or chart.get("warnings"):
        raise ValueError("ambiguous historical SM source")
    path = Path(chart["path"])
    if hashlib.sha256(path.read_bytes()).hexdigest()!=chart["file_sha256"]:
        raise ValueError("historical SM source changed")
    data = loader.load_chart_file(path)
    selected = [c for c in data["charts"] if c["index"]==chart["chart_index"]]
    if len(selected)!=1:
        raise ValueError("historical SM index unresolved")
    raw = data.get("xdc1_sm_timing") or data
    if any(raw.get(k) or data.get(k) for k in ("stops","delays","warps","fakes")):
        raise ValueError("historical SM pauses or explicit warps unsupported")
    pairs = sorted((note_row(b),f32(v)) for b,v in raw["bpms"])
    if not pairs or pairs[0][0]!=0 or len({r for r,_ in pairs})!=len(pairs):
        raise ValueError("historical SM BPM origin ambiguous")
    if len(pairs)==1 and 0<pairs[0][1]<=FAST_BPM_WARP:
        policy="historical_sm_constant_bpm_v1"
        bpms=dict(pairs)
    elif (len(pairs)>1 and pairs[0][1]<0
          and all(r>0 and 0<v<=FAST_BPM_WARP for r,v in pairs[1:])):
        policy="historical_sm_segment_timing_v1"
        bpms={0:pairs[1][1], **dict(pairs[1:])}
    else:
        raise ValueError("historical SM BPM pattern unsupported")
    # Require a unique reference mapping. A zero-offset match may still have
    # a different recorded song origin (constant-BPM case only).
    recovery=recover_native_row_offset(timeline,geometry)
    if recovery is None:
        if policy!="historical_sm_constant_bpm_v1" or not _all_references_match(timeline,geometry,0):
            raise ValueError("historical SM requires a unique row translation")
        delta=0
        row_evidence={"offset_rows":0,"matching_offsets":[0],
                      "policy":"unchanged_full_typed_references"}
        policy="historical_sm_header_origin_v1"
    else:
        delta=recovery.evidence["offset_rows"]
        row_evidence=recovery.evidence
    if delta<0:
        raise ValueError("historical SM negative translation unsupported")
    h=timeline.header
    if not math.isfinite(h.song_offset) or not math.isfinite(h.rate) or h.rate<=0:
        raise ValueError("invalid historical header")
    clock=SSCWarpTiming(bpms=[(r/48,b) for r,b in bpms.items()],
                         stops=[],delays=[],warps=[],offset=h.song_offset)
    source_rows=loader._parse_sm_rows(selected[0]["note_data"])
    shifted=[(beat-delta/48,symbols) for beat,symbols in source_rows
             if any(c!="0" for c in symbols)]
    if any(beat<0 or any(c not in "0123" for c in symbols) for beat,symbols in shifted):
        raise ValueError("unsupported historical SM note rows")
    anchors,mines,rolls,holds,objects,lifts=simfile_objects(shifted,clock)
    if (set(anchors)!={(c,r-delta) for c,r in geometry.anchors}
            or holds!={(c,r-delta):t-delta for (c,r),t in geometry.holds.items()}):
        raise ValueError("historical SM translated source inventory differs")
    notes=sorted([(c,head,tail) for c,head,tail,_ in objects],key=lambda n:(n[1],n[0]))
    recovered=replace(geometry,anchors=anchors,holds=holds,notes=notes,
                      row_clock=clock,geometry_policy=policy)
    if _chart_key(recovered,bpms)!=h.chart_key:
        raise ValueError("historical SM ChartKey differs")
    if not _all_references_match(timeline,recovered,0):
        raise ValueError("historical SM reference mismatch")
    v2=verify_v2_inventory(timeline,recovered,v2_text)
    audit=clock_residuals(timeline,anchors,mine_rows=mines,lift_rows=lifts)
    if not clock_passes(audit):
        raise ValueError("historical SM clock not passed")
    all_clock=_all_event_clock(timeline,recovered)
    diag={}
    validate_full_markers(timeline,recovered,diagnostics=diag)
    return recovered,audit,{"policy":policy,"row_offset":row_evidence,
        "chart_key":h.chart_key,"header_song_offset_seconds":h.song_offset,
        "bpms":sorted(bpms.items()),"all_event_clock":all_clock,
        "v2":v2,"hold_associations":diag.get("hold_marker_associations",[]),
        "credit_eligible":False}


def verify_msvc_v2(timeline, geometry, chart, v2_text):
    """Diagnostic-only MSVC fallback for fully corroborated tap misses."""
    from .replay_msvc_sort import MSVC_POLICY
    if chart["format"]!="osu":
        raise ValueError("MSVC V2 requires OSU source")
    raw=Path(chart["path"]).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=chart["file_sha256"]:
        raise ValueError("MSVC V2 source changed")
    bpms=osu_bpms(sections(raw.decode("utf-8-sig"))["TimingPoints"],
                  sort_policy=MSVC_POLICY)
    # The present candidate supports the no-generated-lift identity only.
    if _chart_key(geometry,bpms)!=timeline.header.chart_key:
        raise ValueError("MSVC V2 ChartKey differs")
    if abs(timeline.header.song_offset*1000+min(n[1] for n in geometry.notes))>1:
        raise ValueError("MSVC V2 header origin differs")
    if not _all_references_match(timeline,geometry,0):
        raise ValueError("MSVC V2 reference mismatch")
    v2=verify_v2_inventory(timeline,geometry,v2_text)
    if not v2["press_miss_overlap"]:
        raise ValueError("MSVC V2 fallback requires corroborated overlap")
    audit=clock_residuals(timeline,geometry.anchors,mine_rows=geometry.mines,
                          lift_rows=geometry.lifts)
    if not clock_passes(audit):
        raise ValueError("MSVC V2 clock not passed")
    all_clock=_all_event_clock(timeline,geometry)
    diag={}
    validate_full_markers(timeline,geometry,diagnostics=diag)
    return audit,{"policy":"native_v2_miss_corroboration_v1",
                  "timing_policy":MSVC_POLICY,"chart_key":timeline.header.chart_key,
                  "all_event_clock":all_clock,"v2":v2,
                  "hold_associations":diag.get("hold_marker_associations",[]),
                  "credit_eligible":False}


def recover_osu_exact_tap_hold_collision(timeline, chart, v2_text):
    """Reproduce AddHoldNote removing a coincident tap; diagnostic only.

    Native NotesLoaderOSU adds taps before holds. NoteData::AddHoldNote
    removes the existing tap at the head. Restrict this policy to exact
    source timestamps, no other overlaps or approximate row collisions.
    """
    from .dan import chart_source
    from .replay_geometry import Geometry, osu_objects, compare_geometry
    from .replay_osu_clock import native_stoi
    if (chart["format"]!="osu" or chart.get("source_ambiguous")
            or chart.get("od_ambiguous") or chart.get("warnings")
            or chart.get("zero_duration_holds")):
        raise ValueError("unsupported collision source")
    kind,original,_,_=chart_source(chart)
    if kind!="original_osu":
        raise ValueError("collision source not original OSU")
    path=Path(chart["path"])
    if hashlib.sha256(path.read_bytes()).hexdigest()!=chart["file_sha256"]:
        raise ValueError("collision source changed")
    data=sections(original)
    raw_objects=[]
    holds_at=Counter()
    for line in data["HitObjects"]:
        a=line.split(",")
        c,h,t=native_stoi(a[0])//128,native_stoi(a[2]),native_stoi(a[3])
        if not 0<=c<4:
            raise ValueError("collision source lane invalid")
        if t==128:
            holds_at[c,h]+=1
        raw_objects.append((line,c,h,t))
    removed=[]
    kept=[]
    for line,c,h,t in raw_objects:
        if t&1 and not t&128 and (c,h) in holds_at:
            if holds_at[c,h]!=1 or (c,h,None) in removed:
                raise ValueError("collision head ambiguous")
            removed.append((c,h,None))
        else:
            kept.append(line)
    if not removed:
        raise ValueError("no exact tap/hold source collision")
    # Preserve all other native source sections. The strict OSU parser
    # still rejects any residual overlap, short hold or unsupported type.
    cleaned="\n".join(original.split("[HitObjects]",1)[:1])+ "[HitObjects]\n"+"\n".join(kept)
    clocks=[]
    quantization={}
    anchors,holds,notes,objects=osu_objects(cleaned,clock_out=clocks,
                                           quantization=quantization)
    imported=Counter(tuple(n) for n in chart["notes"])
    if imported!=Counter([*notes,*removed]):
        raise ValueError("collision imported inventory not exactly corroborated")
    hd,td=compare_geometry(notes,objects,osu_quantization=quantization)
    clock=clocks[0]
    geometry=Geometry(anchors=anchors,notes=sorted(notes,key=lambda n:(n[1],n[0])),
                      mines=set(),rolls={},holds=holds,head_delta_ms=hd,tail_delta_ms=td,
                      row_clock=clock,geometry_policy="osu_exact_tap_hold_collision_v1",
                      local_row_quantization=quantization)
    bpms=osu_bpms(data["TimingPoints"])
    if _chart_key(geometry,bpms)!=timeline.header.chart_key:
        raise ValueError("collision ChartKey differs")
    if abs(timeline.header.song_offset*1000+min(n[1] for n in notes))>1:
        raise ValueError("collision header origin differs")
    if not _all_references_match(timeline,geometry,0):
        raise ValueError("collision event references differ")
    v2=verify_v2_inventory(timeline,geometry,v2_text)
    audit=clock_residuals(timeline,anchors)
    if not clock_passes(audit):
        raise ValueError("collision clock not passed")
    all_clock=_all_event_clock(timeline,geometry)
    diag={}
    validate_full_markers(timeline,geometry,diagnostics=diag)
    return geometry,audit,{"policy":"osu_exact_tap_hold_collision_v1",
        "removed_coincident_taps":removed,"chart_key":timeline.header.chart_key,
        "all_event_clock":all_clock,"v2":v2,
        "hold_associations":diag.get("hold_marker_associations",[]),
        "credit_eligible":False}
