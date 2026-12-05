import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from tracker.desktop_judgments import parse_v2,wife3,detail

class JudgmentTests(unittest.TestCase):
    def test_native_offsets_and_penalties(self):
        events,counts,drops,mines=parse_v2("0 0.001 0\n48 -0.03 1\n96 1.000000 2 2\nH 120 2\n144 0 3 4\n")
        self.assertEqual(counts,[1,1,0,0,0,1])
        self.assertEqual((drops,mines),(1,1))
        self.assertEqual(events[2],[96,None,2,5,-5.5])
        self.assertEqual(events[3][4],-4.5)
        self.assertEqual(events[4][4],-7.)
        self.assertEqual(wife3(0),2.)
        self.assertEqual(wife3(65),0.)
        self.assertEqual(wife3(180),-5.5)
    def test_native_fc_not_simulated_miss(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);directory=root/"Save/ReplaysV2";directory.mkdir(parents=True)
            (directory/"S1").write_text("0 0 0\n48 0.01 1\n")
            native={"counts":[2,0,0,0,0,0],"normalized":[2,0,0,0,0,0],"judge_scale":1,"wife_version":3,"let_go":0,"hold_missed":0,"mines":0}
            play={"score_key":"S1","native_judgments":native,"judgments":[0,1,0,0,0,0,1]}
            result=detail(root,None,play)
            self.assertTrue(result["complete"])
            self.assertEqual(result["native"]["counts"][-1],0)
            self.assertEqual(len(result["events"]),2)
            (directory/"S1").write_text("0 0 0\n")
            self.assertFalse(detail(root,None,play)["complete"])
    def test_reject_bad_coordinates(self):
        for text in ("0 0 5","0 0 0\n0 0 0","0 nan 1","0 0"):
            with self.assertRaises(ValueError):parse_v2(text)
if __name__=="__main__":unittest.main()
