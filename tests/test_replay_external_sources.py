import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tracker.replay_external_sources import add_external_osu_candidates


class ExternalSourcesTests(unittest.TestCase):
    def test_missing_only_and_complete_group(self):
        key = "X"+"a"*40
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"source.osu"
            raw = b"[Metadata]\nTitle:Test\nArtist:Test\n"
            path.write_bytes(raw)
            sha = hashlib.sha256(raw).hexdigest()
            manifest = Path(tmp)/"manifest.json"
            source = {"chart_key":key,"path":str(path),"sha256":sha}
            def write(sources):
                manifest.write_text(json.dumps({"schema":"external-osu-sources-v1","sources":sources}))
            def report(status="missing_chart"):
                return {"scores":[{"chart_key":key,"chart_status":status,"pack":"p"}],
                        "charts":{},"replay_candidates":{}}
            write([source,source])
            with patch("tracker.replay_external_sources.osu_key_candidates",return_value={key:[False]}), \
                 patch("tracker.replay_external_sources.normalize",
                       return_value={"file_sha256":sha,"chart_index":None,"path":str(path)}) as normalizer:
                r = report()
                a = add_external_osu_candidates(r,manifest)
                self.assertEqual(len(r["replay_candidates"][key]),1)
                self.assertEqual(r["scores"][0]["chart_status"],"external_key_candidate")
                self.assertTrue(r["replay_candidates"][key][0]["key_independently_verified"])
                self.assertEqual(len(a["accepted"][key]),1)
                r = report("unresolved")
                a = add_external_osu_candidates(r,manifest)
                self.assertIn(key,a["skipped"])
                self.assertFalse(r["replay_candidates"])
                r = report()
                r["replay_candidates"][key]=["existing"]
                a = add_external_osu_candidates(r,manifest)
                self.assertEqual(r["replay_candidates"][key],["existing"])
                write([source,dict(source,sha256="b"*64)])
                r = report()
                a = add_external_osu_candidates(r,manifest)
                self.assertIn(key,a["errors"])
                self.assertFalse(r["replay_candidates"])
                self.assertEqual(r["scores"][0]["chart_status"],"missing_chart")
            write([source])
            with patch("tracker.replay_external_sources.osu_key_candidates",return_value={}):
                r=report()
                self.assertIn(key,add_external_osu_candidates(r,manifest)["errors"])
                self.assertFalse(r["replay_candidates"])
            self.assertEqual(path.read_bytes(),raw)
