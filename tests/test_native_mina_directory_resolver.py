import os
import tempfile
import unittest
from pathlib import Path
from scripts.native_mina_directory_resolver import DirectoryResolver
from tracker.desktop_charts import LibraryResolver
from scripts.native_mina_gain_batch import chunks
from scripts.native_mina_perf import encode

class DirectoryResolverTests(unittest.TestCase):
    def test_directory_identity_and_invalidation(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve()
            parent=root/"Songs"/"pack"/"song"
            parent.mkdir(parents=True)
            (parent/"a.sm").write_text("a")
            (parent/"b.sm").write_text("b")
            fast=DirectoryResolver(root);legacy=LibraryResolver(root)
            for name in ("a.sm","b.sm","missing.sm"):
                row={"path":str(parent/name),"key":"X","name":name}
                self.assertEqual(fast.identity(row),legacy.identity(row))
            self.assertEqual(fast.fast_paths,2)
            fast.finish()
            before=parent.stat().st_mtime_ns
            (parent/"new.sm").write_text("new")
            os.utime(parent,ns=(before,before+2_000_000_000))
            with self.assertRaises(ValueError):fast.finish()
    def test_chunk_length_equivalence(self):
        rows=[[1,0.],[2,1.]]
        commands=[{"command":"ssr","rate":1.,"goals":[.93],"rows":rows} for _ in range(3)]
        for c in commands:
            self.assertEqual(len(encode(c)),len(encode(rows))+len(encode({k:v for k,v in c.items() if k!="rows"}))+8)
        self.assertEqual(list(chunks(commands)),[commands])
