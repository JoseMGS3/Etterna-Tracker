import unittest
from tracker.verified_clears import (
    Shape,canonical_notes,fingerprint,osu_shape,matches,credit,mods_allowed,
    index_references,CATALOG,public_practice_candidates,
)
from pathlib import Path
from tempfile import TemporaryDirectory
import json


def chart(notes,od=9.,hp=8.5,fmt="osu"):
    return Shape(tuple(notes),od,hp,fmt)


def entry(kind="practice",side="rc",level="alpha"):
    return dict(kind=kind,side=side,level=level)


def osu_fixture(od=9,mode=3,keys=4,objects="64,192,1000,1,0,0:0:0:0:\n192,192,1250,128,0,1500:0:0:0:0:"):
    return f"""osu file format v14
[General]
Mode:{mode}
[Metadata]
BeatmapID:4969879
[Difficulty]
CircleSize:{keys}
OverallDifficulty:{od}
HPDrainRate:8.5
[HitObjects]
{objects}
""".encode()


class VerifiedClearTests(unittest.TestCase):
    def test_credit_courses_and_practice(self):
        self.assertEqual(credit(entry(),.96)["course_raw_dan"],11)
        self.assertEqual(credit(entry(),1)["course_raw_dan"],11)
        self.assertEqual(credit(entry(),.95)["course_raw_dan"],10.71)
        self.assertEqual(credit(entry(),.955)["status"],"near_clear")
        self.assertIsNone(credit(entry(),.9499))
        self.assertEqual(credit(entry("course"),.94)["course_raw_dan"],10.5)
        self.assertEqual(credit(entry("course"),1)["course_raw_dan"],11.45)
        self.assertIsNone(credit(entry("course","ln","12"),.9699))
        self.assertEqual(credit(entry("practice","ln","12"),.97)["course_raw_dan"],12)
        self.assertIsNone(credit(entry("practice","ln","12"),.965))

    def test_geometry_offset_and_metadata_do_not_change_identity(self):
        a=chart([(0,1000,None),(1,1250,1500)])
        b=chart([(1,2250,2500),(0,2000,None)])
        self.assertEqual(fingerprint(a),fingerprint(b))
        self.assertEqual(matches(a,b,entry()),"exact_note_od")
        self.assertNotEqual(fingerprint(a),fingerprint(chart([(0,1000,None),(1,1250,1501)])))
        self.assertIsNone(matches(a,chart([(0,1000,None),(2,1250,1500)]),entry()))
        self.assertIsNone(matches(a,chart([(0,1000,None),(1,1500,2000)]),entry()))

    def test_od_hp_and_simfile_policy(self):
        a=chart([(0,1000,None),(1,1250,1500)])
        b=chart(a.notes,od=8.5)
        self.assertNotEqual(fingerprint(a),fingerprint(b))
        self.assertEqual(fingerprint(a,with_od=False),fingerprint(b,with_od=False))
        self.assertEqual(matches(b,a,entry()),"practice_od_variant")
        self.assertIsNone(matches(b,a,entry("course")))
        self.assertIsNone(matches(chart(a.notes,hp=8),a,entry()))
        self.assertIsNone(matches(chart(a.notes,hp=9),a,entry("course")))
        sm=chart(a.notes,None,None,"sm")
        self.assertEqual(matches(sm,a,entry()),"local_simfile_geometry")

    def test_parser_requires_real_4k_taps_and_holds(self):
        s=osu_shape(osu_fixture())
        self.assertEqual(s.beatmap_id,4969879)
        self.assertEqual(s.notes,((0,1000,None),(1,1250,1500)))
        for data in (osu_fixture(mode=0),osu_fixture(keys=7),osu_fixture(objects="64,192,1000,2,0"),
                     osu_fixture(objects="64,192,1000,128,0,999:0:0:0:0:")):
            with self.assertRaises(ValueError): osu_shape(data)
        with self.assertRaises(ValueError): canonical_notes([(0,0,None),(0,0,None)])

    def test_modifiers_fail_closed(self):
        self.assertTrue(mods_allowed("C900, Hidden, 1.1xMusic","nomods"))
        for mod in ("Left","Right","NoHolds","FailImmediateContinue","FailOff","Shuffle","Mirror","unknown",None):
            self.assertFalse(mods_allowed(mod,"nomods"))

    def test_audited_visual_modifiers_and_installed_skins(self):
        from tracker.verified_clears import installed_audited_noteskins,rejected_modifier_tokens
        profile="C1025, 50% Mini, Hidden, 90% HiddenOffset, Dark, Overhead, Bojosedit, StaticBG"
        header="C1025,50%Mini,Hidden,90%HiddenOffset,Dark,Overhead,Bojosedit,StaticBG"
        self.assertFalse(mods_allowed(profile,header))
        with TemporaryDirectory() as d:
            root=Path(d)
            (root/"NoteSkins/dance/Bojosedit").mkdir(parents=True)
            (root/"NoteSkins/dance/NoHolds").mkdir()
            skins=installed_audited_noteskins(root)
            self.assertEqual(skins,("bojosedit",))
            self.assertTrue(mods_allowed(profile,header,noteskins=skins))
            self.assertFalse(mods_allowed("NoHolds",noteskins=("NoHolds",)))
            self.assertFalse(mods_allowed("Clap",noteskins=skins))
            self.assertEqual(rejected_modifier_tokens(profile,header),["Bojosedit"])
            self.assertFalse(mods_allowed("Skinjosetterna",noteskins=skins))

    def test_documented_rate_compatibility_never_fits_rate(self):
        from tracker.verified_clears import documented_rate_equivalence
        e=dict(beatmap_id=4969889,kind="practice",side="rc",
               skillset="speed",level="8",name="[4K] Trickstarz ~ 8th ~")
        original=chart([(0,230,None),(1,575,920),(2,1150,None)])
        converted=chart([(0,300,None),(1,600,900),(2,1100,None)])
        proof=documented_rate_equivalence(original,converted,e)
        self.assertEqual(proof["required_original_rate"],1.15)
        self.assertFalse(proof["upstream_registry_verified"])
        self.assertEqual(proof["endpoint_count"],4)
        self.assertIsNone(documented_rate_equivalence(
            original,chart([(0,300,None),(1,600,902),(2,1100,None)]),e))
        self.assertIsNone(documented_rate_equivalence(
            original,chart([(0,300,None),(2,600,900),(2,1100,None)]),e))
        self.assertIsNone(documented_rate_equivalence(
            original,chart([(0,300,None),(1,600,None),(2,1100,None)]),e))
        self.assertIsNone(documented_rate_equivalence(
            original,converted,dict(e,level="9")))
        self.assertIsNone(documented_rate_equivalence(
            original,converted,dict(e,beatmap_id=999)))

    def test_public_pack_discovery_is_candidate_only(self):
        payload={"id":2320002,"beatmaps":[
            {"id":1,"beatmapset_id":2320002,"mode":"mania","cs":4,
             "version":"Makiba ~ Alpha ~ (Marathon)"},
            {"id":2,"beatmapset_id":2320002,"mode":"mania","cs":7,"version":"~ Alpha ~"},
            {"id":3,"beatmapset_id":2320002,"mode":"mania","cs":4,"version":"delete it plz"},
            {"id":4,"beatmapset_id":2320002,"mode":"mania","cs":4,"version":"~ 10th ~"},
        ]}
        raw=('<script id="json-beatmapset" type="application/json">'+json.dumps(payload)+'</script>').encode()
        rows=public_practice_candidates(raw,2320002,"speed")
        self.assertEqual([(x["beatmap_id"],x["level"]) for x in rows],[(1,"alpha"),(4,"10")])
        self.assertTrue(all(x["registration"]=="public_pack_candidate" for x in rows))
        with self.assertRaises(ValueError): public_practice_candidates(raw,999,"speed")

    def test_local_public_practice_scope(self):
        from tracker.verified_clears import public_practice_eligible,local_practice_status,LOCAL_RATE_SCOPE
        e={"beatmap_id":4969889,"beatmapset_id":2320002,"pack_metadata_sha256":"a"*64,
           "kind":"practice","side":"rc","skillset":"speed","level":"8","registration":"public_pack_candidate"}
        self.assertTrue(public_practice_eligible(e))
        self.assertFalse(public_practice_eligible(dict(e,beatmapset_id=2316976)))
        self.assertFalse(public_practice_eligible(dict(e,pack_metadata_sha256="")))
        row=dict(credit(e,.97),**e,credential_scope=LOCAL_RATE_SCOPE,
            ordinary_simulation_reproduced=True,verified_registry_credential=False,player_dan_credit=None,
            played_rate=1.15,identity_relation="documented_rate_rounding_compatible",
            rate_equivalence={"required_original_rate":1.15,"rounding_compatible":True,"upstream_registry_verified":False})
        self.assertEqual(local_practice_status(row),"local_practice_clear")
        self.assertIsNone(local_practice_status(dict(row,played_rate=1.14)))
        self.assertIsNone(local_practice_status(dict(row,rate_equivalence={})))

    def test_untracked_local_reference_never_trusted(self):
        with TemporaryDirectory() as d:
            path=Path(d)
            (path/"4969879.osu").write_bytes(osu_fixture())
            refs,loaded,errors=index_references(path)
            self.assertFalse(refs);self.assertFalse(loaded)
            self.assertIn("untracked",errors["4969879"])
            self.assertEqual(len(errors),len(json.loads(CATALOG.read_text())["entries"]))


if __name__=="__main__":
    unittest.main()
