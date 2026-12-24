"""Offline fixtures for the public artwork build gate."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class DanAssetsTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base=Path(temp.name)
        self.front=base/"frontend"
        tools=self.front/"tools"
        tools.mkdir(parents=True)
        self.script=tools/"dan_assets.py"
        shutil.copy2(Path(__file__).resolve().parents[1]/"frontend/tools/dan_assets.py",self.script)
        self.name="ln/1.svg"
        self.data=b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>'
        digest=hashlib.sha1(b"blob "+str(len(self.data)).encode()+b"\0"+self.data).hexdigest()
        (tools/"dan-assets.json").write_text(json.dumps({"revision":"fixture","files":{self.name:{"sha":digest,"size":len(self.data)}}}),encoding="utf-8")
        self.source=base/"reference-mania-hub/public/images/dans"/self.name
        self.source.parent.mkdir(parents=True)
        self.dest=self.front/"public/images/dans"/self.name
        self.dist=self.front/"dist/images/dans"/self.name

    def run_assets(self,*args):
        return subprocess.run([sys.executable,"-B",str(self.script),*args],capture_output=True,text=True,timeout=15)

    def test_strict_missing_and_corrupt_fail(self):
        self.assertNotEqual(self.run_assets("--strict").returncode,0)
        self.source.write_bytes(b"corrupt")
        self.assertNotEqual(self.run_assets("--strict").returncode,0)
        self.assertFalse(self.dest.exists())

    def test_verified_copy_and_release_output(self):
        self.source.write_bytes(self.data)
        result=self.run_assets("--strict")
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual(self.dest.read_bytes(),self.data)
        self.assertNotEqual(self.run_assets("--verify-dist").returncode,0)
        self.dist.parent.mkdir(parents=True)
        shutil.copy2(self.dest,self.dist)
        self.assertEqual(self.run_assets("--verify-dist").returncode,0)
        self.dist.write_bytes(b"corrupt")
        self.assertNotEqual(self.run_assets("--verify-dist").returncode,0)
        self.dist.write_bytes(self.data)
        self.dist.with_name("unexpected.svg").write_bytes(self.data)
        self.assertNotEqual(self.run_assets("--verify-dist").returncode,0)


if __name__=="__main__":unittest.main()
