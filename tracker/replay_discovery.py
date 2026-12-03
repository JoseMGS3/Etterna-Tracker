"""Read-only OSU ChartKey discovery for absent cache keys.

Reference: Etterna 2d706147cc4bcf95a8ceb24dc4f4129be207f803,
Steps.cpp GenerateChartKey/FillStringWithBPMs and NotesLoaderOSU.cpp.
A key alone is not identity: rows' spacing, tails and offsets are not
encoded in the hash. Every discovered candidate still needs replay evidence.
Only the stable timing-order candidate and isolated single-OSU directories
are supported here; no historical timing guess or source mutation.
"""
from bisect import bisect_right
from collections import defaultdict
import hashlib
from pathlib import Path
import re

from .charts import Chart, normalize
from .replay_osu_clock import sections, osu_bpms, f32

KEY_POLICY = "osu_native_key_stable_v1"


def osu_key_candidates(text):
    from .replay_geometry import osu_objects
    data = sections(text)
    fields = lambda name: {k.strip(): v.strip() for k,v in
                           (line.split(":",1) for line in data.get(name,[]) if ":" in line)}
    if fields("General").get("Mode") != "3" or fields("Difficulty").get("CircleSize") != "4":
        raise ValueError("not a native 4K osu file")
    anchors, holds, _, _ = osu_objects(text)
    bpms = osu_bpms(data.get("TimingPoints",[]))
    bpm_rows = sorted(bpms)
    result = {}
    for lifts in (False, True):
        rows = {}
        for col,row in anchors:
            rows.setdefault(row,[0]*4)[col] = 2 if (col,row) in holds else 1
        if lifts:
            for (col,_),end in holds.items():
                cells = rows.setdefault(end,[0]*4)
                if cells[col]:
                    raise ValueError("native lift collision")
                cells[col] = 5
        pieces = []
        for row,cells in sorted(rows.items()):
            bpm = bpms[bpm_rows[bisect_right(bpm_rows,row)-1]]
            # BPMSegment stores BPS as float; GetBPM returns BPS*60.
            effective = f32(f32(bpm / 60)*60)
            pieces.append("".join(map(str,cells)) + str(int(f32(effective+f32(0.374643)))))
        key = "X" + hashlib.sha1("".join(pieces).encode("ascii")).hexdigest()
        result.setdefault(key,[]).append(lifts)
    return result


def discover_missing_osu(root, scores, index, *, normalizer=normalize):
    """Search only packs of absent keys, never replace existing cache entries."""
    root = Path(root).resolve()
    songs = root / "Songs"
    targets = defaultdict(set)
    for score in scores:
        key, pack = score.chart_key, score.pack
        if (key not in index and isinstance(key,str) and re.fullmatch(r"X[0-9a-f]{40}",key)
                and isinstance(pack,str) and pack and Path(pack).name == pack
                and pack not in (".","..") and "/" not in pack and "\\" not in pack):
            targets[pack].add(key)
    found = defaultdict(list)
    audit = {"policy":KEY_POLICY,"packs":len(targets),"files_scanned":0,
             "files_rejected":0,"matched_keys":0}
    for pack,keys in sorted(targets.items()):
        base = songs / pack
        if not base.is_dir() or not base.resolve().is_relative_to(songs.resolve()):
            continue
        for path in sorted(base.rglob("*.osu")):
            audit["files_scanned"] += 1
            try:
                if not path.resolve().is_relative_to(base.resolve()):
                    raise ValueError("source outside pack")
                # Native loader can share a song's timing between OSU files.
                # Do not infer which sibling supplied that timing.
                if sum(p.is_file() for p in path.parent.glob("*.osu")) != 1:
                    raise ValueError("shared osu directory unsupported")
                raw = path.read_bytes()
                text = raw.decode("utf-8-sig")
                matches = osu_key_candidates(text)
                for key in sorted(keys & matches.keys()):
                    fields = dict(line.split(":",1) for line in
                                  sections(text).get("Metadata",[]) if ":" in line)
                    entry = Chart(key,str(path),"","","beginner",1,
                                  fields.get("Title","").strip(),
                                  fields.get("Artist","").strip(),"dance-single")
                    chart = dict(normalizer(entry))
                    if chart["file_sha256"] != hashlib.sha256(raw).hexdigest():
                        raise ValueError("source changed during key discovery")
                    chart.update(key_source=KEY_POLICY,key_independently_verified=True,
                                 discovery_lift_modes=matches[key],discovery_pack=pack)
                    found[key].append(chart)
            except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,NotImplementedError):
                audit["files_rejected"] += 1
    audit["matched_keys"] = len(found)
    return dict(found),audit


def verify_discovered_replay(chart, geometry, timeline):
    """Complete typed inventory, including all misses; no fitted shift."""
    from .replay_osu_alternate import verify_alternate_osu
    clock,evidence = verify_alternate_osu(timeline,geometry)
    evidence = {k:v for k,v in evidence.items() if k != "reference_revision"}
    evidence.update(policy=KEY_POLICY, chart_key=chart["chart_key"],
                    lift_modes=chart["discovery_lift_modes"])
    return clock,evidence
