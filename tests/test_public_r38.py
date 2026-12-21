import json
import tempfile
import unittest
from pathlib import Path
from scripts.public_portable import REQUIRED, sha, verify

class PortableTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.output=Path(self.tmp.name)
        self.root=self.output/"runtime"
        self.root.mkdir()
        self.exe=self.output/"Etterna-Tracker.exe"
        self.exe.write_bytes(b"synthetic test exe")
        self.manifest={"schema":1,"desktop_sha256":sha(self.exe),"files":{}}
        for name in REQUIRED:self.put(name)
        self.write()

    def put(self,name):
        p=self.root/name
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(b"synthetic test")
        self.manifest["files"][name]=sha(p)

    def write(self):
        (self.root/"bundle-manifest.json").write_text(json.dumps(self.manifest),encoding="utf-8")

    def test_valid(self):
        self.assertEqual(verify(self.output),self.manifest)
    def test_bad_exe(self):
        self.exe.write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError,"Executable checksum"):verify(self.output)
    def test_extra_file(self):
        (self.root/"unexpected").write_text("extra")
        with self.assertRaisesRegex(ValueError,"file list"):verify(self.output)
    def test_modified_runtime(self):
        (self.root/"python/python.exe").write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError,"Runtime checksum"):verify(self.output)
    def test_experimental_engine(self):
        self.put("engines/etterna-native-engine.exe");self.write()
        with self.assertRaisesRegex(ValueError,"experiment"):verify(self.output)
    def test_private_data(self):
        self.put("app/profile.db");self.write()
        with self.assertRaisesRegex(ValueError,"local data"):verify(self.output)
    def test_missing_dependency(self):
        name="python/python.exe"
        (self.root/name).unlink();del self.manifest["files"][name];self.write()
        with self.assertRaisesRegex(ValueError,"Incomplete"):verify(self.output)
