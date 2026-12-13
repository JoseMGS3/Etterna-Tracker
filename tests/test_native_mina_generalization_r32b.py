import unittest
from types import SimpleNamespace
from scripts import native_mina_generalization_r32b as b
from scripts import native_mina_session_r32 as session

class SearchTests(unittest.TestCase):
    def test_exclude_entire_played_and_attempted_families(self):
        f={"A":"A","B":"A","C":"C","D":"C","E":"E","F":"F"}
        self.assertEqual(b.excluded_families(f,["B"],[{"chart_key":"D"}],[{"chart_key":"E"}]),{"A","C","E"})

    def test_earliest_attempt_per_family_no_comfort(self):
        f={"A":"A","B":"A","C":"C"}
        rs=[{"chart_key":"A","outcome":"completed","difficulty":"easy"},
            {"chart_key":"B","outcome":"abandoned"},{"chart_key":"C","outcome":"failed"}]
        self.assertEqual([r["outcome"] for r in b.attempt_evidence(rs,f)],["completed","failed"])

    def test_paired_queue_unique_family_and_rank(self):
        def row(i,family):
            return {"chart_id":str(i),"chart_key":str(i),"family":family,"title":str(i),"rate":1.,
                "msds":{"Overall":25.},"dominant":"Stream","admitted":True,
                "models":{a:{"point":.95,"robust_p90":.9,"robust_p93":.8} for a in set(b.ARMS.values())},
                "strategy_gain":{a:float(i) for a in b.ARMS},"global_gain":{a:float(i) for a in b.ARMS},
                "completion":{},"gains":{a:{"expected_gain":float(i)} for a in set(b.ARMS.values())}}
        rs=[row(i,str(i)) for i in range(1,14)]+[row(14,"13")]
        q=b.queue(rs)
        self.assertEqual(len(q),12)
        self.assertEqual(len({r["family"] for r in q}),12)
        self.assertEqual({a:sum(r["strategy"]==a for r in q) for a in b.ARMS},{a:3 for a in b.ARMS})
        self.assertEqual(q[0]["chart_key"],"14")
        self.assertEqual(len(b.comparisons(rs)["384"]["strategies"]["A"]["top"]),12)

class SessionTests(unittest.TestCase):
    def test_session_matching_no_per_map_confirmation(self):
        m={"entries":[{"index":i,"queue":{"chart_key":str(i),"rate":1.}} for i in range(1,8)]}
        def s(key,chart,t="2026-12-12 18:05:00",grade="Tier03",rate=1.):
            return SimpleNamespace(score_key=key,chart_key=chart,rate=rate,date_time=t,grade=grade)
        new=[s("A","1"),s("B","2"),s("C","2"),s("D","3","2026-12-12 17:59:00"),s("E","4"),
             s("F","5",rate=.95),s("G","7",grade="Failed")]
        notes={4:{"status":"abandoned","note":"conflict"},5:{"status":"abandoned","note":"unsaved"}}
        events,meta=session.resolve_entries(m,new,"2026-12-12T18:00:00","2026-12-12T18:10:00",notes)
        end={e["index"]:e["status"] for e in events if e["action"]!="start"}
        self.assertEqual(end,{1:"completed",2:"unknown",3:"unknown",4:"unknown",5:"abandoned",6:"unknown",7:"failed"})
        self.assertEqual(meta[2]["source"],"multiple_saved_scores")
        self.assertEqual(meta[3]["source"],"outside_session_window")
        self.assertEqual(meta[4]["source"],"annotation_saved_score_conflict")
        self.assertEqual(meta[5]["source"],"manual_unsaved_annotation")
        self.assertEqual(meta[6]["source"],"unknown")
        self.assertEqual({e["index"] for e in events if e["action"]=="start"},{1,5,7})
