"""Strict full-replay geometry gate. No historical identity claim.

SM/SSC: use independent native-candidate row clock for both endpoints.
OSU: preserve original hit object timestamps; permit measured local
nearest-row quantization, with the strict replay clock gate downstream.
Generated lifts
at original OSU hold ends are absorbed into the original LN tail;
standalone simfile lifts are not scored. Keep physical input unchanged.
"""
from dataclasses import dataclass, field
import hashlib
import math
from pathlib import Path
from statistics import median

from .dan import chart_source
from .replay_clock import sm_timing_clock, source_anchors
from .replay_osu_clock import sections, native_stoi, osu_bpms, ms_to_row, f32
from .vendor import chart_loader as loader
from .vendor.stepmania_timing import note_row, SSCWarpTiming


@dataclass
class Geometry:
    anchors: dict
    notes: list
    mines: set
    rolls: dict
    holds: dict
    head_delta_ms: float
    tail_delta_ms: float
    lifts: set = field(default_factory=set)
    geometry_policy: str = "strict_1ms"
    local_row_quantization: dict = field(default_factory=dict)
    # Timing object is runtime evidence, not part of dataclass equality.
    row_clock: object = field(default=None, compare=False, repr=False)


class GeometryMismatch(ValueError):
    """A strict gate failure with measurements, never an eligible geometry."""

    def __init__(self, reason, diagnostics):
        super().__init__(reason)
        self.diagnostics = diagnostics
        self.anchors = None
        self.mines = None
        self.lifts = None


def endpoint_summary(samples):
    """Signed delta is native candidate minus imported milliseconds."""
    if not samples:
        return {"count": 0, "over_1ms": 0}
    deltas = [s["delta_ms"] for s in samples]
    largest = max(samples, key=lambda s: abs(s["delta_ms"]))
    return {"count": len(samples), "over_1ms": sum(abs(v) > 1.000001 for v in deltas),
            "min_signed_ms": min(deltas), "max_signed_ms": max(deltas),
            "median_signed_ms": median(deltas), "max_abs_ms": abs(largest["delta_ms"]),
            "worst_endpoint": largest}


def compare_geometry(imported, objects, *, osu_quantization=None):
    """Compare endpoints; only native OSU conversion supplies local bounds.

    Existing strict successes are unchanged. A local-bound exception
    requires a complete measurement for every endpoint, not a global
    BPM tolerance. The caller must still verify the replay clock.
    """
    imported = sorted(imported, key=lambda n: (n[0], n[1]))
    objects = sorted(objects, key=lambda n: (n[0], n[1]))
    if not imported or len(imported) != len(objects):
        raise ValueError("source object count differs from import")
    heads, tails = [], []
    invalid_duration = False
    for (c, h, t), (col, head, tail, subtype) in zip(imported, objects):
        if c != col or (t is None) != (tail is None):
            raise ValueError("source lane or note type differs from import")
        delta = head - h
        if not math.isfinite(delta):
            raise ValueError("chart head geometry differs by over 1ms")
        heads.append({"column": c, "imported_ms": h, "candidate_ms": head,
                      "delta_ms": delta})
        if tail is not None:
            delta = tail - t
            if not math.isfinite(delta):
                raise ValueError("chart tail geometry differs by over 1ms or invalid duration")
            invalid_duration |= tail <= head
            tails.append({"column": c, "imported_ms": t, "candidate_ms": tail,
                          "delta_ms": delta})
    diagnostics = {"heads": endpoint_summary(heads), "tails": endpoint_summary(tails),
                   "invalid_duration": invalid_duration}
    local_ok = osu_quantization is not None and all(
        (diagnostics[part]["count"] == 0 and part not in osu_quantization)
        or (part in osu_quantization
            and osu_quantization[part]["count"] == diagnostics[part]["count"]
            and osu_quantization[part]["over_1ms"] == diagnostics[part]["over_1ms"]
            and osu_quantization[part]["over_half_local_row"] == 0)
        for part in ("heads", "tails"))
    if diagnostics["heads"]["over_1ms"] and not local_ok:
        raise GeometryMismatch("chart head geometry differs by over 1ms", diagnostics)
    if invalid_duration or (diagnostics["tails"]["over_1ms"] and not local_ok):
        raise GeometryMismatch("chart tail geometry differs by over 1ms or invalid duration",
                               diagnostics)
    return diagnostics["heads"]["max_abs_ms"], diagnostics["tails"].get("max_abs_ms", 0.0)


def simfile_objects(rows, clock):
    """Return source row identities and independent head/tail clock."""
    active, heads, mines, rolls, holds, objects = {}, {}, set(), {}, {}, []
    lifts = set()
    occupied = set()
    for beat, raw in rows:
        symbols = raw.upper()
        if len(symbols) != 4 or any(s not in "01234MFL" for s in symbols):
            raise ValueError("unsupported simfile symbol")
        row = note_row(beat)
        for c, symbol in enumerate(symbols):
            if symbol == "0":
                continue
            key = (c, row)
            if key in occupied:
                raise ValueError("duplicate source row")
            occupied.add(key)
            if symbol == "M":
                mines.add(key)
            elif symbol == "L":
                if clock.is_judgable(beat):
                    lifts.add(key)
            elif symbol == "F":
                continue
            elif symbol in ("1", "2", "4"):
                if c in active:
                    raise ValueError("overlapping source notes")
                playable = clock.is_judgable(beat)
                time = clock.seconds(beat)
                if symbol == "1":
                    if playable:
                        heads[key] = time
                        objects.append((c, time * 1000, None, None))
                else:
                    active[c] = (row, time, symbol, playable)
            elif symbol == "3":
                if c not in active:
                    raise ValueError("orphan hold/roll tail")
                start, time, kind, playable = active.pop(c)
                if row <= start:
                    raise ValueError("invalid source hold/roll span")
                if not playable:
                    # No hidden hold re-entry assumptions across unjudgeable rows.
                    raise ValueError("unjudgeable hold/roll head")
                if not clock.is_judgable(beat):
                    raise ValueError("unjudgeable hold/roll tail")
                if any(a <= row and b > start for a, b in
                       (*clock.warps.items(), *clock.fakes.items())):
                    raise ValueError("hold/roll intersects warp or fake segment")
                tail = clock.seconds(beat)
                if tail <= time:
                    raise ValueError("nonpositive hold/roll duration")
                heads[c, start] = time
                spans = holds if kind == "2" else rolls
                spans[c, start] = row
                objects.append((c, time * 1000, tail * 1000,
                                "hold" if kind == "2" else "roll"))
    if active:
        raise ValueError("unclosed source hold/roll")
    return heads, mines, rolls, holds, objects, lifts


def osu_objects(text, *, quantization=None, clock_out=None, sort_policy="stable",
                bpms_override=None, row_mapper=ms_to_row):
    data = sections(text)
    lines = data.get("HitObjects", [])
    if not lines or len(lines) != len(set(lines)):
        raise ValueError("duplicate or missing osu objects")
    if len({line.split(":", 1)[0] for line in lines}) != len(lines):
        raise ValueError("osu native object key collision")
    original = []
    for line in lines:
        fields = line.split(",")
        if len(fields) < 5:
            raise ValueError("invalid osu object")
        kind = native_stoi(fields[3])
        x, head = native_stoi(fields[0]), native_stoi(fields[2])
        if not 0 <= x < 512:
            raise ValueError("invalid osu lane")
        if kind == 128:
            if len(fields) < 6:
                raise ValueError("missing osu hold end")
            tail = native_stoi(fields[5])
            if tail <= head:
                raise ValueError("nonpositive osu hold duration")
        elif kind & 1 and not kind & 128:
            tail = None
        else:
            raise ValueError("unsupported osu object type")
        original.append((x // 128, head, tail))
    first = min(h for _, h, _ in original)
    bpms = (osu_bpms(data.get("TimingPoints", []), sort_policy=sort_policy)
            if bpms_override is None else bpms_override)
    clock = SSCWarpTiming(bpms=[(r / 48, bpm) for r, bpm in sorted(bpms.items())],
                          stops=[], delays=[], warps=[], offset=-f32(first / 1000))
    if clock_out is not None:
        clock_out.append(clock)
    anchors, holds, candidate, last = {}, {}, [], {}
    def measure_quantization(row, source_ms, candidate_ms, part):
        if quantization is None:
            return
        # Nearest-row rounding may differ by half the local row interval.
        # This bound is not evidence of historical identity; the replay
        # clock and all remaining checks must still pass.
        neighbor = row - 1 if candidate_ms > source_ms and row > 0 else row + 1
        bound = abs(clock.seconds(neighbor / 48) * 1000 - candidate_ms) / 2
        delta = abs(candidate_ms - source_ms)
        s = quantization.setdefault(part, {"count": 0, "over_1ms": 0,
            "over_half_local_row": 0, "max_half_local_row_ms": 0.0})
        s["count"] += 1
        s["over_1ms"] += delta > 1.000001
        s["over_half_local_row"] += delta > bound + 0.001
        s["max_half_local_row_ms"] = max(s["max_half_local_row_ms"], bound)

    for c, h, t in sorted(original, key=lambda n: (n[0], n[1])):
        row = row_mapper(h - first, bpms)
        end = row if t is None else row_mapper(t - first, bpms)
        if c in last and row <= last[c]:
            raise ValueError("osu native row overlap or collision")
        if t is not None and end - row <= 1:
            # With LiftsOnOsuHolds the native loader shortens the hold
            # by one row; a one-row hold can become a tap instead.
            raise ValueError("osu hold too short for unambiguous lift conversion")
        last[c] = end
        time = clock.seconds(row / 48)
        anchors[c, row] = time
        if t is not None:
            holds[c, row] = end
        tail = None if t is None else clock.seconds(end / 48) * 1000
        measure_quantization(row, h, time * 1000, "heads")
        if tail is not None:
            measure_quantization(end, t, tail, "tails")
        candidate.append((c, time * 1000, tail, None if t is None else "hold"))
    return anchors, holds, original, candidate


def osu_lifts_disabled(root):
    """Read current preference only; never change installation settings."""
    path = Path(root) / "Save" / "Preferences.ini"
    if not path.is_file():
        return False
    try:
        rows = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        return False
    values = [s.split("=", 1)[1].strip().casefold() for s in rows
              if "=" in s and s.split("=", 1)[0].strip().casefold() == "liftsonosuholds"]
    return len(values) == 1 and values[0] in ("0", "false")


def full_geometry(chart, *, sort_policy="stable"):
    if chart.get("source_ambiguous") or chart.get("od_ambiguous"):
        raise ValueError("ambiguous chart source")
    if chart.get("warnings") or chart.get("zero_duration_holds"):
        raise ValueError("chart normalization warnings")
    kind, original, _, _ = chart_source(chart)
    if sort_policy != "stable" and kind != "original_osu":
        raise ValueError("alternate timing order requires osu")
    mines, rolls = set(), {}
    quantization = {}
    if kind == "original_osu":
        clocks = []
        anchors, holds, raw, objects = osu_objects(
            original, quantization=quantization, clock_out=clocks, sort_policy=sort_policy)
        row_clock = clocks[0]
        # Native loader may place a lift at the original end row.
        # This is a possible source identity, not proof the setting was on.
        lifts = {(c, end) for (c, _), end in holds.items()}
        if sorted(raw, key=lambda n: (n[0], n[1])) != sorted(
                (tuple(n) for n in chart["notes"]), key=lambda n: (n[0], n[1])):
            raise ValueError("original osu geometry differs from import")
        if anchors != source_anchors(chart, sort_policy=sort_policy):
            raise ValueError("osu head clock disagrees with independent audit")
        notes = raw
    else:
        data = loader.load_chart_file(Path(chart["path"]))
        matches = [c for c in data["charts"] if c["index"] == chart["chart_index"]]
        if len(matches) != 1:
            raise ValueError("chart index unresolved")
        selected = matches[0]
        row_clock = sm_timing_clock(data, selected)
        anchors, mines, rolls, holds, objects, lifts = simfile_objects(
            loader._parse_sm_rows(selected["note_data"]), row_clock)
        if anchors != source_anchors(chart):
            raise ValueError("simfile head clock disagrees with independent audit")
        notes = [(c, h, t if subtype == "hold" else None)
                 for c, h, t, subtype in objects]
    if mines.intersection(anchors):
        raise ValueError("source mine overlaps playable head")
    if hashlib.sha256(Path(chart["path"]).read_bytes()).hexdigest() != chart["file_sha256"]:
        raise ValueError("chart changed during geometry validation")
    decimal_evidence = None
    try:
        head_delta, tail_delta = compare_geometry(
            chart["notes"], objects,
            osu_quantization=quantization if kind == "original_osu" else None)
    except GeometryMismatch as exc:
        exc.diagnostics["source_format"] = chart["format"]
        if kind == "original_osu":
            exc.diagnostics["local_row_quantization"] = quantization
        exc.anchors, exc.mines, exc.lifts = anchors, mines, lifts
        if kind == "original_osu":
            raise
        try:
            from .replay_sm_precision import verify_decimal_truncation
            corrected, decimal_evidence = verify_decimal_truncation(
                data, selected, chart["notes"], objects, row_clock)
            head_delta, tail_delta = compare_geometry(corrected, objects)
        except ValueError as failure:
            exc.diagnostics["decimal_truncation_failure"] = str(failure)
            try:
                from .replay_sm_precision import verify_decimal_row_segments
                corrected, decimal_evidence = verify_decimal_row_segments(
                    data, selected, chart["notes"], objects, row_clock)
                head_delta, tail_delta = compare_geometry(corrected, objects)
            except ValueError as row_failure:
                exc.diagnostics["decimal_row_segments_failure"] = str(row_failure)
                raise exc from row_failure
        decimal_evidence["original_geometry"] = exc.diagnostics
    policy = (decimal_evidence["policy"] if decimal_evidence is not None
              else "osu_local_row_quantization"
              if kind == "original_osu" and max(head_delta, tail_delta) > 1.000001
              else "strict_1ms")
    return Geometry(anchors, sorted(notes, key=lambda n: (n[1], n[0])),
                    mines, rolls, holds, head_delta, tail_delta, lifts,
                    policy, decimal_evidence or quantization, row_clock)


def validate_full_markers(timeline, geometry, *, diagnostics=None,
                          corroborated_early_misses=frozenset()):
    """Validate native marker ownership; judgment uses raw inputs, not markers."""
    counts = {"ignored_mine_markers": 0, "ignored_roll_drop_markers": 0,
              "native_hold_drop_markers": 0, "ignored_lift_markers": 0,
              "lift_input_references": 0}
    for e in timeline.events:
        if e.nearest_row >= 0 and e.note_type == 5:
            if (e.column, e.nearest_row) not in geometry.lifts:
                raise ValueError("unmatched lift reference")
            counts["lift_input_references"] += 1
    for m in timeline.markers:
        key = (m.column, m.row)
        if m.kind == "mine" and key in geometry.mines:
            counts["ignored_mine_markers"] += 1
        elif m.kind == "miss" and m.note_type == 5:
            if key not in geometry.lifts:
                raise ValueError("unmatched lift miss marker")
            counts["ignored_lift_markers"] += 1
        elif m.kind == "miss" and key in geometry.anchors:
            expected_type = 2 if key in geometry.holds or key in geometry.rolls else 1
            if m.note_type != expected_type:
                raise ValueError("miss marker note type differs from source")
            if expected_type == 2 and m.note_subtype != int(key in geometry.rolls):
                raise ValueError("miss marker hold subtype differs from source")
        elif m.kind == "hold_drop":
            # All X records must be validated before H/X association.
            continue
        else:
            if diagnostics is not None:
                diagnostics["unmatched_marker_diagnostic"] = {
                    "kind": m.kind, "column": m.column, "row": m.row,
                    "note_type": m.note_type, "note_subtype": m.note_subtype,
                    "source_head": key in geometry.anchors,
                    "source_mine": key in geometry.mines,
                    "source_lift": key in geometry.lifts}
            raise ValueError("unmatched replay marker")
    from .replay_hold_association import associate_hold_markers
    try:
        associations = associate_hold_markers(timeline, geometry, diagnostics=diagnostics,
                                             corroborated_early_misses=corroborated_early_misses)
    except ValueError:
        if diagnostics is not None:
            # Preserve the v5 nearest-span diagnostic for the failing marker.
            records = diagnostics.get("hold_marker_associations", [])
            if records:
                m = records[-1]
                spans = geometry.rolls if m["subtype"] == 1 else geometry.holds
                same_lane = [(start, end) for (col, start), end in spans.items()
                             if col == m["column"]]
                row = m["row"]
                nearest = sorted(same_lane, key=lambda span: (
                    max(span[0] - row, row - span[1], 0), span[0]))[:3]
                diagnostics["hold_drop_diagnostic"] = {
                    "column": m["column"], "row": row, "subtype": m["subtype"],
                    "owner_count": len(m["direct_heads"]),
                    "same_lane_span_count": len(same_lane),
                    "nearest_spans": [{"head_row": start, "tail_row": end,
                        "marker_minus_head_rows": row - start,
                        "marker_minus_tail_rows": row - end,
                        "duration_rows": end - start} for start, end in nearest]}
        raise
    for record in associations:
        counts["ignored_roll_drop_markers" if record["subtype"] == 1
               else "native_hold_drop_markers"] += 1
    if associations:
        counts["missed_head_expiry_markers"] = sum(
            a["policy"] == "missed_head_expiry" for a in associations)
        counts["hold_markers_outside_associated_span"] = sum(
            a["outside_span"] for a in associations)
        counts["hold_markers_overriding_other_span"] = sum(
            a["overrides_other_span"] for a in associations)
    return counts
