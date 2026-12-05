import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tracker.dan import (RICE_LABELS, LN_LABELS, od_for_half, choose_reference_od,
                         supported_half, chart_dan_candidates, classify_one, chart_source,
                         timing_points, synthetic_osu, sample_keys)


def half(family, label, raw=None, boundary=None):
    labels = RICE_LABELS if family == "rice" else LN_LABELS
    return {"family": family, "label": label,
            "raw_dan": labels.index(label) + 1 if raw is None and label in labels else raw,
            "boundary": boundary}


def verdict(primary, other=None, hybrid=False, **extra):
    halves = [h for h in (primary, other) if h]
    return {"supported": True, "companella_pending": False,
            "structurally_eligible": True, "vibro": False,
            "category": "hybrid" if hybrid else primary["family"],
            "primary": primary,
            **{h["family"]: h for h in halves}, **extra}


class OdTests(unittest.TestCase):
    def test_all_rice_and_ln_tiers(self):
        self.assertEqual([od_for_half(half("rice", l)) for l in RICE_LABELS],
            [7.5]*3 + [8.0]*3 + [8.5]*4 + [9.0]*6 + [9.2]*3 + [9.4])
        self.assertEqual([od_for_half(half("ln", l)) for l in LN_LABELS], [8.0]*13 + [8.5]*4)

    def test_outside_ladder_and_boundary(self):
        for h in [half("rice", "1", .49), half("rice", "1", 0.0, "below"),
                  half("rice", "kappa", 20.5),
                  half("ln", "17", 17.5), half("rice", "1", .5, "below"),
                  half("ln", "18", 18)]:
            self.assertIsNone(od_for_half(h))
            self.assertEqual(choose_reference_od(verdict(h))[0], 9)
            self.assertEqual(chart_dan_candidates(verdict(h)), [])

    def test_negative_raw_dan_is_floored_to_dan1(self):
        for family, expected_od in (("rice", 7.5), ("ln", 8.0)):
            h = half(family, "1", -2.5, "below")
            self.assertTrue(supported_half(h))
            self.assertEqual(od_for_half(h), expected_od)
            self.assertEqual(choose_reference_od(verdict(h)),
                             (expected_od, "floored_to_dan1_at_1x"))
            self.assertEqual(chart_dan_candidates(verdict(h)), [family])

        # The negative raw value determines the floor even if the upstream
        # display label is inconsistent; the original evidence is not mutated.
        h = half("rice", "2", -0.01, "below")
        self.assertEqual(od_for_half(h), 7.5)
        self.assertEqual(h["raw_dan"], -0.01)
        self.assertEqual(h["label"], "2")

    def test_classify_one_recalculates_at_dan1_reference_od(self):
        class Fake:
            def __init__(self):
                self.calls = []
            def estimate(self, source, od, rate):
                self.calls.append((od, rate))
                return verdict(half("rice", "1", -2.5, "below"))
        engine = Fake()
        with patch("tracker.dan.chart_source",
                   return_value=("normalized_simfile", None, [], [])):
            result = classify_one({"original_od": None}, [1.5], engine)
        self.assertEqual(engine.calls, [(9.0, 1.0), (7.5, 1.0), (7.5, 1.5)])
        self.assertEqual(result["reference_od"], 7.5)
        self.assertEqual(result["od_source"], "floored_to_dan1_at_1x")
        self.assertEqual(result["reference_dan_assignment"], {
            "policy": "negative_raw_dan_floor_v1",
            "family": "rice", "raw_dan_original": -2.5,
            "assigned_label": "1"})
        self.assertIsNone(result["player_dan_credit"])

    def test_hybrid_selects_highest_dan_not_highest_od(self):
        rice = half("rice", "alpha")
        ln = half("ln", "15")
        v = verdict(rice, ln, True)
        self.assertEqual(choose_reference_od(v), (8.5, "estimated_at_1x"))
        self.assertCountEqual(chart_dan_candidates(v), ["rice", "ln"])
        self.assertEqual(choose_reference_od(verdict(rice, half("ln", "11"), True))[0], 9)
        self.assertEqual(chart_dan_candidates(verdict(rice, ln, True, ln_vibro=True)), [])

    def test_nonhybrid_ignores_secondary_half(self):
        rice = half("rice", "3")
        v = verdict(rice, half("ln", "15"))
        self.assertEqual(choose_reference_od(v)[0], 7.5)
        self.assertEqual(chart_dan_candidates(v), ["rice"])

    def test_pending_and_vibro_never_credit(self):
        v = verdict(half("rice", "4"))
        self.assertEqual(choose_reference_od(dict(v, companella_pending=True))[0], 9)
        for changes in [{"companella_pending": True}, {"structurally_eligible": False},
                        {"vibro_status": "excluded"}, {"vibro": True}]:
            self.assertEqual(chart_dan_candidates(dict(v, **changes)), [])

    def test_upstream_open_rate_interval(self):
        from tracker.dan import supported_rate
        import math
        for rate in (0.4, math.nextafter(0.4, 0.0), 2.5,
                     math.nextafter(2.5, math.inf), 3.0, 0.0,
                     math.nan, math.inf, -math.inf):
            self.assertFalse(supported_rate(rate))
        for rate in (math.nextafter(0.4, math.inf), 0.41, 0.45, 0.5,
                     1.0, 2.0, 2.2, 2.49, math.nextafter(2.5, 0.0)):
            self.assertTrue(supported_rate(rate))

    def test_expanded_rates_reach_engine_without_changing_od(self):
        class Fake:
            def __init__(self):
                self.calls = []

            def estimate(self, source, od, rate):
                self.calls.append((od, rate))
                return verdict(half("rice", "8"))

        engine = Fake()
        with patch("tracker.dan.chart_source", return_value=("original_osu", "", None, [])):
            r = classify_one({"original_od": 8.3}, [0.4, 0.45, 2.2, 2.49, 2.5, 3.0], engine)
        self.assertEqual(engine.calls, [(8.3, 1.0), (8.3, 0.45), (8.3, 2.2), (8.3, 2.49)])
        self.assertEqual(set(r["rate_errors"]), {"0.4", "2.5", "3"})
        self.assertEqual(set(r["rate_verdicts"]), {"1", "0.45", "2.2", "2.49"})

    def test_theoretical_rate_uses_separate_engine_only(self):
        class Fake:
            def __init__(self):
                self.ordinary=[]
                self.theory=[]
            def estimate(self,source,od,rate):
                self.ordinary.append((od,rate))
                return verdict(half("rice","3"))
            def estimate_theoretical(self,source,od,rate):
                self.theory.append((od,rate))
                return dict(verdict(half("rice","6")),theoretical_rate=True,classifier_rate=rate)
        worker=Fake()
        with patch("tracker.dan.chart_source",return_value=("normalized_simfile",None,[],[])):
            result=classify_one({"original_od":None},[0.4,1.5,3.0],worker,theoretical_rates=True)
        self.assertEqual(worker.ordinary,[(9.,1.),(7.5,1.),(7.5,1.5)])
        self.assertEqual(worker.theory,[(7.5,.4),(7.5,3.)])
        self.assertEqual(result["rate_verdicts"]["3"]["classifier_rate"],3.)
        self.assertIsNone(result["player_dan_credit"])

    def test_od_freezes_after_one_recalculation(self):
        class Fake:
            calls = []
            def estimate(self, source, od, rate):
                self.calls.append((od, rate))
                return verdict(half("rice", "3" if od == 9 else "4"))
        engine = Fake()
        with patch("tracker.dan.chart_source", return_value=("normalized_simfile", None, [], [])):
            r = classify_one({"original_od": None}, [1.2, .75, 3.0], engine)
        self.assertEqual(engine.calls, [(9, 1), (7.5, 1), (7.5, .75), (7.5, 1.2)])
        self.assertEqual(r["reference_od"], 7.5)
        self.assertIn("3", r["rate_errors"])
        self.assertIsNone(r["player_dan_credit"])

    def test_osu_original_od_is_not_reassigned(self):
        class Fake:
            def estimate(self, source, od, rate):
                self.asserted = od
                return verdict(half("rice", "kappa"))
        engine = Fake()
        with patch("tracker.dan.chart_source", return_value=("original_osu", "", None, [])):
            r = classify_one({"original_od": 6.8}, [1.5], engine)
        self.assertEqual(engine.asserted, 6.8)
        self.assertEqual(r["reference_od"], 6.8)
        self.assertIsNone(r["bootstrap_at_od9"])


class TransportTests(unittest.TestCase):
    def test_actual_bpms_and_shift(self):
        sm = "#TITLE:Example;\n#OFFSET:0.1;\n#BPMS:0=150,4=200;\n#NOTES:dance-single::Hard:5:0,0,0,0,0:\n1000\n0200\n0300\n0001\n,\n1000\n0100\n0010\n0001\n;\n"
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "chart.sm"
            path.write_text(sm)
            from tracker.vendor import chart_loader
            data = chart_loader.load_chart_file(path)
            notes = chart_loader.normalize_chart_notes(data, data["charts"][0], tap_marker=None)
            chart = {"format": "sm", "path": str(path), "chart_index": 0, "notes": notes,
                     "original_od": None, "file_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            kind, _, points, shifted = chart_source(chart)
            self.assertEqual(kind, "normalized_simfile")
            self.assertEqual(points, [(0, 150), (1600, 200)])
            self.assertEqual(shifted[0][1], 0)
            self.assertIn("0,400,4,2", synthetic_osu(shifted, points, 8.5))
            self.assertIn("1600,300,4,2", synthetic_osu(shifted, points, 8.5))
            path.write_text(sm + "// changed")
            with self.assertRaisesRegex(ValueError, "changed since import"):
                chart_source(chart)

    def test_ambiguous_source_rejected_before_file_read(self):
        with self.assertRaisesRegex(ValueError, "OD is ambiguous"):
            chart_source({"od_ambiguous": True})
        with self.assertRaisesRegex(ValueError, "timing metadata is ambiguous"):
            chart_source({"variants": [{"file_sha256": "a"}, {"file_sha256": "b"}]})

    def test_stratified_sample(self):
        charts = {"a": {"format": "sm", "notes": [(0,0,None)]},
                  "b": {"format": "sm", "notes": [(0,0,None)]},
                  "c": {"format": "osu", "notes": [(0,0,400)]}}
        self.assertEqual(sample_keys(charts, 2), ["a", "c"])


class DanCacheTests(unittest.TestCase):
    def test_persistent_verdicts_and_invalidation(self):
        from tracker.dan import CachedDanEngine, DanStateCache, VERSION, UPSTREAM_REV
        from tracker.ssr import SKILLSETS

        class Fake:
            def __init__(self, path):
                self.path = path
                self.calls = 0

            def estimate(self, source, od, rate):
                self.calls += 1
                return dict(verdict(half("rice", "8")), ln=None,
                    version=VERSION, upstream_revision=UPSTREAM_REV,
                    od=od, rate=rate, msd={"etternaVersion": "0.72.3",
                        "values": {key: 12.0 for key in (*SKILLSETS, "LN")}})

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "worker"
            path.write_bytes(b"v1")
            db = Path(tmp) / "state.db"
            source = ("normalized_simfile", None, [(0, 150)], [(0, 0, None)])
            fake = Fake(path)
            with DanStateCache(db) as state:
                worker = CachedDanEngine(fake, state)
                cold = worker.estimate(source, 8.5, 1.0)
                self.assertEqual(worker.engine_runs, 1)
                self.assertEqual(state.misses["dan"], 1)
            with DanStateCache(db) as state:
                worker = CachedDanEngine(fake, state)
                self.assertEqual(worker.estimate(source, 8.5, 1.0), cold)
                self.assertEqual(worker.engine_runs, 0)
                self.assertEqual(state.hits["dan"], 1)
                worker.estimate(source, 8.0, 1.0)
                worker.estimate(source, 8.5, 1.1)
                worker.estimate(("normalized_simfile", None, [(0, 160)], source[3]), 8.5, 1.0)
                worker.estimate(("normalized_simfile", None, source[2], [(1, 0, None)]), 8.5, 1.0)
                self.assertEqual(worker.engine_runs, 4)
            path.write_bytes(b"v2")
            with DanStateCache(db) as state:
                worker = CachedDanEngine(fake, state)
                worker.estimate(source, 8.5, 1.0)
                self.assertEqual(worker.engine_runs, 1)

    def test_unresolved_results_are_not_cached(self):
        from tracker.dan import CachedDanEngine, DanStateCache
        class Fake:
            def __init__(self, path):
                self.path = path
            def estimate(self, source, od, rate):
                return {"companella_pending": True}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "worker"
            path.write_bytes(b"v1")
            with DanStateCache(Path(tmp) / "state.db") as state:
                worker = CachedDanEngine(Fake(path), state)
                for _ in range(2):
                    worker.estimate(("original_osu", "test", None, []), 8, 1)
                self.assertEqual(worker.engine_runs, 2)
                self.assertEqual(state.hits["dan"], 0)


if __name__ == "__main__":
    unittest.main()
