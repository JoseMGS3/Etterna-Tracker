"""Prove tiny decimal-beat vs native-row truncation discrepancies.

Restrict the alternative to ordinary positive BPM timing, no special
segments. Reproduce the imported integer endpoints exactly from the
original decimal beat clock; independently verify every native endpoint
differs from that untruncated clock by at most 0.01ms. This explicit
conservative policy is NOT a widened 1ms geometry tolerance.
"""
import math
from .vendor import chart_loader as loader

MAX_DECIMAL_CLOCK_DELTA_MS = 0.01


def verify_decimal_truncation(data, selected, imported, objects, clock):
    timing = data if data["format"] == "sm" else selected
    if (clock.stops or clock.delays or clock.warps or clock.fakes
            or timing.get("warps") or timing.get("fakes")
            or timing["stops"] or timing["delays"]
            or not timing["bpms"] or any(b < 0 or v <= 0 for b,v in timing["bpms"])):
        raise ValueError("decimal truncation recovery requires ordinary BPM timing")
    events = loader._stepmania_hold_events(selected["note_data"])
    key = lambda n:(n[0],n[1])
    imported, objects, events = map(lambda a: sorted(a,key=key),
                                     (imported,objects,events))
    if not imported or len(imported)!=len(objects) or len(objects)!=len(events):
        raise ValueError("decimal truncation object count differs")
    max_delta = 0.0
    changed = {"heads":0,"tails":0}
    corrected = []
    for (c,h,t),(cc,hh,tt,_),(ec,beat,tail_beat) in zip(imported,objects,events):
        if c!=cc or c!=ec or (t is None)!=(tt is None) or (t is None)!=(tail_beat<0):
            raise ValueError("decimal truncation lane/type differs")
        values = []
        endpoints = [(beat,h,hh,"heads")]
        if t is not None:
            endpoints.append((tail_beat,t,tt,"tails"))
        for b,old,native,part in endpoints:
            raw = loader._beat_to_seconds(b,timing["bpms"],timing["stops"],
                                          timing["delays"],timing["offset"])*1000
            delta = abs(raw-native)
            if (not math.isfinite(delta) or delta>MAX_DECIMAL_CLOCK_DELTA_MS
                    or math.floor(raw+1e-7)!=old
                    or abs(clock.seconds(b)*1000-native)>1e-7):
                raise ValueError("decimal clock or truncation proof failed")
            new = math.floor(native+1e-7)
            changed[part] += int(new!=old)
            max_delta = max(max_delta,delta)
            values.append(new)
        corrected.append((c,values[0],values[1] if len(values)==2 else None))
    if not sum(changed.values()):
        raise ValueError("no integer endpoint changed")
    return corrected,{"policy":"simfile_decimal_truncation_v1",
                      "max_untruncated_delta_ms":max_delta,
                      "changed_heads":changed["heads"],"changed_tails":changed["tails"],
                      "endpoint_count":len(objects)+sum(n[2] is not None for n in objects)}


# The largest decimal segment position discrepancy in the four v18
# audited SM files is 0.024 rows. This is a position constraint, not a
# relaxation of the millisecond geometry or replay clock gates.
MAX_DECIMAL_SEGMENT_ERROR_ROWS = 0.025


def verify_decimal_row_segments(data, selected, imported, objects, clock):
    """Prove legacy decimal timestamps versus the row-aligned BPM clock.

    Ordinary SM/SSC positive BPM timing with optional positive stops.
    All note endpoints must already be on native rows. Reconstruct every
    original integer endpoint and independently compute the timing change
    from rounding segments, including stop boundary inclusivity.
    The caller still checks corrected endpoints and the actual replay.
    """
    from .vendor.stepmania_timing import note_row
    fmt = data["format"]
    timing = data if fmt == "sm" else selected
    if (fmt not in ("sm","ssc") or data.get("xdc1_sm_timing")
            or selected.get("xdc1_warp_timing")
            or any(timing.get(k) for k in ("delays","warps","fakes"))
            or clock.delays or clock.warps or clock.fakes):
        raise ValueError("decimal row segment proof requires ordinary positive timing")
    bpm = timing["bpms"]
    stops = timing.get("stops", [])
    stop_rows = [note_row(b) for b,v in stops]
    if (any(not math.isfinite(b) or not math.isfinite(v) or b<0 or v<=0
             for b,v in stops)
            or any(a>=b for a,b in zip(stop_rows,stop_rows[1:]))
            or dict(zip(stop_rows,(v for _,v in stops))) != clock.stops):
        raise ValueError("decimal stop segment proof failed")
    extended = fmt == "ssc" or bool(stops)
    if not bpm or bpm[0][0] != 0 or any(
            not math.isfinite(b) or not math.isfinite(v) or b<0 or v<=0
            for b,v in bpm):
        raise ValueError("invalid decimal BPM segments")
    rows = [note_row(b) for b,v in bpm]
    if any(a>=b for a,b in zip(rows,rows[1:])):
        raise ValueError("decimal BPM segment rows collide")
    error = max([abs(b*48-r) for (b,v),r in zip(bpm,rows)] +
                [abs(b*48-r) for (b,v),r in zip(stops,stop_rows)])
    if not 0 < error <= MAX_DECIMAL_SEGMENT_ERROR_ROWS:
        raise ValueError("decimal BPM segment row error outside proof bound")
    # Difference of integrated piecewise-linear clocks: each slope change
    # contributes only after its own boundary. No fitting or residual shift.
    changes = [(b,r/48,60/v-60/bpm[i-1][1])
               for i,((b,v),r) in enumerate(zip(bpm,rows)) if i]
    key=lambda n:(n[0],n[1])
    events=loader._stepmania_hold_events(selected["note_data"])
    imported,objects,events=map(lambda a:sorted(a,key=key),(imported,objects,events))
    if not imported or len(imported)!=len(objects) or len(objects)!=len(events):
        raise ValueError("decimal row endpoint inventory differs")
    max_delta=0.
    max_residual=0.
    changed={"heads":0,"tails":0}
    corrected=[]
    for (c,h,t),(cc,hh,tt,_),(ec,b,end) in zip(imported,objects,events):
        if c!=cc or c!=ec or (t is None)!=(tt is None) or (t is None)!=(end<0):
            raise ValueError("decimal row lane/type differs")
        endpoints=[(b,h,hh,"heads")]
        if t is not None:
            endpoints.append((end,t,tt,"tails"))
        values=[]
        for beat,old,native,part in endpoints:
            if abs(beat*48-note_row(beat))>1e-8:
                raise ValueError("decimal row proof requires grid-aligned notes")
            raw=loader._beat_to_seconds(beat,bpm,stops,[],timing["offset"])*1000
            delta=1000*math.fsum((max(0,beat-r)-max(0,beat-b))*ds
                                  for b,r,ds in changes)
            if stops:
                delta += 1000*math.fsum(v*(int(r<note_row(beat))-int(b<beat))
                                        for (b,v),r in zip(stops,stop_rows))
            residual=abs(raw+delta-native)
            if (not all(map(math.isfinite,(raw,delta,native)))
                    or math.floor(raw+1e-7)!=old
                    or abs(clock.seconds(beat)*1000-native)>1e-7
                    or residual>1e-6):
                raise ValueError("decimal row segment clock or import proof failed")
            new=math.floor(native+1e-7)
            changed[part]+=int(new!=old)
            max_delta=max(max_delta,abs(delta))
            max_residual=max(max_residual,residual)
            values.append(new)
        corrected.append((c,values[0],values[1] if len(values)==2 else None))
    if not sum(changed.values()):
        raise ValueError("no integer endpoint changed")
    return corrected,{"policy":("simfile_decimal_positive_segments_v2" if extended
                                else "simfile_decimal_bpm_rows_v1"),
        **({"stop_segments":len(stops),
            "non_grid_stop_segments":sum(abs(b*48-r)>1e-8 for (b,v),r in zip(stops,stop_rows))}
           if extended else {}),
        "bpm_segments":len(bpm),
        "non_grid_bpm_segments":sum(abs(b*48-r)>1e-8 for (b,v),r in zip(bpm,rows)),
        "max_bpm_segment_error_rows":error,
        "bpm_segment_error_bound_rows":MAX_DECIMAL_SEGMENT_ERROR_ROWS,
        "max_untruncated_delta_ms":max_delta,
        "max_independent_clock_residual_ms":max_residual,
        "changed_heads":changed["heads"],"changed_tails":changed["tails"],
        "endpoint_count":len(objects)+sum(n[2] is not None for n in objects)}
