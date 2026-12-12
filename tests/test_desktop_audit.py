import unittest
from scripts.desktop_audit import compare

class AuditComparisonTests(unittest.TestCase):
    def test_same_profile_requires_identical_tables_meta_and_validity(self):
        a={"profile_sha256":"x","tables":{"plays":{"sha256":"a"}},"meta":{"profile":"b"},"issues":[]}
        self.assertTrue(compare(a,dict(a,published_at="new"))["identical"])
        self.assertFalse(compare(a,dict(a,profile_sha256="y"))["comparable"])
        self.assertEqual(compare(a,dict(a,meta={"profile":"c"}))["differences"],["meta.profile"])
        self.assertFalse(compare(a,dict(a,issues=["bad"]))["identical"])

    def test_identical_same_publication_is_not_reproduction(self):
        a={"profile_sha256":"x","tables":{},"meta":{},"issues":[],"published_at":"old"}
        self.assertTrue(compare(a,a)["identical"])
        self.assertFalse(compare(a,a)["reproduction_candidate"])
        self.assertTrue(compare(a,dict(a,published_at="new"))["reproduction_candidate"])
        self.assertFalse(compare(a,dict(a,published_at=None))["distinct_publication"])
