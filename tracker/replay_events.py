"""Preserve the original Etterna InputData v3 timeline before rejudging.

Song positions are seconds on the song clock; keep them unscaled and
unshifted here. A subsequent alignment step must establish their mapping
to the chart's time coordinate. Never manufacture key releases.
"""
from dataclasses import dataclass
from pathlib import Path

from .replay_audit import parse_input, read_text


@dataclass(frozen=True)
class InputHeader:
    chart_key: str
    score_key: str
    rate: float
    song_offset: float
    global_offset: float
    modifiers: str
    rng_seed: int
    version: int


@dataclass(frozen=True)
class InputEvent:
    column: int
    is_press: bool
    song_seconds: float
    nearest_row: int
    nearest_offset_seconds: float
    note_type: int
    note_subtype: int


@dataclass(frozen=True)
class InputMarker:
    kind: str
    row: int
    column: int
    note_type: int | None = None
    note_subtype: int | None = None


@dataclass(frozen=True)
class InputTimeline:
    header: InputHeader
    events: tuple[InputEvent, ...]
    markers: tuple[InputMarker, ...]


def decode_input_timeline(text, score):
    """Verify format and profile identity, retain all fields in file order."""
    parse_input(text, score)
    lines = text.splitlines()
    ck, sk, rate, song, glob, mods, seed, version = lines[0].split()
    header = InputHeader(ck, sk, float(rate), float(song), float(glob),
                         mods, int(seed), int(version))
    events, markers = [], []
    for line in lines[1:]:
        t = line.split()
        if t[0] == "H":
            # Native Replay.cpp omits subtype for ordinary holds (0).
            # Its reader defaults an omitted subtype to TapNoteSubType_Hold.
            markers.append(InputMarker("hold_drop", int(t[1]), int(t[2]),
                                       note_subtype=int(t[3]) if len(t) == 4 else 0))
        elif t[0] == "M":
            markers.append(InputMarker("mine", int(t[1]), int(t[2])))
        elif t[0] == "X":
            # Etterna's X records are column, row, type, subtype.
            markers.append(InputMarker("miss", int(t[2]), int(t[1]),
                                       int(t[3]), int(t[4])))
        else:
            events.append(InputEvent(int(t[0]), t[1] == "1", float(t[2]),
                                     int(t[3]), float(t[4]), int(t[5]), int(t[6])))
    return InputTimeline(header, tuple(events), tuple(markers))


def load_input_timeline(path, score, *, compressed):
    return decode_input_timeline(read_text(Path(path), compressed=compressed), score)


def inspect_timeline(timeline, key_count):
    """Report possible problems without sorting, dropping or repairing events."""
    down = set()
    previous = None
    backwards = duplicate_presses = orphan_releases = outside_columns = 0
    for event in timeline.events:
        if previous is not None and event.song_seconds < previous:
            backwards += 1
        previous = event.song_seconds
        if not 0 <= event.column < key_count:
            outside_columns += 1
            continue
        if event.is_press:
            if event.column in down:
                duplicate_presses += 1
            down.add(event.column)
        else:
            if event.column not in down:
                orphan_releases += 1
            down.discard(event.column)
    return {"event_count": len(timeline.events),
            "backwards_events": backwards, "duplicate_presses": duplicate_presses,
            "orphan_releases": orphan_releases, "outside_columns": outside_columns,
            "held_at_end": sorted(down),
            "outside_marker_columns": sum(not 0 <= m.column < key_count for m in timeline.markers)}


def canonicalize_cross_lane_order(timeline, key_count=4):
    """Only reorder across lanes, never within a physical key's history.

    Etterna records a timestamp per event. A stable merge of independently
    chronological key histories preserves every recorded transition and time.
    Reject any state inconsistency, including an unreleased key at the end.
    """
    from dataclasses import replace
    before = inspect_timeline(timeline, key_count)
    if not before["backwards_events"]:
        return timeline
    previous = {}
    for event in timeline.events:
        if event.song_seconds < previous.get(event.column, float("-inf")):
            raise ValueError("same-lane input timestamps go backwards")
        previous[event.column] = event.song_seconds
    ordered = replace(timeline, events=tuple(sorted(timeline.events,
                                                     key=lambda e: e.song_seconds)))
    after = inspect_timeline(ordered, key_count)
    if any(after[k] for k in ("backwards_events", "duplicate_presses",
                             "orphan_releases", "outside_columns",
                             "outside_marker_columns", "held_at_end")):
        raise ValueError("unsupported input sequence")
    return ordered


def inspect_same_lane_order(timeline, *, max_examples=12):
    """Audit original file-order inversions; do not reorder physical inputs."""
    previous={}
    examples=[]
    count=0
    max_backwards=0.0
    for i,e in enumerate(timeline.events):
        prior=previous.get(e.column)
        if prior is not None and e.song_seconds<prior[1].song_seconds:
            j,p=prior
            delta=(p.song_seconds-e.song_seconds)*1000
            count+=1
            max_backwards=max(max_backwards,delta)
            if len(examples)<max_examples:
                examples.append({"previous_index":j,"index":i,"column":e.column,
                    "previous_song_seconds":p.song_seconds,"song_seconds":e.song_seconds,
                    "backwards_ms":delta,"previous_is_press":p.is_press,
                    "is_press":e.is_press,"previous_row":p.nearest_row,
                    "row":e.nearest_row,"previous_offset_seconds":p.nearest_offset_seconds,
                    "offset_seconds":e.nearest_offset_seconds})
        previous[e.column]=(i,e)
    return {"policy":"original_same_lane_order_audit_v1","count":count,
            "max_backwards_ms":max_backwards,"examples":examples}
