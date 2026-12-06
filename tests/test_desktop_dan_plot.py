import unittest
from tracker.desktop_dan_plot import validate_trace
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
if __name__=="__main__":unittest.main()
