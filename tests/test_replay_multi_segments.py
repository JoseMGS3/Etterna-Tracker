import unittest
from tracker.replay_events import InputHeader,InputEvent,InputTimeline
from tracker.replay_suffix import neutral_suffix,select_suffix_notes
from tracker.replay_piecewise import hypotheses,project
from tracker.replay_clock_segments import summarize_reference_segments

def timeline(items):
    return InputTimeline(InputHeader("X","S",1.,0.,0.,"nomods",0,3),
        tuple(InputEvent(c,p,t,-1,0.,9,3) for c,p,t in items),())

class MultiSegmentTests(unittest.TestCase):
    def test_suffix_requires_neutral_and_after_omitted_times(self):
        t=timeline([(0,True,1),(0,False,2),(0,True,1.5),(0,False,1.7),
                    (1,True,2.5),(1,False,2.6),(2,True,4),(2,False,4.1)])
        suffix,cut,latest=neutral_suffix(t)
        self.assertEqual(cut,4)
        self.assertEqual(latest,2)
        self.assertEqual(suffix.events,t.events[4:])
        self.assertEqual(len(t.events),8)
        with self.assertRaises(ValueError):
            neutral_suffix(timeline([(0,True,1),(0,False,2)]))

    def test_disjoint_selection_and_hold_crossing(self):
        notes=[(0,100,None),(0,1200,3100),(1,2300,None),
               (1,4200,None),(1,4800,5600),(2,5000,None)]
        selected,lo,hi=select_suffix_notes(notes,1000,6500,[0],1000)
        self.assertEqual(lo,4100)
        self.assertEqual(hi,5500)
        self.assertEqual(selected,[3,5])
        with self.assertRaisesRegex(ValueError,"overlap"):
            select_suffix_notes(notes,1000,6500,[3],1000)

    def test_all_discrete_transition_positions_and_plateau_extremes(self):
        refs=[(i,i/10,i,i%4,.001*(i%2)) for i in range(8)]
        refs += [(i,i/10,i,i%4,-4.+.001*(i%2)) for i in range(10,18)]
        evidence=summarize_reference_segments(refs)
        cases=hypotheses(evidence,18)
        self.assertEqual({c for c,o in cases},{(8,),(9,),(10,)})
        self.assertEqual(len(cases),15)
        self.assertEqual(len(set(cases)),len(cases))

    def test_projection_preserves_raw_events_and_rejects_invalid_order(self):
        t=timeline([(0,True,1),(0,False,1.1),(1,True,2),(1,False,2.1)])
        p=project(t,(2,),(0.,-4.))
        self.assertEqual(t.events[2].song_seconds,2)
        self.assertAlmostEqual(p.events[2].song_seconds,2.004)
        self.assertEqual(p.markers,t.markers)
        with self.assertRaises(ValueError):
            project(t,(2,),(0.,1500.))
