import unittest
from scripts.native_mina_generalization_r32_model import families,session_context,grouped_rows,signature
from scripts.native_mina_generalization_r32 import attempt_analysis

class GeneralizationTests(unittest.TestCase):
    def test_original_r25_report_binds_its_own_cache(self):
        from scripts.native_mina_generalization_r32 import r25_cache_binding
        report={"kind":"native527_temporal_history_v1","passed":True,"feature_cache_sha256":"a"*64}
        self.assertEqual(r25_cache_binding(report),"a"*64)
        for altered in (dict(report,passed=False),dict(report,kind="native527_leoblack_history_v1"),
                        dict(report,feature_cache_sha256="invalid")):
            with self.assertRaisesRegex(ValueError,"Invalid original R25"):
                r25_cache_binding(altered)

    def test_offset_and_small_timing_drift_same_family(self):
        a=[[1,0.],[2,.1],[4,.2],[8,.3]]
        b=[[1,5.],[2,5.101],[4,5.202],[8,5.3]]
        c=[[1,0.],[2,.1],[4,.2],[8,.4]]
        d=[[2,0.],[1,.1],[4,.2],[8,.3]]
        f,edges=families({"A":a,"B":b,"C":c,"D":d})
        self.assertEqual(f["A"],f["B"])
        self.assertNotEqual(f["A"],f["C"]);self.assertNotEqual(f["A"],f["D"])
        self.assertEqual(len(edges),1)
        self.assertEqual(f,families({"A":signature(a),"B":signature(b),"C":signature(c),"D":signature(d)},presigned=True)[0])

    def test_grouped_rows_preserve_original_score_identity(self):
        p={"chart_key":"B","score_key":"S","rate":1.}
        q=grouped_rows([p],{"B":"A"})[0]
        self.assertEqual(q["chart_key"],"A");self.assertEqual(q["original_chart_key"],"B")
        self.assertEqual(p["chart_key"],"B");self.assertEqual(q["score_key"],"S")

    def test_same_time_and_future_never_enter_context(self):
        def p(key,time,wife,dominant="Stream"):
            return {"score_key":key,"date_time":time,"wife":wife,"dominant":dominant}
        a=p("A","2026-01-01 12:00:00",.8)
        b=p("B","2026-01-01 12:00:00",.9)
        c=p("C","2026-01-01 12:02:00",.97)
        d=p("D","2026-01-01 13:00:00",.99)
        x=session_context([a,b,c,d])
        self.assertEqual(x["A"],x["B"])
        self.assertEqual(x["A"][-1],.95);self.assertAlmostEqual(x["C"][-1],.85)
        self.assertEqual(x["D"][-1],.95)
        c["wife"]=.1
        self.assertEqual(x,session_context([d,c,b,a]))

    def test_completion_excludes_whole_family(self):
        from scripts.native_mina_playability_r31_model import BPM_THRESHOLDS,NAMES
        ex={"duration":20.,"longest_run":10.,"strain_p95":5.,
            "patterns":{n:{str(b):[0.,0.] for b in BPM_THRESHOLDS} for n in NAMES}}
        rs=[{"round":30,"chart_key":"A","outcome":"completed","exposure":ex},
            {"round":31,"chart_key":"B","outcome":"abandoned","exposure":ex},
            {"round":31,"chart_key":"C","outcome":"completed","exposure":ex}]
        result=attempt_analysis(rs,{"A":"A","B":"A","C":"C"})
        self.assertEqual(result["n"],3);self.assertEqual(result["families"],2)
        self.assertEqual(result["rows"][0]["scenario"]["started"],1)
        self.assertAlmostEqual(result["rows"][0]["scenario"]["global_scenario"],2/3)
        self.assertEqual(result["rows"][2]["scenario"]["started"],1)
