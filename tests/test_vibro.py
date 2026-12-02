import copy
import unittest

from tracker.vibro import interpret_vibro, annotate_report, UPSTREAM_REV
from tracker.dan import chart_dan_candidates


def fixture(method="sectional", status="clean", vibro=False, ln_vibro=False):
    msd = {"etternaVersion": "0.72.3", "lnSkill": {"keyCount": 4}}
    if method == "sectional":
        msd["vibroAnalysis"] = {"status": status}
    half = {"family": "rice", "label": "8", "raw_dan": 8.0, "boundary": None}
    return {"version": "dan-chart-v1", "upstream_revision": UPSTREAM_REV,
            "supported": True, "category": "rice", "primary": half,
            "structurally_eligible": True, "companella_pending": False,
            "vibro_status": status, "vibro": vibro, "ln_vibro": ln_vibro,
            "warnings": [], "msd": msd}


class VibroDisplayTests(unittest.TestCase):
    def test_sectional_states_and_positive_precedence(self):
        for status, vibro, ln_vibro, expected in (
            ("clean", False, False, "clean"),
            ("adjusted", False, False, "adjusted"),
            ("excluded", True, False, "excluded"),
            ("excluded", False, False, "excluded"),
            ("clean", True, True, "excluded"),
            ("adjusted", True, False, "excluded"),
            ("clean", False, True, "excluded"),
            (None, False, False, "unknown"),
        ):
            with self.subTest(status=status, vibro=vibro, ln_vibro=ln_vibro):
                result = interpret_vibro(fixture("sectional", status, vibro, ln_vibro))
                self.assertEqual(result, {"vibro_detection_method": "sectional",
                                          "vibro_display_status": expected})

    def test_alternative_states(self):
        for status, vibro, ln_vibro, expected in (
            (None, False, False, "clean"),
            (None, True, False, "excluded"),
            (None, True, True, "excluded"),
            ("excluded", False, False, "excluded"),
            ("adjusted", False, False, "unknown"),
        ):
            with self.subTest(status=status, vibro=vibro, ln_vibro=ln_vibro):
                result = interpret_vibro(fixture("alternative", status, vibro, ln_vibro))
                self.assertEqual(result, {"vibro_detection_method": "alternative",
                                          "vibro_display_status": expected})

    def test_alternative_clustering_failure_is_unknown(self):
        v = fixture("alternative", None)
        v["warnings"] = ["Pattern clustering failed: unavailable."]
        self.assertEqual(interpret_vibro(v)["vibro_display_status"], "unknown")
        v["vibro"] = True
        self.assertEqual(interpret_vibro(v)["vibro_display_status"], "excluded")

    def test_incomplete_or_unknown_schema_is_not_clean(self):
        for key in ("vibro", "ln_vibro", "vibro_status", "msd",
                    "warnings", "supported", "version", "upstream_revision"):
            with self.subTest(key=key):
                v = fixture("alternative", None)
                del v[key]
                self.assertEqual(interpret_vibro(v)["vibro_display_status"], "unknown")
        v = fixture("sectional")
        v["msd"]["vibroAnalysis"] = None
        self.assertEqual(interpret_vibro(v)["vibro_display_status"], "unknown")
        v = fixture("alternative", None)
        v["msd"]["lnSkill"]["keyCount"] = 7
        self.assertEqual(interpret_vibro(v)["vibro_display_status"], "unknown")

    def test_report_annotations_preserve_raw_evidence_and_credit(self):
        v = fixture("alternative", None)
        original = copy.deepcopy(v)
        eligibility = chart_dan_candidates(v)
        self.assertEqual(eligibility, ["rice"])
        self.assertEqual(interpret_vibro(v)["vibro_display_status"], "clean")
        self.assertEqual(v, original)
        charts = {"a": {"status": "calculated", "bootstrap_at_od9": v,
                        "rate_verdicts": {"1": v, "1.2": fixture()}},
                  "b": {"status": "unresolved", "error": "ambiguous"}}
        counts = annotate_report(charts)
        self.assertEqual(counts, {"alternative:clean": 1, "sectional:clean": 1})
        self.assertEqual(chart_dan_candidates(v), eligibility)
        self.assertEqual({k: v[k] for k in original}, original)
        self.assertIsNone(v["vibro_status"])
        self.assertEqual(annotate_report(charts), counts)
        self.assertEqual(charts["b"], {"status": "unresolved", "error": "ambiguous"})


if __name__ == "__main__":
    unittest.main()
