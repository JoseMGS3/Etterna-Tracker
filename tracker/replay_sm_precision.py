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
