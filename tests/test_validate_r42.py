import copy
import unittest
from scripts.validate_r42 import compare_publications,PROFILE_FIELDS,TABLES,META


class RegressionTests(unittest.TestCase):
    def fixture(self):
        summary={k:0 for k in PROFILE_FIELDS}
        summary.update(profile_sha256="abc",published_at="old")
        metadata={"meta":{k:"same" for k in META},"tables":{k:{"rows":1,"sha256":"same"} for k in TABLES},"issues":[]}
        plays={"one":{"status":"simulated","rc":4.1,"dan":4.1,"dan_sides":["rc"],
                      "display_simulations":{"rc":{"scope":"verified","counts":[0,1,0,0,0,0,0]}}},
               "two":{"status":"pending"}}
        original=(summary,plays)
        candidate=copy.deepcopy(original)
        candidate[0]["published_at"]="new"
        return metadata,copy.deepcopy(metadata),original,candidate

    def test_diagnostic_changes_allowed(self):
        before,after,original,candidate=self.fixture()
        candidate[1]["two"].update(status="diagnostic_simulated",
             display_simulations={"rc":{"scope":"diagnostic","counts":[0,1,0,0,0,0,0]}})
        result=compare_publications(before,after,original,candidate)
        self.assertTrue(result["passed"])
        self.assertEqual(result["status_transitions"],{"pending -> diagnostic_simulated":1})

    def test_fixed_tap_estimate_is_not_credit(self):
        args=self.fixture()
        args[3][1]["two"]["simulation_reasons"]=["Fixed recorded tap estimate: 99%."]
        self.assertTrue(compare_publications(*args)["passed"])
        args[3][1]["two"]["rc"]=4.5
        self.assertFalse(compare_publications(*args)["passed"])

    def test_equal_total_rating_does_not_hide_loss_or_new_credit(self):
        args=self.fixture()
        args[3][1]["one"]["rc"]=None
        args[3][1]["two"].update(rc=4.1,status="simulated")
        result=compare_publications(*args)
        self.assertFalse(result["passed"])
        self.assertEqual(result["regression_fields"]["rc"],2)

    def test_verified_judgments_are_immutable(self):
        args=self.fixture()
        args[3][1]["one"]["display_simulations"]["rc"]["counts"]=[0,0,1,0,0,0,0]
        self.assertFalse(compare_publications(*args)["passed"])

    def test_history_and_profile_must_match(self):
        args=self.fixture()
        args[1]["meta"]["progression"]="changed"
        self.assertFalse(compare_publications(*args)["passed"])
        args[3][0]["profile_sha256"]="different"
        self.assertFalse(compare_publications(*args)["comparable"])

    def test_same_publication_fails(self):
        args=self.fixture()
        args[3][0]["published_at"]="old"
        self.assertFalse(compare_publications(*args)["passed"])

    def test_verified_geometry_cannot_change(self):
        args=self.fixture()
        args[3][1]["one"]["variant_key"]="other-chart-source"
        self.assertFalse(compare_publications(*args)["passed"])
