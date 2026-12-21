import unittest
from datetime import datetime,timedelta
from scripts.native_mina_residual_backtest import fit,correct,context_at

class ResidualBacktestTests(unittest.TestCase):
    def test_ridge_and_cap(self):
        examples=[([1.,0.],10.)]*100
        coef=fit(examples,(0,1))
        self.assertAlmostEqual(coef[0],8.)
        self.assertEqual(coef[1],0.)
        self.assertEqual(correct(.94,[1.,0.],(0,1),coef),.95)
        self.assertEqual(correct(.94,None,(0,1),coef),.94)
    def test_only_strictly_prior_context(self):
        t=datetime(2026,1,10);rows=[];evidence={}
        for i in range(4):
            date=(t+timedelta(days=i-3)).isoformat()
            p={"score_key":str(i),"chart_key":"X"+str(i),"rate":1.,"wife":.95,"date_time":date}
            rows.append(p);evidence[str(i)]={"status":"complete_recorded_totals","judgment_comparison":{"complete":True},
                "chart_key":p["chart_key"],"rate":1.,"accuracy":.95,"date_time":date,
                "input_offsets":{"status":"verified_header","global_offset_unit":"seconds","global_offset_scope":"preference_at_inputdata_write","global_offset_raw":0.},
                "offsets":{"median_ms":2. if i<3 else 99.,"sd_ms":10.,"hits":100,
                    "excluded_recorded_j4_miss_or_sentinel":1,
                    "by_lane":{str(k):{"median_ms":2.,"sd_ms":10.} for k in range(4)}}}
        self.assertEqual(context_at(rows,evidence,t)[0],2.)
        self.assertIsNone(context_at(rows,evidence,t-timedelta(days=1)))
