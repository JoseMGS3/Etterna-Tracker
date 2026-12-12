import json
from pathlib import Path
import tempfile
import unittest
from scripts.native_mina_export import (serialize_native, f32, parse_export, lua_string,
    digest, install, restore, overlay_path)

class NativeMinaExportTests(unittest.TestCase):
    def test_origin_non_note_and_float32(self):
        raw=[(0,0,-.125),(48,3,.333333333),(49,4,.333333333),(96,8,.666666666)]
        rows=serialize_native(raw)
        self.assertEqual(rows,[[3,f32(f32(.333333333)-f32(-.125))],
                               [4,f32(f32(.333333333)-f32(-.125))],
                               [8,f32(f32(.666666666)-f32(-.125))]])
        self.assertNotEqual(rows[0][1],round(rows[0][1]*1000)/1000)
    def test_bad_rows(self):
        for raw in ([],[(0,0,1.)],[(1,1,0.),(1,2,0.)],[(1,1,2.),(2,2,1.)],[(0,16,0.)]):
            with self.assertRaises(ValueError):serialize_native(raw)
    def test_export_complete(self):
        text="MINA527\tt\nC\tS1\tX1\t"+b"Songs/A.sm".hex()+"\nR\t0\t0\t-0.1\nR\t48\t3\t0.2\nS\t1\t2\t3\t4\t5\t6\t7\t8\nE\tS2\t"+b"missing".hex()+"\nEND\t2\n"
        r=parse_export(text,"t")
        self.assertEqual(r["S1"]["filename"],"Songs/A.sm")
        self.assertEqual(r["S1"]["live_ssr"]["Technical"],8.)
        self.assertEqual(r["S2"]["error"],"missing")
        for bad in ("",text.replace("END\t2","END\t1"),text.replace("MINA527\tt","MINA527\twrong"),text.replace("R\t48\t3\t0.2","bad")):
            with self.assertRaises(ValueError):parse_export(bad,"t")
    def test_lua_string(self):
        self.assertEqual(lua_string('a"\\é'),r'"\097\034\092\195\169"')
    def test_install_restore_and_external_edit(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp).resolve();folder=root/"report";folder.mkdir()
            path=root/"Themes"/"Rebirth"/"BGAnimations"/"ScreenTitleMenu overlay"/"default.lua"
            path.parent.mkdir(parents=True)
            original=b"return Def.ActorFrame {}\r\n";path.write_bytes(original)
            (folder/"manifest.json").write_text(json.dumps({"root":str(root),"destination":"Save/test.tsv"}))
            (folder/"actor.lua").write_text("return Def.ActorFrame {}")
            self.assertEqual(overlay_path(root,"Rebirth"),path)
            install(folder,"Rebirth")
            modified=path.read_bytes()
            self.assertNotEqual(modified,original)
            path.write_bytes(modified+b"-- external edit")
            with self.assertRaises(ValueError):restore(folder)
            path.write_bytes(modified)
            restore(folder)
            self.assertEqual(path.read_bytes(),original)
            restore(folder)
