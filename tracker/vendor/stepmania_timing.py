"""XDC1 timing for explicit SSC warps (48 note rows per beat).

Reference: Etterna TimingData::FindEvent, GetElapsedTimeInternal and
IsWarpAtRow. Keep elapsed-time warping distinct from row judgeability.
"""
from bisect import bisect_right
import math

ROWS_PER_BEAT = 48


def note_row(beat):
    value = float(beat) * ROWS_PER_BEAT
    if not math.isfinite(value):
        raise ValueError("Nonfinite SSC timing row")
    return math.floor(value + 0.5) if value >= 0 else math.ceil(value - 0.5)


def _row_values(pairs, name, *, positive=False):
    values = {}
    for beat, value in pairs:
        if not math.isfinite(beat) or not math.isfinite(value):
            raise ValueError(f"Nonfinite SSC {name} segment")
        if beat < 0 or (value <= 0 if positive else value < 0):
            raise ValueError(f"Unsupported SSC {name} segment: {beat}={value}")
        row = note_row(beat)
        if value == 0:
            values.pop(row, None)
        else:
            values[row] = value
    return values


def _ranges(pairs, name, version=0.83):
    ends = {}
    for beat, length in pairs:
        if not math.isfinite(beat) or not math.isfinite(length):
            raise ValueError(f"Nonfinite SSC {name} segment")
        if name == "WARPS" and version < 0.7 and length > beat:
            length -= beat
        if beat < 0 or length <= 0:
            raise ValueError(f"Unsupported SSC {name} segment: {beat}={length}")
        start = note_row(beat)
        length_rows = note_row(length)
        if length_rows <= 0:
            ends.pop(start, None)
        else:
            ends[start] = start + length_rows
    return ends


class SSCWarpTiming:
    """Precompute timing-event rows; queries cost O(log number of events)."""

    def __init__(self, *, bpms, stops, delays, warps, offset, version=0.83,
                 fakes=()):
        if not math.isfinite(offset) or not math.isfinite(version):
            raise ValueError("Nonfinite SSC offset or version")
        bpms = _row_values(bpms, "BPMS", positive=True)
        self.stops = _row_values(stops, "STOPS")
        self.delays = _row_values(delays, "DELAYS")
        self.warps = _ranges(warps, "WARPS", version)
        self.fakes = _ranges(fakes, "FAKES")
        self.warp_starts = sorted(self.warps)
        self.fake_starts = sorted(self.fakes)
        if not bpms:
            bpms = {0: 60.0}
        first = min(bpms)
        if first != 0:
            bpms[0] = bpms.pop(first)

        # Nested warps extend (never shorten) the active elapsed-time warp.
        self.rows = sorted({0, *bpms, *self.stops, *self.delays,
                            *self.warps, *self.warps.values()})
        self.markers = []
        self.after = []
        self.slopes = []
        current = -offset
        prev = 0
        bpm = bpms[0]
        destination = 0
        for row in self.rows:
            current += (row - max(prev, min(row, destination))) * 60.0 / (ROWS_PER_BEAT * bpm)
            bpm = bpms.get(row, bpm)
            current += self.delays.get(row, 0.0)
            self.markers.append(current)
            current += self.stops.get(row, 0.0)
            destination = max(destination, self.warps.get(row, 0))
            self.after.append(current)
            self.slopes.append(0.0 if row < destination else 60.0 / (ROWS_PER_BEAT * bpm))
            prev = row

    def seconds(self, beat):
        row = note_row(beat)
        index = bisect_right(self.rows, row) - 1
        if index < 0:
            raise ValueError("Negative SSC note row")
        if row == self.rows[index]:
            return self.markers[index]
        return self.after[index] + (row - self.rows[index]) * self.slopes[index]

    @staticmethod
    def _in_segment(row, starts, ends):
        index = bisect_right(starts, row) - 1
        return index >= 0 and row < ends[starts[index]]

    def is_judgable(self, beat):
        row = note_row(beat)
        if self._in_segment(row, self.fake_starts, self.fakes):
            return False
        if self._in_segment(row, self.warp_starts, self.warps):
            return row in self.stops or row in self.delays
        return True

# NotesLoaderSM.h: values strictly above this threshold are instant warps.
FAST_BPM_WARP = 9999999.0


def sm_requires_warp_timing(bpms, stops):
    return (any(not math.isfinite(beat) or not math.isfinite(bpm)
                or bpm <= 0 or bpm > FAST_BPM_WARP for beat, bpm in bpms)
            or any(not math.isfinite(beat) or not math.isfinite(stop)
                   or beat < 0 or stop < 0 for beat, stop in stops))


def convert_sm_timing(*, bpms, stops, delays, offset, fakes=()):
    """Convert legacy SM negative-time changes into ordinary timing segments.

    Based on Etterna SMLoader::ProcessBPMsAndStops. While a warp is
    active, negative travel accumulates a debt and positive travel or
    stops repay it. Only surplus time becomes playable time.
    """
    if not math.isfinite(offset):
        raise ValueError("Nonfinite SM offset")
    for pairs in (bpms, stops, delays, fakes):
        if any(not math.isfinite(b) or not math.isfinite(v) for b, v in pairs):
            raise ValueError("Nonfinite SM timing segment")

    bpm_changes = sorted(((b, v) for b, v in bpms if v != 0), key=lambda p: p[0])
    stop_changes = sorted(((b, v) for b, v in stops if v != 0), key=lambda p: p[0])
    offset -= sum(v for b, v in stop_changes if b < 0)

    def normal(bpm):
        return 0 < bpm <= FAST_BPM_WARP

    initial = [v for b, v in bpm_changes if b <= 0]
    future = [(b, v) for b, v in bpm_changes if b > 0]
    bpm = initial[-1] if initial else (future[0][1] if future else 60.0)
    # Supply a positive reference BPM even for a chart starting in a warp.
    reference = bpm if normal(bpm) else next(
        (v for _, v in future if normal(v)), 60.0)
    out_bpms = [(0.0, reference)]
    out_stops = []
    out_warps = []
    start = None if normal(bpm) else 0.0
    pre_bpm = reference
    debt = 0.0
    prev = 0.0
    events = [(b, 0, v) for b, v in future]
    events += [(b, 1, v) for b, v in stop_changes if b >= 0]
    events.sort(key=lambda event: (event[0], event[1]))

    def emit_warp(end):
        if end > start:
            out_warps.append((start, end - start))
        if normal(bpm) and bpm != pre_bpm:
            out_bpms.append((start, bpm))

    for beat, kind, value in events:
        if start is not None and bpm <= FAST_BPM_WARP:
            debt += (beat - prev) * 60.0 / bpm
            if normal(bpm) and debt > 0:
                emit_warp(beat - debt * bpm / 60.0)
                start = None
        prev = beat

        if kind == 0:
            if start is None:
                if normal(value):
                    out_bpms.append((beat, value))
                else:
                    start, pre_bpm, debt = beat, bpm, 0.0
            bpm = value
        elif start is None:
            if value < 0:
                start, pre_bpm, debt = beat, bpm, value
            else:
                out_stops.append((beat, value))
        else:
            debt += value
            if value > 0 and debt > 0:
                emit_warp(beat)
                out_stops.append((beat, debt))
                if normal(bpm):
                    start = None
                else:
                    start, debt = beat, 0.0

    if start is not None:
        # An unrecovered negative/infinite BPM skips the rest of the chart.
        end = prev - debt * bpm / 60.0 if normal(bpm) else 99999999.0
        emit_warp(end)

    return dict(bpms=out_bpms, stops=out_stops, delays=delays,
                warps=out_warps, offset=offset, fakes=fakes)

