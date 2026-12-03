import unittest

from tracker.replay_events import InputTimeline, InputHeader, InputEvent, InputMarker
from tracker.replay_geometry import Geometry, validate_full_markers
from tracker.replay_native_row_offset import recover_native_row_offset
from tracker.vendor.stepmania_timing import SSCWarpTiming
from tracker.replay_hold_association import associate_hold_markers
from tracker.replay_clock import row_offset_clock_decomposition


def header(rate=1, song_offset=0.0):
    return InputHeader("X", "S", rate, 0.0, song_offset, "nomods", 0, 3)


def geometry(*, anchors, mines=(), holds=None, rolls=None, lifts=(), clock=None):
    holds = holds or {}
    rolls = rolls or {}
    anchors = dict(anchors)
    return Geometry(
        anchors=anchors,
        notes=[],
        mines=set(mines),
        rolls=dict(rolls),
        holds=dict(holds),
        head_delta_ms=0.0,
        tail_delta_ms=0.0,
        lifts=set(lifts),
        row_clock=clock,
    )


class NativeRowOffsetTests(unittest.TestCase):
    def test_recovers_positive_offset_and_shifts_every_marker_kind(self):
        clock = SSCWarpTiming(
            bpms=[(0, 200)], stops=[], delays=[], warps=[], offset=0)
        geo = geometry(
            anchors={
                (0, 192): clock.seconds(192 / 48),
                (1, 384): clock.seconds(384 / 48),
                (2, 576): clock.seconds(576 / 48),
            },
            holds={(1, 384): 408},
            rolls={(2, 576): 648},
            mines={(3, 768)},
            lifts={(1, 432)},
            clock=clock,
        )
        events = (
            InputEvent(0, True, 0.50, 0, 0.0, 1, 3),
            InputEvent(1, False, 1.00, 192, 0.0, 2, 0),
            InputEvent(1, True, 1.125, 240, 0.0, 5, 3),
            InputEvent(2, True, 1.50, 384, 0.0, 2, 1),
            InputEvent(3, True, 2.00, 576, 0.0, 4, 3),
        )
        markers = (
            InputMarker("miss", 0, 0, 1, 3),
            InputMarker("miss", 192, 1, 2, 0),
            InputMarker("hold_drop", 222, 1, note_subtype=0),
            InputMarker("miss", 384, 2, 2, 1),
            InputMarker("mine", 576, 3),
        )
        timeline = InputTimeline(header(), events, markers)

        recovery = recover_native_row_offset(timeline, geo)

        self.assertIsNotNone(recovery)
        self.assertEqual(recovery.evidence["offset_rows"], 192)
        self.assertEqual(recovery.evidence["events_forward_checked"], 5)
        self.assertEqual(recovery.evidence["events_backward_checked"], 5)
        self.assertEqual([e.nearest_row for e in recovery.timeline.events],
                         [192, 384, 432, 576, 768])
        self.assertEqual([m.row for m in recovery.timeline.markers],
                         [192, 384, 414, 576, 768])
        self.assertEqual(
            [e.song_seconds for e in recovery.timeline.events],
            [e.song_seconds for e in timeline.events])
        self.assertEqual(
            [e.nearest_offset_seconds for e in recovery.timeline.events],
            [e.nearest_offset_seconds for e in timeline.events])

        counts = validate_full_markers(recovery.timeline, geo)
        self.assertEqual(counts["native_hold_drop_markers"], 1)
        self.assertEqual(counts["missed_head_expiry_markers"], 1)
        self.assertEqual(counts["ignored_mine_markers"], 1)

    def test_recovers_negative_offset(self):
        geo = geometry(anchors={(0, 0): 0.0, (0, 192): 1.0})
        timeline = InputTimeline(
            header(),
            (
                InputEvent(0, True, 0.0, 192, 0.0, 1, 3),
                InputEvent(0, False, 1.0, 384, 0.0, 1, 3),
            ),
            (InputMarker("miss", 384, 0, 1, 3),),
        )

        recovery = recover_native_row_offset(timeline, geo)

        self.assertIsNotNone(recovery)
        self.assertEqual(recovery.evidence["offset_rows"], -192)
        self.assertEqual([e.nearest_row for e in recovery.timeline.events],
                         [0, 192])
        self.assertEqual(recovery.timeline.markers[0].row, 192)

    def test_unshifted_references_do_not_create_a_recovery(self):
        geo = geometry(anchors={(0, 0): 0.0, (0, 192): 1.0})
        timeline = InputTimeline(
            header(),
            (InputEvent(0, True, 0.0, 0, 0.0, 1, 3),),
            (InputMarker("miss", 192, 0, 1, 3),),
        )
        self.assertIsNone(recover_native_row_offset(timeline, geo))

    def test_repeated_pattern_is_ambiguous_and_not_repaired(self):
        geo = geometry(anchors={
            (0, 192): 1.0,
            (0, 384): 2.0,
            (0, 576): 3.0,
        })
        timeline = InputTimeline(
            header(),
            (
                InputEvent(0, True, 1.0, 0, 0.0, 1, 3),
                InputEvent(0, True, 2.0, 192, 0.0, 1, 3),
            ),
            (
                InputMarker("miss", 0, 0, 1, 3),
                InputMarker("miss", 192, 0, 1, 3),
            ),
        )
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            recover_native_row_offset(timeline, geo)

    def test_partial_or_wrong_type_mapping_is_not_repaired(self):
        geo = geometry(anchors={(0, 192): 1.0})
        timeline = InputTimeline(
            header(),
            (InputEvent(0, True, 1.0, 0, 0.0, 2, 0),),
            (InputMarker("miss", 0, 0, 2, 0),),
        )
        self.assertIsNone(recover_native_row_offset(timeline, geo))


class GlobalHoldAssignmentTests(unittest.TestCase):
    def setUp(self):
        self.clock = SSCWarpTiming(
            bpms=[(0, 200)], stops=[], delays=[], warps=[], offset=0)

    def _geo(self):
        spans = {(0, 100): 102, (0, 104): 106}
        anchors = {(col, head): self.clock.seconds(head / 48)
                   for col, head in spans}
        return geometry(anchors=anchors, holds=spans, clock=self.clock)

    def test_global_constraints_resolve_individually_ambiguous_marker(self):
        geo = self._geo()
        timeline = InputTimeline(
            header(),
            (),
            (
                InputMarker("hold_drop", 133, 0, note_subtype=0),
                InputMarker("hold_drop", 138, 0, note_subtype=0),
                InputMarker("miss", 100, 0, 2, 0),
                InputMarker("miss", 104, 0, 2, 0),
            ),
        )
        diagnostics = {}

        records = associate_hold_markers(timeline, geo, diagnostics=diagnostics)

        self.assertEqual([record["candidate_heads"] for record in records],
                         [[100, 104], [104]])
        self.assertEqual([record["head_row"] for record in records], [100, 104])
        self.assertEqual([record["policy"] for record in records],
                         ["missed_head_expiry", "missed_head_expiry"])

    def test_multiple_complete_assignments_remain_unresolved(self):
        geo = self._geo()
        timeline = InputTimeline(
            header(),
            (),
            (
                InputMarker("hold_drop", 133, 0, note_subtype=0),
                InputMarker("hold_drop", 134, 0, note_subtype=0),
                InputMarker("miss", 100, 0, 2, 0),
                InputMarker("miss", 104, 0, 2, 0),
            ),
        )
        with self.assertRaisesRegex(ValueError, "ownership"):
            associate_hold_markers(timeline, geo)


class RowOffsetClockDecompositionTests(unittest.TestCase):
    def test_yuki_offset_and_192_rows_explain_minus_77ms(self):
        clock = SSCWarpTiming(
            bpms=[(0, 256)], stops=[], delays=[], warps=[], offset=-0.9955)
        timeline = InputTimeline(
            header(song_offset=-1.856),
            (
                InputEvent(0, True, 1.0, 192, 0.0, 1, 3),
                InputEvent(1, True, 2.0, 384, 0.0, 1, 3),
            ),
            (),
        )

        evidence = row_offset_clock_decomposition(timeline, clock, 192)

        self.assertAlmostEqual(
            evidence["header_to_source_origin_delta_ms"], 860.5, places=6)
        self.assertAlmostEqual(
            evidence["row_offset_elapsed_ms"]["median"], 937.5, places=6)
        self.assertAlmostEqual(
            evidence["predicted_post_offset_residual_ms"], -77.0, places=6)

    def test_alteregoism_offset_and_96_rows_explain_minus_77_546ms(self):
        clock = SSCWarpTiming(
            bpms=[(0, 220)], stops=[], delays=[], warps=[],
            offset=-1.137091040611267)
        timeline = InputTimeline(
            header(song_offset=-1.605),
            (
                InputEvent(0, True, 1.0, 96, 0.0, 1, 3),
                InputEvent(1, True, 2.0, 192, 0.0, 1, 3),
            ),
            (),
        )

        evidence = row_offset_clock_decomposition(timeline, clock, 96)

        self.assertAlmostEqual(
            evidence["header_to_source_origin_delta_ms"],
            467.908959388733, places=6)
        self.assertAlmostEqual(
            evidence["row_offset_elapsed_ms"]["median"],
            545.4545454545455, places=6)
        self.assertAlmostEqual(
            evidence["predicted_post_offset_residual_ms"],
            -77.5455860658125, places=6)


if __name__ == "__main__":
    unittest.main()
