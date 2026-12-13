import unittest
from types import SimpleNamespace
from scripts.native_mina_r30_prospective import canonical,digest,parse_ledger,match_attempt,pareto_comparison

SHA="a"*64
F={"frozen_at":"2026-12-11T10:00:00","entries":[{},{}]}
def event(prev,i,kind,t,**kw):
    e=dict(previous=prev,freeze_sha256=SHA,event=kind,id=i,at=t,**kw)
    h=digest(canonical(e))
    return canonical(dict(e,sha256=h))+b"\n",h

class ProspectiveTests(unittest.TestCase):
    def test_first_attempt_and_abort_without_score(self):
        a,h=event(SHA,1,"start","2026-12-11T10:00:01")
        b,h2=event(h,1,"finish","2026-12-11T10:01:00",status="abandoned",difficulty="very_difficult",note="")
        c,h3=event(h2,2,"skip","2026-12-11T10:01:02",note="not attempted")
        rows,active,head=parse_ledger(a+b+c,F,SHA)
        self.assertIsNone(active)
        self.assertEqual(head,h3)
        self.assertEqual(rows[1]["status"],"abandoned")
        self.assertEqual(rows[2]["status"],"skipped")
        retry,_=event(h3,1,"start","2026-12-11T10:01:03")
        with self.assertRaises(ValueError):parse_ledger(a+b+c+retry,F,SHA)
        with self.assertRaises(ValueError):parse_ledger(a+b.replace(b"abandoned",b"completed"),F,SHA)

    def test_match_exact_cell_and_time_without_cherry_picking(self):
        entry={"forecast":{"chart_key":"X","rate":.95}}
        at={"start":"2026-12-11T10:00:01.123456","end":"2026-12-11T10:02:00.123456"}
        def score(k,r,t):return SimpleNamespace(chart_key=k,rate=r,date_time=t)
        first=score("X",.95,"2026-12-11T10:00:01")
        second=score("X",.95,"2026-12-11T10:01:59")
        xs=[first,score("X",1.,"2026-12-11T10:01:00"),score("Y",.95,"2026-12-11T10:01:00"),second,score("X",.95,"2026-12-11T10:02:01")]
        self.assertEqual(match_attempt(at,entry,xs),[first,second])
        self.assertEqual(match_attempt({"status":"skipped"},entry,xs),[])

    def test_pareto_swap_keeps_cohort(self):
        def row(k,add,local):
            return {"chart_key":k,"rate":1.,"title":k,"admitted":True,"gain":{"expected_gain":.01},
                    "models":{"supported":{"robust_p90":.8,"error_radius":.03}},
                    "risk":{"risk":{"local_strain":local},"unsupported_label_share":.01},"additive":{"risk":add}}
        a,b=row("a",.01,.02),row("b",.02,.01)
        report={"search":{"cohorts":{"library":{"rows":[a,b]}},"budgets":{"384":{"front":[a]}},"prospective":{"queue":[a]}}}
        result=pareto_comparison(report)
        self.assertEqual(result["admitted"],2)
        self.assertEqual([r["chart_key"] for r in result["local_strain"]],["b"])
        self.assertEqual(result["common"],0)
        self.assertEqual(result["queue_in_local_strain"],0)
