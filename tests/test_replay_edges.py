import os
import unittest
from dataclasses import replace
from tracker.replay_events import InputHeader, InputEvent, InputTimeline, InputMarker
from tracker.replay_edges import recover_isolated_edges, input_anomaly_details, recover_failed_preroll
from tracker.replay_judge import prepare_request, ReplayJudge

H = InputHeader("X","S",1,0,0,"nomods",0,3)
NOTES = [(0,1162,1300),(1,1500,None)]
CLOCK = {"anchors":2,"unmatched_press_references":0,"global_corrected_max_abs_ms":0.01}

def event(c,press,ms,row=-1):
    return InputEvent(c,press,ms/1000,row,0,1 if row >= 0 else 9,3)

# Reduced Angel's Ladder timing pattern; no user chart/replay distributed.
PREFIX = (event(1,True,-4754),event(2,True,-4745),event(0,True,-4730),
          event(2,False,-4830),event(0,False,-4817),event(1,False,-4740),
          event(0,True,-4680),event(2,True,-4661),event(2,False,-4580),
          event(0,False,-4547))
BODY = (event(0,True,1162,48),event(0,False,1300,48),
        event(1,True,1500,96),event(1,False,1540,96))
SUFFIX = (event(2,True,4000),)
MARKS = (InputMarker("miss",120,3,1,3),)

class IsolatedEdgesTests(unittest.TestCase):
    def test_preroll_preserves_all_gameplay_events(self):
        t = InputTimeline(H,PREFIX+BODY,MARKS)
        fixed,audit = recover_isolated_edges(t,NOTES)
        self.assertEqual(fixed.events,BODY)
        self.assertEqual(fixed.markers,MARKS)
        self.assertEqual(t.events,PREFIX+BODY)
        self.assertEqual(audit["prefix_events"],10)
        self.assertEqual(audit["suffix_events"],0)
        self.assertEqual(input_anomaly_details(t,NOTES)["counts"]["same_lane_backwards"],2)

    def test_postroll_and_both_edges(self):
        for prefix in ((),PREFIX):
            fixed,audit = recover_isolated_edges(InputTimeline(H,prefix+BODY+SUFFIX,MARKS),NOTES)
            self.assertEqual(fixed.events,BODY)
            self.assertEqual(audit["suffix_events"],1)
            self.assertEqual(audit["prefix_events"],len(prefix))

    def test_reject_in_gameplay_or_referenced_or_crossing_state(self):
        cases = (
            PREFIX[:-1]+BODY,  # key remains pressed across boundary
            (replace(PREFIX[0],nearest_row=10),)+PREFIX[1:]+BODY,
            tuple(replace(e,song_seconds=e.song_seconds+5.8) for e in PREFIX)+BODY,
            BODY[:-1],  # actual scored press remains held
            BODY[:-1]+(event(2,True,4000),),
            BODY+(event(2,True,4000,200),),
            (event(2,True,-5000),event(2,False,1200))+BODY,
        )
        for events in cases:
            with self.subTest(events=events):
                with self.assertRaises(ValueError):
                    recover_isolated_edges(InputTimeline(H,events,()),NOTES)

    def test_initial_release_only_and_multiple_lanes(self):
        for prefix in ((event(3,False,-4524),),
                       (event(3,False,-4524),event(1,False,-4510)),
                       (event(3,False,-4900),)+PREFIX):
            timeline = InputTimeline(H,prefix+BODY,MARKS)
            fixed,audit = recover_isolated_edges(timeline,NOTES)
            self.assertEqual(fixed.events,BODY)
            self.assertEqual(fixed.markers,MARKS)
            self.assertEqual(fixed.header,H)
            self.assertEqual(timeline.events,prefix+BODY)
            self.assertEqual(audit["policy"],"isolated_unknown_initial_state_v2")
            self.assertEqual(audit["initial_release_columns"],
                             [1,3] if len(prefix)==2 else [3])
            self.assertEqual(audit["prefix_events"],len(prefix))
            self.assertEqual(audit["excluded_referenced_events"],0)

    def test_unknown_initial_state_with_suffix(self):
        prefix = (event(3,False,-4524),)+PREFIX
        fixed,audit = recover_isolated_edges(
            InputTimeline(H,prefix+BODY+SUFFIX,MARKS),NOTES)
        self.assertEqual(fixed.events,BODY)
        self.assertEqual(audit["prefix_events"],len(prefix))
        self.assertEqual(audit["suffix_events"],1)
        self.assertEqual(audit["initial_release_count"],1)

    def test_unknown_initial_state_rejects_contradictions(self):
        initial = (event(3,False,-4900),)
        cases = (
            initial+(event(3,False,-4800),)+BODY,
            (event(3,True,-4900),event(3,False,-4800),
             event(3,False,-4700))+BODY,
            initial+(event(2,True,-4700),)+BODY,
            initial+(event(2,True,-4700),event(2,False,1200))+BODY,
            initial+(event(3,True,-4800),event(3,True,-4700),
                     event(3,False,-4600))+BODY,
            (event(3,False,-4900,10),)+BODY,
            (event(3,False,1000),)+BODY,
            initial+BODY+(event(3,False,4000),),
            initial+BODY[:-1],
            initial+BODY+(event(3,False,1500),),
            initial, # no gameplay retained
        )
        for events in cases:
            with self.subTest(events=events):
                with self.assertRaises(ValueError):
                    recover_isolated_edges(InputTimeline(H,events,()),NOTES)

    def test_neutral_subboundary_keeps_late_gameplay_release(self):
        # The maximal postroll block starts with a real gameplay release;
        # the neutral sub-boundary is after that release.
        body = BODY[:-1]+(event(1,False,3500),)
        suffix = (event(2,True,4000),event(3,True,4100))
        t = InputTimeline(H,body+suffix,MARKS)
        fixed,audit = recover_isolated_edges(t,NOTES)
        self.assertEqual(fixed.events,body)
        self.assertEqual(fixed.markers,MARKS)
        self.assertEqual(audit["policy"],"isolated_neutral_edge_boundaries_v3")
        self.assertEqual(audit["discarded_suffix_held_at_end"],[2,3])
        self.assertEqual(audit["excluded_referenced_events"],0)
        with self.assertRaises(ValueError):
            recover_isolated_edges(InputTimeline(H,BODY[:-1]+suffix,MARKS),NOTES)
        with self.assertRaises(ValueError):
            recover_isolated_edges(InputTimeline(H,body+(event(2,True,4000,200),),MARKS),NOTES)

    def test_retained_release_crosses_guard_without_scoring_overlap(self):
        # First head 1.162s; original guard begins at .162s.
        early=(event(3,False,-4500),event(2,True,100),event(2,False,200))
        t=InputTimeline(H,early+BODY,MARKS)
        fixed,audit=recover_isolated_edges(t,NOTES)
        self.assertEqual(fixed.events,early[1:]+BODY)
        self.assertEqual(fixed.markers,MARKS)
        self.assertEqual(audit["policy"],"isolated_neutral_retained_release_v4")
        self.assertAlmostEqual(audit["retained_guard_crossing_releases"][0]["seconds_before_first_head_at_rate"],.962)
        for release in (event(2,False,300),event(2,False,200,48)):
            with self.assertRaises(ValueError):
                recover_isolated_edges(InputTimeline(H,early[:2]+(release,)+BODY,MARKS),NOTES)

    def test_rate_and_offset_guard(self):
        h = replace(H,rate=1.5,global_offset=0.2)
        # Corrected edge is 100ms before first head: cannot remove it.
        bad = (event(2,True,800),event(2,False,790))+BODY
        with self.assertRaises(ValueError):
            recover_isolated_edges(InputTimeline(h,bad,()),NOTES)

    @unittest.skipUnless(os.environ.get("ETTERNA_REPLAY_REFERENCE"),
                         "pinned upstream checkout not configured")
    def test_pinned_worker_equivalence_valid_irrelevant_edges(self):
        # The invalid original cannot be judged. Compare a legitimate
        # chronological prefix/suffix with the same scoring projection.
        prefix = (event(2,True,-4800),event(2,False,-4600))
        suffix = (event(2,True,4000),event(2,False,4100))
        with ReplayJudge(os.environ["ETTERNA_REPLAY_REFERENCE"]) as worker:
            for category in ("rice","ln","hybrid"):
                for rate,offset in ((1,0),(1.5,-0.2),(0.75,0.1)):
                    h = replace(H,rate=rate,global_offset=offset)
                    for od in (0,8.5,10):
                        def req(events):
                            return prepare_request(InputTimeline(h,events,()),NOTES,od,CLOCK,
                                                   chart_category=category)
                        self.assertEqual(worker.judge(req(prefix+BODY+suffix)),
                                         worker.judge(req(BODY)))
                        recovered,_ = recover_isolated_edges(
                            InputTimeline(h,PREFIX+BODY+SUFFIX,()),NOTES)
                        self.assertEqual(worker.judge(req(recovered.events)),worker.judge(req(BODY)))
                        initial_release = (event(3,False,-4900),)
                        recovered,audit = recover_isolated_edges(
                            InputTimeline(h,initial_release+PREFIX+BODY+SUFFIX,()),NOTES)
                        self.assertEqual(audit["initial_release_count"],1)
                        self.assertEqual(worker.judge(req(recovered.events)),worker.judge(req(BODY)))

    def test_failed_preroll_keeps_open_ending_and_original_times(self):
        t=InputTimeline(H,(event(3,False,-5000),)+PREFIX+BODY[:-1],MARKS)
        fixed,proof=recover_failed_preroll(t,NOTES)
        # The first safe neutral boundary removes the orphan initial release
        # and the six inverted-prefix events, not the four clean preroll events.
        self.assertEqual(proof["prefix_events"],7)
        self.assertEqual(fixed.events,PREFIX[6:]+BODY[:-1])
        self.assertEqual(fixed.events,t.events[proof["prefix_events"]:])
        self.assertEqual(fixed.markers,MARKS)
        self.assertEqual(proof["excluded_referenced_events"],0)
        self.assertEqual(proof["held_at_end"],[1])
        bad=replace(t,events=(replace(t.events[0],nearest_row=48),)+t.events[1:])
        with self.assertRaises(ValueError):
            recover_failed_preroll(bad,NOTES)
