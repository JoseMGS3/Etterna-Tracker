import json
import unittest
from scripts.native_mina_leoblack import canonical,sources,REV
from scripts.native_mina_leoblack_features import restore_r25,union,interval_groups,vector,replay_bins,curves,NAMES
from scripts.native_mina_export import digest
from scripts.native_mina_leoblack_model import choose,rate_choices,CHOICES

class SourceAndCacheTests(unittest.TestCase):
    def test_pinned_upstream_blobs(self):
        files=sources()
        self.assertIn("algorithms/dan-calc/crates/leoblack-patterns/src/find.rs",files)
        self.assertIn("algorithms/dan-calc/LICENSE-LEOBLACK",files)
        self.assertEqual(len(REV),40)

    def test_restore_original_numeric_key_hash(self):
        original={"patterns":{"patterns":{"single_jack":{"bins":{80:2,100:4,200:3}}}}}
        loaded=json.loads(canonical(original))
        self.assertNotEqual(digest(canonical(loaded)),digest(canonical(original)))
        self.assertEqual(digest(canonical(restore_r25(loaded))),digest(canonical(original)))
        self.assertEqual(list(loaded["patterns"]["patterns"]["single_jack"]["bins"]),["80","100","200"])

class PatternTests(unittest.TestCase):
    def test_interval_union_and_overlapping_labels(self):
        found=[{"name":"Rolls","start_ms":0.,"end_ms":200.,"ms_per_beat":300.,"mixed":False},
               {"name":"Rolls","start_ms":100.,"end_ms":300.,"ms_per_beat":300.,"mixed":False},
               {"name":"Trills","start_ms":100.,"end_ms":300.,"ms_per_beat":300.,"mixed":False}]
        groups=interval_groups(found,400.)
        self.assertEqual(groups[("Rolls",200,False)],[(0.,300.)])
        v=vector({"duration_ms":400.},groups)
        self.assertEqual(len(v),3*len(NAMES))
        self.assertEqual(v[3*NAMES.index("Rolls")],.75)
        heads={(0,0):(0,0,0,1),(1,1):(1,0,1,5),(2,2):(2,0,2,1),(3,3):(3,0,3,1)}
        anchors={(i,i):i/10 for i in range(4)}
        bins=replay_bins(heads,anchors,groups,0.,1.)
        roll=next(x for x in bins if x["pattern"]=="Rolls")
        self.assertEqual((roll["heads"],roll["misses"]),(3,1))
        self.assertEqual(len(curves([{"chart_key":"A","bins":bins}])),2)

class SelectionTests(unittest.TestCase):
    def test_equal_chart_weight_and_fixed_ties(self):
        models={a:{"point":.95} for a in CHOICES}
        models["msd_leo"]={"point":.9}
        rows=[{"chart_key":"a","actual":.95,"models":models}]*10+[{"chart_key":"b","actual":.9,"models":models}]
        # Equal chart weighting makes a tie regardless of retry count.
        self.assertEqual(choose(rows),"msd")
