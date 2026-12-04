import unittest
from copy import deepcopy
from tracker.chart_variant import variant_key
from tracker.replay_variant_trials import collect_variant_trials, select_best_accuracy


def trial(letter,accuracy):
    c={"file_sha256":letter*64,"chart_index":0}
    r=dict(c,variant_key=variant_key(c["file_sha256"],0),
           status="simulated",player_dan_credit=None,chart_key="X",rate=1.,
           od=8.5,chart_category="rice",note_count=100,source_holds=0,
           source_mines=0,source_rolls=0,raw_dan=8.,
           simulation={"accuracy_mode":"stable","total_judgments":100,
                       "upstream_revision":"rev","windows":{"perfect":16.5},
                       "accuracy_v1_percent":accuracy,
                       "accuracy_v2_percent":accuracy-.2})
    return c,r


class ReplayVariantTrialsTests(unittest.TestCase):
    def test_ranges_without_selecting_a_representative(self):
        a,b=trial("a",97.),trial("b",96.9)
        c={"file_sha256":"c"*64,"chart_index":0}
        excluded=(c,{"status":"pending",
                     "reason":"ambiguous chart source: no candidate passes clock",
                     "source_candidate_diagnostics":[dict(c,clock_passed=False)]})
        out=collect_variant_trials([a,b,excluded])
        self.assertEqual(out["accuracy_v1_percent_range"],{"min":96.9,"max":97.})
        self.assertEqual(out["candidate_count"],3)
        self.assertEqual(len(out["variant_simulations"]),2)
        self.assertEqual(len(out["clock_rejected_variants"]),1)
        self.assertFalse(out["source_identity_resolved"])
        self.assertNotIn("simulation",out)
        self.assertNotIn("variant_key",out)
        self.assertEqual(out,collect_variant_trials([excluded,b,a]))

    def test_reject_incomplete_or_incompatible_sources(self):
        a,b=trial("a",97.),trial("b",96.9)
        with self.assertRaises(ValueError):
            collect_variant_trials([a,a])
        with self.assertRaises(ValueError):
            collect_variant_trials([a])
        for field,value in (("od",9.),("note_count",99),
                            ("player_dan_credit",8.),("status","diagnostic_simulated"),
                            ("variant_key","wrong")):
            bad=deepcopy(b)
            bad[1][field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):
                collect_variant_trials([a,bad])
        c={"file_sha256":"c"*64,"chart_index":0}
        with self.assertRaises(ValueError):
            collect_variant_trials([a,b,(c,{"status":"pending","reason":"parser failed"})])


    def test_select_maximum_accuracy_not_raw_dan_and_stable_ties(self):
        a,b=trial("a",97.),trial("b",96.9)
        b[1]["raw_dan"]=99.
        self.assertEqual(select_best_accuracy(collect_variant_trials([a,b]))["variant_key"],a[1]["variant_key"])
        for c,r in (a,b):
            r["chart_category"]="ln"
            r["simulation"]["accuracy_mode"]="stable-scorev2"
        b[1]["simulation"]["accuracy_v2_percent"]=98.
        evidence=collect_variant_trials([a,b])
        picked=select_best_accuracy(evidence)
        self.assertEqual(picked["variant_key"],b[1]["variant_key"])
        self.assertFalse(picked["source_identity_resolved"])
        a[1]["simulation"]["accuracy_v2_percent"]=98.
        evidence=collect_variant_trials([b,a])
        self.assertEqual(select_best_accuracy(evidence)["variant_key"],
                         min(a[1]["variant_key"],b[1]["variant_key"]))
        self.assertEqual(select_best_accuracy(evidence)["ties"],2)

    def test_tie_prefers_concordance_then_recent_independent_score(self):
        a,b=trial("a",97.),trial("b",97.)
        for t,error in ((a[1],.2),(b[1],.1)):
            t.update(clock={"global_corrected_max_abs_ms":error},
                     geometry_max_delta_ms=.8,geometry_tail_max_delta_ms=.2)
        evidence=collect_variant_trials([a,b])
        recent=dict(a[1],source_resolution="unique_clock_candidate",
                    date_time="2026-11-01 12:00:00")
        picked=select_best_accuracy(evidence,[("recent",recent)])
        self.assertEqual(picked["variant_key"],b[1]["variant_key"])
        self.assertEqual(picked["tie_breaker"],"replay_concordance")
        b[1]["clock"]=a[1]["clock"].copy()
        evidence=collect_variant_trials([a,b])
        recent=dict(b[1],source_resolution="unique_clock_candidate",
                    date_time="2026-11-02 12:00:00")
        for order in ([a,b],[b,a]):
            picked=select_best_accuracy(collect_variant_trials(order),[("recent",recent)])
            self.assertEqual(picked["variant_key"],b[1]["variant_key"])
            self.assertEqual(picked["tie_breaker"],"recent_independent_score")
            self.assertEqual(picked["recent_reference_score_key"],"recent")
        recent["status"]="simulated_ambiguous_variant"
        picked=select_best_accuracy(evidence,[("recent",recent)])
        self.assertEqual(picked["variant_key"],a[1]["variant_key"])
        self.assertEqual(picked["tie_breaker"],"stable_variant_key")
