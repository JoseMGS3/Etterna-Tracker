import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from tracker.bundled_runtime import REV,REFERENCE_FILES,reference_manifest,reference_bytes,reference_tree,fixed_settings,node_binary

class BundledRuntimeTests(unittest.TestCase):
    def test_pinned_source_without_git_and_tamper_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();ref=root/"reference-mania-hub";files={}
            for name in REFERENCE_FILES:
                p=ref/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(name.encode())
                files[name]=hashlib.sha256(name.encode()).hexdigest()
            (ref/"reference-manifest.json").write_text(json.dumps({"revision":REV,"tree":"a"*40,"files":files}))
            (root/"node").mkdir();(root/"node/node.exe").touch()
            with patch.dict(os.environ,{"ETTERNA_TRACKER_BUNDLE":tmp}),patch("tracker.bundled_runtime.subprocess.check_output",side_effect=AssertionError("git called")):
                self.assertEqual(reference_tree(ref),"a"*40)
                self.assertEqual(reference_bytes(ref,REFERENCE_FILES[0]),REFERENCE_FILES[0].encode())
                self.assertEqual(node_binary(),str(root/"node/node.exe"))
                with self.assertRaises(ValueError):reference_manifest(root)
                (ref/REFERENCE_FILES[0]).write_text("changed")
                with self.assertRaises(ValueError):reference_manifest(ref)
    def test_production_paths_are_fixed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();runtime=root/"runtime";runtime.mkdir()
            with patch.dict(os.environ,{"ETTERNA_TRACKER_BUNDLE":str(runtime)}):
                c=fixed_settings({"engine":"external","index":"external","root":"game"},root/"data/desktop.db")
                self.assertEqual(c["index"],str(root/"data/inventory.db"))
                self.assertEqual(c["engine"],str(runtime/"engines/etterna-dan-engine.exe"))
                self.assertEqual(c["root"],"game")
                with self.assertRaises(ValueError):fixed_settings({},runtime/"db")
