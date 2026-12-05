"""Diagnostic candidate for Etterna's OSU row clock.

Reference: NotesLoaderOSU.cpp at 2d706147cc4bcf95a8ceb24dc4f4129be207f803.
This models SetTimingData and MsToNoteRow for one source file. Etterna
can share song timing across files in a folder; equal-time point order,
float precision, overlapping objects and historical file changes also
need real-replay validation. Do not use these anchors as proof of exact
played geometry or to grant player credit.
"""
import re
import math
import struct

from .vendor.stepmania_timing import SSCWarpTiming


def f32(x):
    value = struct.unpack("f", struct.pack("f", x))[0]
    if not math.isfinite(value):
        raise ValueError("nonfinite osu timing")
    return value


def native_stoi(token):
    """Match std::stoi's base-10 signed integer prefix and int32 range."""
    match = re.match(r"^[\t\n\v\f\r ]*([+-]?[0-9]+)", token)
    if match is None:
        raise ValueError("invalid Etterna osu integer")
    value = int(match.group(1))
    if not -(2**31) <= value < 2**31:
        raise ValueError("Etterna osu integer out of range")
    return value


def sections(text):
    result = {}
    section = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            result.setdefault(section, [])
        elif section is not None:
            result[section].append(line)
    return result


def ms_to_row(ms, bpms):
    """Candidate of C++ GetBeatFromElapsedTimeNoOffset * 48, round(abs)."""
    seconds = f32(f32(ms) / 1000)
    rows = sorted(bpms)
    elapsed = 0.0
    last = 0
    bpm = bpms[0]
    for row in rows[1:]:
        end = elapsed + (row - last) * 60.0 / (48 * bpm)
        if seconds < end:
            break
        elapsed, last, bpm = end, row, bpms[row]
    row = last + (seconds - elapsed) * 48 * bpm / 60.0
    return math.floor(abs(f32(row)) + 0.5)


def osu_bpms(lines, *, sort_policy="stable", row_mapper=ms_to_row):
    points = []
    # C++ begins from a lexicographically ordered map, then std::sort
    # by offset. Python stable sort is one candidate for same-time ties.
    for line in sorted(set(lines)):
        fields = line.split(",")
        if len(fields) < 2:
            raise ValueError("invalid osu timing point")
        points.append((native_stoi(fields[0]), f32(float(fields[1]))))
    if sort_policy == "stable":
        points.sort(key=lambda p: p[0])
    else:
        from .replay_msvc_sort import MSVC_POLICY, msvc_timing_sort
        if sort_policy != MSVC_POLICY:
            raise ValueError("unknown osu timing sort policy")
        if len({p[0] for p in points}) == len(points):
            raise ValueError("no equal-timestamp timing points")
        points = msvc_timing_sort(points)
    converted = {}
    positive = 0.0
    for offset, length in points:
        if length > 0:
            positive = f32(60000 / length)
            bpm = positive
        else:
            bpm = f32(positive * abs(f32(length / 100)))
        converted[max(0, offset)] = bpm
    if not converted:
        # The native loader explicitly uses 120 when no points exist.
        return {0: 120.0}
    # Native SetTimingData coalesces equal (clamped) offsets before
    # constructing segments. Only reject a nonpositive surviving BPM.
    if any(bpm <= 0 for bpm in converted.values()):
        raise ValueError("invalid Etterna osu BPM after coalescing")
    bpms = {0: next(iter(converted.values()))}
    for ms, bpm in converted.items():
        row = row_mapper(ms, bpms)
        if row != 0:
            bpms[row] = bpm
    return bpms


def osu_row_anchors(text, *, sort_policy="stable"):
    data = sections(text)
    difficulty = dict(line.split(":", 1) for line in data.get("Difficulty", []) if ":" in line)
    general = dict(line.split(":", 1) for line in data.get("General", []) if ":" in line)
    if int(difficulty.get("CircleSize", "0")) != 4 or int(general.get("Mode", "0")) != 3:
        raise ValueError("not a 4K mania osu source")
    bpms = osu_bpms(data.get("TimingPoints", []), sort_policy=sort_policy)
    objects = []
    for line in sorted(set(data.get("HitObjects", []))):
        fields = line.split(",")
        if len(fields) < 5:
            raise ValueError("invalid osu hit object")
        kind = native_stoi(fields[3])
        if kind != 128 and not kind & 1:
            continue
        x, head = native_stoi(fields[0]), native_stoi(fields[2])
        if not 0 <= x < 512:
            raise ValueError("invalid osu lane")
        col = x // 128
        if not 0 <= col < 4:
            raise ValueError("invalid osu lane")
        objects.append((col, head))
    if not objects:
        raise ValueError("no Etterna osu note heads")
    first = min(head for _, head in objects)
    clock = SSCWarpTiming(bpms=[(r / 48, bpm) for r, bpm in sorted(bpms.items())],
                          stops=[], delays=[], warps=[], offset=-f32(first / 1000))
    anchors = {}
    for col, head in objects:
        row = ms_to_row(head - first, bpms)
        # Multiple objects at one row are ambiguous, not silently accepted.
        if (col, row) in anchors:
            raise ValueError("osu objects collapse to same Etterna row")
        anchors[col, row] = clock.seconds(row / 48)
    return anchors
