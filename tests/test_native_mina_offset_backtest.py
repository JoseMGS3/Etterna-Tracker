import unittest
from datetime import datetime,timedelta
from scripts.native_mina_offset_backtest import recent_context,compatible,training_contexts

class OffsetBacktestTests(unittest.TestCase):
    def test_context_requires_recent_same_regime(self):
        t=datetime(2026,1,10)
        h=[(t-timedelta(days=i),(0.,2.,10.)) for i in (3,2,1)]
        self.assertEqual(recent_context(h,t),(0.,2.,10.))
        self.assertIsNone(recent_context(h+[(t-timedelta(hours=1),(-.2,2.,10.))],t))
        self.assertIsNone(recent_context(h,t+timedelta(days=20)))
        self.assertFalse(compatible((0.,2.,10.),(0.,8.,10.)))
    def test_same_time_and_cutoff_no_leakage(self):
        t=datetime(2026,1,10)
        rows=[];ev={}
        for i in range(5):
            date=(t+timedelta(days=min(i,3))).isoformat()
            p={"score_key":str(i),"chart_key":"X"+str(i),"rate":1.,"wife":.95,"date_time":date}
            rows.append(p)
            ev[str(i)]={"status":"complete_recorded_totals","judgment_comparison":{"complete":True},
                "chart_key":p["chart_key"],"rate":1.,"accuracy":.95,"date_time":date,
                "input_offsets":{"status":"verified_header","global_offset_unit":"seconds","global_offset_scope":"preference_at_inputdata_write","global_offset_raw":0.},
                "offsets":{"median_ms":2. if i<3 else 30.,"sd_ms":10.,"hits":100}}
        contexts,cutoff=training_contexts(rows,ev,t+timedelta(days=4))
        self.assertIsNone(contexts["2"])
        self.assertEqual(contexts["3"],(0.,2.,10.))
        self.assertEqual(contexts["4"],contexts["3"])
        self.assertEqual(cutoff,(0.,2.,10.))
