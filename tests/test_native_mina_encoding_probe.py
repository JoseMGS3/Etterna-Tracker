import unittest
from scripts.native_mina_encoding_probe import inspect_bytes


class NativeEncodingProbeTests(unittest.TestCase):
    def test_utf8_and_legacy_are_distinct(self):
        self.assertEqual(inspect_bytes("Café".encode("utf-8"))["status"],"utf8")
        result=inspect_bytes(b"#TITLE:Caf\xe9;")
        self.assertEqual(result["status"],"invalid_utf8")
        self.assertIn("cp1252",result["roundtrip_candidates"])
        self.assertIn("latin-1",result["roundtrip_candidates"])
        self.assertFalse(result["encoding_proven"])
        self.assertEqual(result["invalid_bytes"],1)

    def test_bom_and_invalid_byte(self):
        result=inspect_bytes("test".encode("utf-16"))
        self.assertTrue(result["bom"].startswith("utf-16"))
        self.assertEqual(result["status"],"invalid_utf8")
        self.assertNotIn("cp1252",inspect_bytes(b"\x81")["roundtrip_candidates"])
