import unittest
from pathlib import Path
from unittest.mock import patch
from scripts import native_mina_library_triage as t
from scripts.native_mina_audit import SKILLS

class LibraryTriageTests(unittest.TestCase):
    def test_admission_and_failure_categories(self):
        rows={"a":("a.sm","", "X1","",""),"b":("b.osu","","X2","",""),
              "c":("c.osu","","X2","",""),"d":("d.sm","","X3","",""),
              "e":("e.osu","","X4","",""),"f":("f.sm","","X5","","")}
        exact={"comparison":"exact_cache_match"}
        results={k:exact for k in ("a","b","c","d")}
        issues={"e":(t.lib.identity(rows["e"]),"unsupported","Order-dependent osu timing points")}
        with patch.object(t,"local_simfile",side_effect=lambda root,rel:Path(rel)),patch.object(t.lib,"valid_result",side_effect=lambda root,path,item,v:path.name!="d.sm"):
            r=t.classify(Path("."),rows,results,issues)
        self.assertEqual(r["gain_admission"],{"admitted":1,"duplicate_chart_key":2,"source_or_inventory_stale":1,"recorded_failure":1,"not_analyzed":1})
        self.assertEqual(r["failure_reasons"],{"Order-dependent osu timing points":1})
        self.assertEqual(r["stored_counts"]["stored_exact_cache_match"],4)
    def test_error_components_and_full_precision(self):
        raw=":".join(",".join(["1"]*8) for _ in range(14))
        full=[dict.fromkeys(SKILLS,1.) for _ in range(14)]
        grid=[dict(x) for x in full];grid[0]["Overall"]=1.125
        r=t.compare_grid(("a.sm",raw,"X1","",""),{"grid":grid,"full_grid":full})
        self.assertEqual(r["different_components"],1)
        self.assertEqual(r["max_abs_error"],.125)
        self.assertEqual(t.error_bucket(.125),"up_to_1")
        self.assertTrue(r["full_precision_exact"])
