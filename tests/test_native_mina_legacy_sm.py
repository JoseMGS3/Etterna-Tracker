import tempfile
from pathlib import Path
import unittest
from scripts.native_mina_legacy_sm import safe_sm_text,recover_sm
from scripts.native_mina_normalizer import normalize

class LegacySMTests(unittest.TestCase):
    def test_display_only_preserves_geometry_and_bytes(self):
        raw=b"#TITLE:Caf\xe9;\n#BPMS:0=120;\n#NOTES:dance-single::Hard:9:0,0,0,0,0:\n1000\n0100\n0010\n0001\n;"
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"legacy.sm";p.write_bytes(raw)
            q=Path(tmp)/"clean.sm";q.write_text(safe_sm_text(raw),encoding="utf-8")
            self.assertEqual(recover_sm(p,0),normalize(q,0,emulate_cache=True)["rows"])
            self.assertEqual(p.read_bytes(),raw)
    def test_reject_structural_bytes(self):
        for raw in (b"#BPMS:0=12\xff;",b"#NOTES:dance-single:Caf\xe9:Hard:9:0:1000;",
                    b"#UNKNOWN:\xff;",b"#TITLE:a\\\xff;",b"\xff#TITLE:ok;",b"#TITLE:a\x00;"):
            with self.subTest(raw=raw),self.assertRaises(ValueError):safe_sm_text(raw)

    def test_media_metadata_only(self):
        raw=b"#MUSIC:caf\xe9.ogg;#BANNER:ni\xf1o.png;#BPMS:0=120;"
        self.assertEqual(safe_sm_text(raw),"#MUSIC:caf\ufffd.ogg;#BANNER:ni\ufffdo.png;#BPMS:0=120;")
        for bad in (b"#MUSIC:foo\\\xff.ogg;",b"#BANNER:foo#\xff.png;",b"#MUSIC:foo//\xff;"):
            with self.subTest(bad=bad),self.assertRaises(ValueError):safe_sm_text(bad)

    def test_background_path_only(self):
        self.assertEqual(safe_sm_text(b"#BACKGROUND:ni\xf1o.png;#BPMS:0=120;"),
                         "#BACKGROUND:ni\ufffdo.png;#BPMS:0=120;")
        with self.assertRaises(ValueError):safe_sm_text(b"#BACKGROUND:foo#\xff.png;")

    def test_lyrics_and_bgchanges_filename_only(self):
        self.assertEqual(safe_sm_text(b"#LYRICSPATH:caf\xe9.lrc;"),"#LYRICSPATH:caf\ufffd.lrc;")
        self.assertEqual(safe_sm_text(b"#BGCHANGES:0=caf\xe9.png=1=0=0=0,4=foo.png=1;"),
                         "#BGCHANGES:0=caf\ufffd.png=1=0=0=0,4=foo.png=1;")
        for raw in (b"#BGCHANGES:\xff=foo.png=1;",b"#BGCHANGES:0=foo.png=\xff;",
                    b"#BGCHANGES:0=foo#\xff.png=1;",b"#BGCHANGES:0=foo.png=1=0=0=0=\xff;"):
            with self.subTest(raw=raw),self.assertRaises(ValueError):safe_sm_text(raw)
