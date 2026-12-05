import unittest
from tracker.reform_credentials import unify,regression,evidence_digest
from tracker.reform_timing import fixed_rate_proof,two_stage_diagnostic
from tracker.reform_archive import read_catalog
from pathlib import Path
from tempfile import TemporaryDirectory


def row(score,reference,version="V1",level="9",acc=.98,skill="jack"):
    return dict(score_key=score,reference_id=reference,archive_version=version,
        kind="course" if skill is None else "practice",skillset=skill,level=level,
        accuracy=acc,bar=.96,course_raw_dan=int(level) if acc>=.96 else int(level)-.27,
        status="local_archive_clear" if acc>=.96 else "local_archive_near_clear",
        played_rate=1.,required_rate=1.,ordinary_simulation_reproduced=True,
        player_dan_credit=None,registry_membership_inferred=False)


class UnifiedCredentialsTests(unittest.TestCase):
    def test_version_alias_and_distinct_maps(self):
        rows=[row("s1","v1"),row("s1","v2","V2"),row("s2","other","V2",acc=.99)]
        u=unify(rows)
        self.assertEqual(u["evidence_rows"],3)
        self.assertEqual(u["unique_scores"],2)
        self.assertEqual(u["credential_count"],1)
        c=u["credentials"][0]
        self.assertEqual(c["versions"],["V1","V2"])
        self.assertEqual(c["best_attempt"]["score_key"],"s2")
        self.assertEqual(c["evidence_count"],3)
        self.assertEqual(u,unify(list(reversed(rows))))

    def test_clear_precedence_and_higher_near(self):
        rows=[row("a","a",acc=.96),row("b","b","V2",acc=.955),
              row("c","c",level="10",acc=.955),row("d","d",level="8",acc=1),
              row("e","e",skill="speed",level="10"),row("f","f",skill=None,level="6")]
        u=unify(rows)
        self.assertEqual(u["clear_credentials"],4)
        self.assertEqual(u["near_only_credentials"],1)
        self.assertEqual(u["headline"]["jack"]["highest_clear"]["level"],"9")
        self.assertEqual(u["headline"]["jack"]["higher_near_clear"]["level"],"10")
        self.assertEqual(u["headline"]["rice"]["highest_clear"]["level"],"6")
        self.assertIsNone(u["headline"]["tech"]["highest_clear"])

    def test_near_and_same_level_pass_are_not_two_credentials(self):
        u=unify([row("a","a",acc=.955),row("b","b","V2",acc=.96)])
        self.assertEqual(u["clear_credentials"],1)
        self.assertEqual(u["near_only_credentials"],0)
        self.assertEqual(u["credentials"][0]["clear_versions"],["V2"])

    def test_reject_invalid_and_duplicate_evidence(self):
        a=row("a","a")
        for invalid in (dict(a,archive_version="Sample"),dict(a,registry_membership_inferred=True),
                        dict(a,player_dan_credit=1),dict(a,played_rate=.99),dict(a,ordinary_simulation_reproduced=False)):
            with self.assertRaises(ValueError):unify([invalid])
        with self.assertRaises(ValueError):unify([a,a])

    def test_131_evidence_regression_detects_missing_and_changes(self):
        old=[row(str(i),str(i)) for i in range(131)]
        self.assertEqual(regression(old,list(reversed(old)))["preserved"],131)
        self.assertEqual(evidence_digest(old),evidence_digest(list(reversed(old))))
        modified=[dict(old[0],accuracy=.97)]+old[2:]+[row("new","new")]
        check=regression(old,modified)
        self.assertFalse(check["passed"])
        self.assertEqual(check["preserved"],129)
        self.assertEqual(check["missing"],[("1","1")])
        self.assertEqual(check["changed"],[("0","0")])
        self.assertEqual(check["added"],1)


class ConversionTests(unittest.TestCase):
    def test_direct_rounding_not_relaxed(self):
        a=[(0,230,None),(1,575,920),(2,1150,None)]
        b=[(0,300,None),(1,600,900),(2,1100,None)]
        self.assertTrue(fixed_rate_proof(a,b,1.15)["rounding_compatible"])
        self.assertFalse(fixed_rate_proof(a,[(0,300,None),(1,600,902),(2,1100,None)],1.15)["rounding_compatible"])

    def test_two_stage_is_diagnostic_only(self):
        a=[(0,0.49,None),(1,1.51,None),(2,4.49,None)]
        b=[(0,0,None),(1,2,None),(2,3,None)]
        self.assertFalse(fixed_rate_proof(a,b,1.15)["rounding_compatible"])
        models=two_stage_diagnostic(a,b,1.15)
        self.assertTrue(models)
        self.assertTrue(all(not m["credit_eligible"] and not m["historical_converter_corroborated"] for m in models))
        self.assertFalse(two_stage_diagnostic(a,[(0,0,None),(2,2,None),(2,3,None)],1.15))
        self.assertFalse(two_stage_diagnostic(a,[(0,0,None),(1,2,3),(2,3,None)],1.15))

    def test_catalog_hash_must_be_explicit(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"catalog.zip";p.write_bytes(b"not trusted")
            with self.assertRaisesRegex(ValueError,"SHA256"):
                read_catalog(p,"0"*64)


if __name__=="__main__":unittest.main()
