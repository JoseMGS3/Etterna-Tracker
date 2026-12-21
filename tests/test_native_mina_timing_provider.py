import unittest
from pathlib import Path
from unittest.mock import patch
from scripts import native_mina_timing_provider as p

class TimingProviderTests(unittest.TestCase):
    def test_geometry_and_dependencies(self):
        root=Path(".").resolve();source=root/"a.osu";sha="a"*64
        raw=[[0,1,0.],[48,2,1.]]
        n={"rows":[[1,0.],[2,1.]],"raw_rows":raw}
        with patch.object(p,"local_simfile",return_value=source),patch.object(p,"LibraryResolver"),patch.object(p,"cache_timing",return_value=object()),patch.object(p.lib,"source_snapshot",return_value=("token","proof",{str(source):sha})),patch.object(p.lib,"normalize",return_value=n),patch.object(p,"cache_token",return_value=(1,)) as token:
            _,e,verify=p.prepare(root,source,"X1","V1:"+sha+":single",native_raw=raw)
            self.assertTrue(e["reference_geometry_exact"])
            self.assertFalse(e["cache_origin_proven"])
            verify()
            with self.assertRaisesRegex(ValueError,"geometry differs"):
                p.prepare(root,source,"X1","V1:"+sha+":single",native_raw=[[0,1,0.],[48,2,2.]])
            token.return_value=(2,)
            with self.assertRaisesRegex(ValueError,"dependencies changed"):verify()
