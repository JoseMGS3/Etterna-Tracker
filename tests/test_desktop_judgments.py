import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from tracker.desktop_judgments import parse_v2,wife3,detail,manip_samples,mean_interval,native_summary
from types import SimpleNamespace
from unittest.mock import patch

class JudgmentTests(unittest.TestCase):
    def test_native_missed_hold_xml_name(self):
        s=SimpleNamespace(tap_scores={},normalized_tap_scores={},hold_scores={"MissedHold":3,"LetGo":1},wife_score=.95,wife_version=3,judge_scale=1.)
        self.assertEqual(native_summary(s)["hold_missed"],3)
        s.hold_scores["Missed"]=2
        self.assertIsNone(native_summary(s)["hold_missed"])
        s.hold_scores={}
        self.assertIsNone(native_summary(s)["hold_missed"])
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
    def test_mf_known_alternation_rate_and_hand(self):
        anchors={};events=[]
        for lane in range(4):
            for i in range(3):
                row=2*i+lane%2;anchors[lane,row]=row*.05
                events.append([row,20 if lane==1 else 0,lane,0,2])
        samples=manip_samples(events,anchors,set(),1)
        left=[s[2] for s in samples if s[1]<2]
        right=[s[2] for s in samples if s[1]>=2]
        self.assertEqual((len(left),len(right)),(5,5))
        self.assertTrue(all(abs(x-.4)<1e-12 for x in left))
        self.assertTrue(all(x==0 for x in right))
        faster=manip_samples(events,anchors,set(),2)
        self.assertAlmostEqual(sum(s[2] for s in faster)/len(faster),.4)
    def test_mf_ignores_nonhits_lifts_and_outlier(self):
        events=[[0,0,0,0,2],[2,0,0,0,2],[4,0,0,0,2],[1,100,1,4,0],[3,100,1,4,0],[5,100,1,4,0],
                [6,None,2,5,-5.5],[7,None,3,6,-4.5],[8,None,3,7,-7],[9,0,1,0,2]]
        anchors={(e[2],e[0]):e[0]*.05 for e in events if e[1] is not None and e[0]!=9}
        self.assertEqual(manip_samples(events,anchors,{(1,9)},1),[])
        self.assertIsNone(mean_interval([(0,0,0),(0,1,0)]))
        with self.assertRaises(ValueError):manip_samples(events,anchors,set(),1)
    def test_mf_simultaneous_chords_do_not_pair_with_each_other(self):
        events=[[r,10*l,l,0,2] for r in (0,2,4) for l in (0,1)]
        anchors={(l,r):r*.05 for r in (0,2,4) for l in (0,1)}
        samples=manip_samples(events,anchors,set(),1)
        self.assertEqual(len(samples),4)
        self.assertTrue(all(s[0]>0 for s in samples))
    def test_mf_failure_does_not_remove_native_statistics(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);directory=root/"Save/ReplaysV2";directory.mkdir(parents=True)
            (directory/"S1").write_text("0 0 0\n")
            native={"counts":[1,0,0,0,0,0],"normalized":[1,0,0,0,0,0],"judge_scale":1,"wife_version":3,"let_go":0,"hold_missed":0,"mines":0}
            with patch("tracker.desktop_judgments.manip_detail",side_effect=ValueError("missing timing")):
                out=detail(root,None,{"score_key":"S1","native_judgments":native})
            self.assertTrue(out["complete"])
            self.assertEqual(len(out["events"]),1)
            self.assertEqual(out["manip"]["samples"],[])
            self.assertEqual(out["manip"]["reason"],"missing timing")
if __name__=="__main__":unittest.main()
