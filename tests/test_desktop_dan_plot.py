import unittest
from tracker.desktop_dan_plot import validate_trace,release_evidence
from tracker.replay_judge import UPSTREAM_REV

class DanTraceTests(unittest.TestCase):
    def test_counts_and_components(self):
        request={"chart_category":"rice","notes":[[0,0,30],[1,60,None]]}
        expected=[0,1,0,0,0,0,1]
        trace={"revision":UPSTREAM_REV,"mode":"stable","counts":expected,
            "events":[{"index":0,"kind":"hold-combined","judgment":6,"offset":130},
                      {"index":1,"kind":"note","judgment":1,"offset":0}]}
        self.assertIs(validate_trace(trace,request,expected),trace)
        with self.assertRaises(ValueError):validate_trace(trace,request,[0,2,0,0,0,0,0])
        trace["events"][0]["kind"]="hold-tail"
        with self.assertRaises(ValueError):validate_trace(trace,request,expected)
    def test_release_evidence_does_not_change_scoring(self):
        request={"rate":1., "global_offset":0., "notes":[
            [3,63800,64023],[3,128570,128797.27],[0,1000,1200],
            [1,-50,0],[2,2000,2500],[2,3000,3100],[0,4000,None],
            [0,5000,5200],[0,6000,6200]],
            "events":[{"column":1,"is_press":False,"song_seconds":0.},
                      {"column":0,"is_press":False,"song_seconds":1.1},
                      {"column":2,"is_press":False,"song_seconds":2.75},
                      {"column":1,"is_press":False,"song_seconds":3.1},
                      {"column":0,"is_press":False,"song_seconds":6.25}]}
        raw=[0,0,1100,0,2750,3100,None,None,6250]
        trace={"windows":{"miss":165.5},"events":[
            {"index":i,"release_time":r,"judgment":6,"head_offset":127.5,"tail_offset":155.25}
            for i,r in enumerate(raw)]}
        result=release_evidence(request,trace)
        self.assertEqual([e["release_evidence"] for e in result],
            ["before_head","before_head","matched","matched","matched","unmatched",
             "not_applicable","unavailable","matched"])
        self.assertEqual([e["recorded_release_offset"] for e in result],
            [None,None,-100,0,250,None,None,None,50])
        for old,new in zip(trace["events"],result):
            self.assertEqual({k:new[k] for k in old},old)
            self.assertNotIn("release_evidence",old)

    def test_release_evidence_uses_same_rate_and_global_offset(self):
        request={"rate":1.5,"global_offset":-.2,"notes":[[0,1000,1500]],
                 "events":[{"column":0,"is_press":False,"song_seconds":1.75}]}
        trace={"windows":{"miss":200},"events":[{"index":0,"release_time":1450.}]}
        self.assertEqual(release_evidence(request,trace)[0]["recorded_release_offset"],-50.)

if __name__=="__main__":unittest.main()
