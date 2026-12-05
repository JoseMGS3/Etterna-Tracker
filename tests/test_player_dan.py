import copy
import hashlib
import unittest
from tracker.player_dan import (
    REV, aggregate, aggregate_side, credited_dan, label, select_clears,
    score_clears, verdict, window, exact_chart_families, progression, js_sum, jsround,
)


def trial(chart="X1",rate=1.,od=8.5,tile="tech",counts=None,raw=10.):
    counts=counts or [0,100,0,0,0,0,0]
    n=sum(counts)
    a=sum(c*w for c,w in zip(counts,(0,300,300,200,100,50,0)))/(300*n)*100
    v2=sum(c*w for c,w in zip(counts,(0,305,300,200,100,50,0)))/(305*n)*100
    sha=hashlib.sha256(chart.encode()).hexdigest()
    return {"status":"simulated","player_dan_credit":None,"chart_key":chart,
        "file_sha256":sha,"variant_key":f"V1:{sha}:single","rate":rate,"od":od,"od_source":"original_osu",
        "chart_category":"rice","raw_dan":raw,"note_count":n,"source_holds":0,
        "clock":{"anchors":n,"unmatched_press_references":0,"global_corrected_max_abs_ms":0.},
        "simulation":{"status":"simulated","version":"replay-judge-v2","upstream_revision":REV,
            "rate":rate,"od":od,"chart_category":"rice","accuracy_mode":"stable",
            "counts":counts,"total_judgments":n,"accuracy_percent":a,
            "accuracy_v1_percent":a,"accuracy_v2_percent":v2,"player_dan_credit":None},
        "rice_tile_evidence":{"policy":"upstream_4k_rice_tiles_v1","upstream_revision":REV,
            "rate":rate,"od":od,"primary_tile":tile,"secondary_tiles":[],
            "jack_damping":tile=="jack","values_policy":"etterna_chart_msd_at_exact_rate_v1"}}


def clear(i,raw,tiles=("tech",),side="rc",chart=None,rate=1.):
    return {"score_key":f"S{i}","chart_key":chart or f"X{i}","rate":rate,
            "credited_dan":raw,"side":side,"tiles":list(tiles)}


class PlayerDanTests(unittest.TestCase):
    def test_credit_anchors_and_rounding(self):
        for side,tile,bar,perfect,minimum in (
            ("rc","tech",.96,11.5,8.5),("rc","jack",.96,10.75,8.5),
            ("ln",None,.97,10.7,8.25)):
            self.assertAlmostEqual(credited_dan(10,bar,side,tile),10)
            self.assertAlmostEqual(credited_dan(10,1,side,tile),perfect)
            self.assertAlmostEqual(credited_dan(10,.91,side,tile),minimum)
            self.assertIsNone(credited_dan(10,.90999,side,tile))
        self.assertEqual(credited_dan(17.4,1,"ln"),17.5)
        self.assertEqual(credited_dan(.5,.91,"rc","tech"),.5)
        self.assertEqual(label(10.73,"rc"),"10th +")
        self.assertEqual(label(10.49,"rc"),"10th")
        self.assertEqual(label(5.4,"ln"),"5th")
        for value,name in [(10.,"10th --"),(10.2,"10th -"),(10.4,"10th"),
                           (10.5,"10th"),(10.6,"10th +"),(10.8,"10th ++"),
                           (11.,"Alpha --"),(11.23,"Alpha -")]:
            self.assertEqual(label(value,"rc"),name)
        self.assertEqual(js_sum([1e16,1.,-1e16]),0.)
        self.assertEqual(jsround(0.49999999999999994),0)

    def test_no_diagnostic_or_partial_credit(self):
        for status in ("invalid","failed","pending","diagnostic_simulated","ignored_non_4k","unavailable_chart"):
            t=trial();t["status"]=status
            with self.assertRaises(ValueError): score_clears("S",t)
        for key,value in (("full_attempt",False),("theoretical_rate",True),("partial_note_indices",[0])):
            t=trial();t["simulation"][key]=value
            self.assertFalse(score_clears("S",t)[0])
        t=trial(od=5.49);self.assertEqual(score_clears("S",t)[1]["rc"],"low_od")
        t=trial();t["simulation"]["accuracy_v1_percent"]=99
        self.assertFalse(score_clears("S",t)[0])
        t=trial();del t["rice_tile_evidence"]
        self.assertFalse(score_clears("S",t)[0])

    def test_variant_once_and_maximum_accuracy(self):
        a=trial();a["file_sha256"]="a"*64;a["variant_key"]="V1:"+a["file_sha256"]+":single"
        b=trial(counts=[0,99,0,0,0,0,1]);b["file_sha256"]="b"*64;b["variant_key"]="V1:"+b["file_sha256"]+":single"
        r={"status":"simulated_ambiguous_variant","chart_key":"X1","rate":1.,
           "policy_selected_for_future_credit":True,"credit_eligible":False,
           "variant_evidence":{"source_identity_resolved":False,"variant_simulations":[a,b]},
           "variant_selection":{"source_identity_resolved":False,"policy":"maximum_category_accuracy_v2",
              "metric":"accuracy_v1_percent","variant_key":a["variant_key"],"selected_accuracy_percent":100.}}
        for k in ("simulation","variant_key","raw_dan","chart_category","od","rice_tile_evidence"):
            r["selected_"+k]=a[k]
        c,_=score_clears("S",r)
        self.assertEqual(len(c),1)
        self.assertTrue(c[0]["variant_policy_selected"])
        r["variant_selection"]["variant_key"]=b["variant_key"]
        with self.assertRaises(ValueError):score_clears("S",r)

    def test_repeat_cap_per_side_and_order(self):
        a=[clear(1,10,chart="X"),clear(2,11,chart="X",rate=1.1),
           clear(3,9,chart="X",rate=1.1),clear(4,8,chart="X",side="ln",tiles=())]
        kept,rejected=select_clears(a)
        self.assertEqual([c["score_key"] for c in kept],["S2","S4"])
        self.assertEqual({c["repeat_reason"] for c in rejected},{"rating_slot","chart_family"})
        self.assertEqual(select_clears(a[::-1]),(kept,rejected))

    def test_exact_source_aliases_not_names_or_other_difficulties(self):
        a=[clear(1,10,chart="XA"),clear(2,11,chart="XB"),clear(3,9,chart="XC")]
        for c in a: c["song"]="same name"
        for c in a[:2]: c["variant_key"]="V1:"+"a"*64+":0"
        a[2]["variant_key"]="V1:"+"a"*64+":1"
        families=exact_chart_families(a)
        self.assertEqual(families,{"XA":"XA","XB":"XA","XC":"XC"})
        self.assertEqual(exact_chart_families(a[::-1]),families)
        for c in a: c["family_key"]=families[c["chart_key"]]
        kept,rejected=select_clears(a)
        self.assertEqual([c["score_key"] for c in kept],["S2","S3"])
        self.assertEqual(rejected[0]["repeat_reason"],"chart_family")
        t=trial();t["file_sha256"]="b"*64
        with self.assertRaisesRegex(ValueError,"variant hash"):
            score_clears("S",t)

    def test_hybrid_independent_currencies_and_od_floors(self):
        t=trial(od=6.5,tile="jack")
        rice=t["simulation"]
        ln=dict(rice,chart_category="hybrid",accuracy_mode="stable-scorev2")
        t.update(chart_category="hybrid",simulation=ln,hybrid_side_evidence={
            "policy":"hybrid_4k_side_evidence_v1","upstream_revision":REV,
            "reference_od":6.5,"rate":1.,"primary_side":"ln",
            "sides":{"ln":{"side":"ln","role":"primary","raw_dan":10.,"simulation":ln},
                     "rc":{"side":"rc","role":"secondary","raw_dan":8.,"simulation":rice,
                           "rice_tile_evidence":t["rice_tile_evidence"]}}})
        c,rejected=score_clears("S",t)
        self.assertEqual(rejected,{"ln":"low_od"})
        self.assertEqual(len(c),1)
        self.assertEqual(c[0]["side"],"rc")
        self.assertAlmostEqual(c[0]["credited_dan"],8.75)
        t["hybrid_side_evidence"]["sides"]["rc"]["simulation"]=ln
        self.assertFalse(score_clears("S",t)[0])

    def test_window_quorum_stray_and_skillset_primary(self):
        self.assertIsNone(verdict([clear(i,10) for i in range(3)],"rc"))
        a=[clear(i,10) for i in range(5)]+[clear(6,1)]
        self.assertEqual(window(a)[3],1)
        self.assertEqual(verdict(a,"rc")["raw_dan"],10)
        self.assertEqual(len(window([clear(i,10) for i in range(30)])[1]),20)
        a=[clear(i,10,("tech","speed")) for i in range(4)]
        self.assertIsNone(aggregate_side(a,"rc")["skillsets"]["speed"])
        a += [clear(i,12,("speed",)) for i in range(4,8)]
        v=aggregate_side(a,"rc")
        self.assertEqual(v["skillsets"]["speed"]["raw_dan"],11)
        self.assertEqual(v["raw_dan"],10.5)
        self.assertEqual(v["headline_method"],"skillset_mean")

    def test_history_all_dated_candidates_not_final_winners(self):
        scores={}
        for i in range(4):
            s=trial(chart=f"X{i}",raw=8.)
            s["date_time"]="2025-01-01 10:00:00"
            scores[f"S{i}"]=s
        better=trial(chart="X0",rate=1.1,raw=10.)
        better.update(date_time="2025-02-01 10:00:00",od_source="estimated_at_1x")
        scores["S4"]=better
        report={"schema":"replay-profile-pilot-v12","upstream_revision":REV,"provisional":True,
                "summary":{"considered":len(scores)},"scores":scores}
        result=aggregate(report)
        history=progression(result)
        self.assertEqual(len(history["points"]),2)
        self.assertTrue(history["terminal_matches_current"])
        self.assertEqual(history["points"][0]["ratings"]["rc"]["raw_dan"],9.5)
        self.assertEqual(history["points"][1]["ratings"]["rc"]["raw_dan"],10.)
        self.assertEqual(history["points"][1]["changes"][0]["replaces_score_key"],"S0")
        kept=next(c for c in result["selected_clears"] if c["score_key"]=="S4")
        self.assertEqual((kept["played_rate"],kept["od_reference_rate"],kept["od"]),(1.1,1.,8.5))
        self.assertEqual(kept["od_source"],"estimated_at_1x")
        self.assertNotEqual(history["points"][0]["selection_sha256"],history["points"][1]["selection_sha256"])
        scores["S4"]["date_time"]=None
        history=progression(aggregate(report))
        self.assertFalse(history["terminal_matches_current"])
        self.assertEqual(history["undated_candidate_clears"],[{"score_key":"S4","side":"rc"}])

    def test_aggregate_preserves_source(self):
        report={"schema":"replay-profile-pilot-v12","upstream_revision":REV,"provisional":True,
                "summary":{"considered":5},"scores":{f"S{i}":trial(chart=f"X{i}") for i in range(5)}}
        report["scores"]["S4"]["status"]="invalid"
        before=copy.deepcopy(report)
        result=aggregate(report)
        self.assertEqual(report,before)
        self.assertEqual(result["summary"]["selected_scores"],4)
        self.assertEqual(result["ratings"]["rc"]["raw_dan"],11.5)
        self.assertIsNone(result["ratings"]["ln"])


if __name__=="__main__":
    unittest.main()
