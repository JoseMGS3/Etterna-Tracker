import hashlib
import unittest

from tracker.chart_variant import variant_key


class ChartVariantTests(unittest.TestCase):
    def test_identity_independent_of_path_and_score(self):
        sha = hashlib.sha256(b"same source bytes").hexdigest()
        a = variant_key(sha, 0)
        self.assertEqual(a, variant_key(sha.upper(), 0))
        self.assertEqual(a, f"V1:{sha}:0")
        self.assertNotEqual(a, variant_key(sha, 1))
        self.assertNotEqual(a, variant_key(sha, None))
        self.assertNotEqual(a, variant_key(hashlib.sha256(b"other source").hexdigest(), 0))

    def test_invalid_identity_rejected(self):
        sha = "a" * 64
        for bad in ("", "g" * 64, "a" * 63, None, 123):
            with self.subTest(sha=bad), self.assertRaises(ValueError):
                variant_key(bad, 0)
        for bad in (-1, True, "0", 0.0):
            with self.subTest(index=bad), self.assertRaises(ValueError):
                variant_key(sha, bad)
