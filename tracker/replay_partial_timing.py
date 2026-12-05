"""Source/header-derived alternatives for failed replay clocks, diagnostic only.

No fitted offsets, new input events, or unobserved notes are inferred.
The caller must validate the complete recorded subset, all event clocks,
hold ownership and the observed prefix before judging any candidate.
"""
from copy import copy
from dataclasses import replace
import hashlib
import math
from pathlib import Path

from .replay_geometry import Geometry, simfile_objects
from .vendor import chart_loader as loader
from .vendor.stepmania_timing import SSCWarpTiming


def translate_origin(geometry, source_offset, header_offset):
    """Use the recorded header origin, not a fitted residual."""
    if not all(math.isfinite(v) for v in (source_offset,header_offset)):
        raise ValueError("nonfinite historical origin")
    if geometry.row_clock is None or not hasattr(geometry.row_clock,"markers"):
        raise ValueError("source clock cannot be translated")
    delta=source_offset-header_offset
    if abs(delta)<.000000001:
        raise ValueError("historical origin unchanged")
    clock=copy(geometry.row_clock)
    clock.markers=[x+delta for x in clock.markers]
    clock.after=[x+delta for x in clock.after]
    recovered=replace(geometry,row_clock=clock,
        anchors={k:v+delta for k,v in geometry.anchors.items()},
        notes=[(c,h+delta*1000,None if t is None else t+delta*1000)
               for c,h,t in geometry.notes])
    return recovered,{"source_offset":source_offset,"header_offset":header_offset,
                       "translation_ms":delta*1000,"method":"recorded_header_origin"}


def ssc_header_candidates(chart,timeline):
    """Independently parse whole chart-local or whole global timing objects.
    Preserve all native typed rows and holds. Do not mix timing tags.
    """
    if chart["format"]!="ssc" or chart.get("warnings"):
        raise ValueError("clean SSC source required")
    path=Path(chart["path"])
    if hashlib.sha256(path.read_bytes()).hexdigest()!=chart["file_sha256"]:
        raise ValueError("SSC source changed")
    text=loader._read_text(path)
    header,blocks=loader._split_ssc(text)
    block=blocks[chart["chart_index"]]
    selected=loader._parse_ssc_chart(block,header,chart["chart_index"])
    if not selected or selected["stepstype"]!="dance-single":
        raise ValueError("SSC chart index differs")
    rows=loader._parse_sm_rows(selected["note_data"])
    original=sorted(tuple(n) for n in chart["notes"])
    for label,src in (("chart_local",block),("song_global",header)):
        try:
            pairs={}
            for tag in ("BPMS","STOPS","DELAYS","WARPS","FAKES"):
                raw=loader._read_tag(src,tag) or ""
                pairs[tag.lower()]=loader._parse_timing_pairs(raw)
            if not pairs["bpms"]:
                continue
            clock=SSCWarpTiming(**pairs,offset=timeline.header.song_offset,
                version=loader._parse_float(loader._read_tag(header,"VERSION"),.83))
            a,m,r,h,objects,l=simfile_objects(rows,clock)
            notes=sorted([(c,head,tail if subtype=="hold" else None)
                          for c,head,tail,subtype in objects],key=lambda n:(n[1],n[0]))
            normalized=sorted(notes)
            if len(normalized)!=len(original) or not normalized:
                raise ValueError("SSC candidate note inventory differs")
            shift=min(x[1] for x in normalized)-min(x[1] for x in original)
            # Difficulty/OD still comes from the original chart. Refuse a
            # shape change rather than attach an unsupported difficulty.
            if any(c!=cc or (t is None)!=(tt is None) or abs(hh-hd-shift)>1.000001
                   or (t is not None and abs(tt-t-shift)>1.000001)
                   for (c,hd,t),(cc,hh,tt) in zip(original,normalized)):
                raise ValueError("SSC historical relative timing not equivalent")
            geo=Geometry(a,notes,m,r,h,0.,0.,l,
                         "ssc_whole_timing_header_origin_v1",{},clock)
            yield geo,{"policy":"ssc_whole_timing_header_origin_v1",
                      "timing_object":label,"header_song_offset":timeline.header.song_offset,
                      "source_relative_timing_equivalent":True,"translation_ms":shift,
                      "bpms":len(pairs["bpms"]),"stops":len(pairs["stops"]),
                      "delays":len(pairs["delays"]),"warps":len(pairs["warps"])}
        except (ValueError,TypeError,KeyError,ArithmeticError) as exc:
            yield None,{"timing_object":label,"failure":str(exc)}
