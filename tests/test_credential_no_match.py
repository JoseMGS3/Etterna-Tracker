import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from tracker.incremental_store import Store,file_hash
from tracker.credential_no_match import NoMatchCache
from tracker import reform_archive as reform,verified_clears as registry
from tracker.chart_variant import variant_key

class NegativeMatchTests(unittest.TestCase):
    def test_shared_sources_subset_and_scope(self):
        from tracker.incremental_credentials import SharedSources
        from unittest.mock import Mock
        def lookup(roots,wanted):
            return {sha:Path(sha) for sha in wanted if sha!="missing"},{"inventory_scans":[{"complete":True}]}
        provider=Mock(side_effect=lookup)
        shared=SharedSources(provider)
        roots=[Path("Songs")]
        first,_=shared(roots,{"a","b","missing"})
        second,scan=shared(roots,{"b","missing"})
        self.assertEqual(second,{"b":first["b"]})
        self.assertTrue(scan["shared_source_lookup"])
        self.assertEqual(provider.call_count,1)
        shared(roots,{"c"})
        shared([Path("Other")],{"c"})
        self.assertEqual(provider.call_count,3)
        self.assertEqual(shared.hits,1)

    def test_key_invalidation(self):
        with TemporaryDirectory() as tmp,Store(Path(tmp)/"index.db") as store:
            p=Path(tmp)/"song.sm";p.write_text("chart")
            sha=file_hash(p)
            cache=NoMatchCache(store,"code","reform","catalog")
            k=cache.key(p,sha,"1",[(2,0,0)])
            self.assertFalse(cache.contains(k));cache.remember(k)
            self.assertTrue(cache.contains(k))
            for other in (cache.key(p,sha,"2",[(2,0,0)]),cache.key(p,sha,"1",[(3,0,0)]),
                          cache.key(p,"b"*64,"1",[(2,0,0)]),cache.key(p.with_suffix(".osu"),sha,"1",[(2,0,0)]),
                          NoMatchCache(store,"code","registry","catalog").key(p,sha,"1",[(2,0,0)]),
                          NoMatchCache(store,"changed","reform","catalog").key(p,sha,"1",[(2,0,0)]),
                          NoMatchCache(store,"code","reform","new catalog").key(p,sha,"1",[(2,0,0)])):
                self.assertFalse(cache.contains(other))

    def fixture(self,tmp):
        root=Path(tmp);songs=root/"Songs";songs.mkdir()
        p=songs/"song.osu";p.write_bytes(b"source")
        profile=root/"Etterna.xml";profile.write_text("<Stats><PlayerScores><Chart Key='Xtest'><ScoresAt Rate='1'><Score Key='S1'/></ScoresAt></Chart></PlayerScores></Stats>")
        cache=root/"cache.db";cache.write_bytes(b"native cache")
        sha=file_hash(p);shape=registry.Shape(((0,1000,None),(1,1500,None)),8.,8.,"osu",1)
        t={"status":"simulated","file_sha256":sha,"variant_key":variant_key(sha,None),
           "rate":1.0,"note_count":2,"source_mines":0,"source_rolls":0}
        report={"schema":"replay-profile-pilot-v12","summary":{"considered":1},"scores":{"S1":t},
            "incremental":{"ordinary_rating_policy_changed":False,"profile_sha256":file_hash(profile),
                           "dependencies":{"cache":file_hash(cache)}}}
        return root,songs,p,profile,cache,sha,shape,report

    def test_reform_warm_negative_and_inventory_change(self):
        with TemporaryDirectory() as tmp,Store(Path(tmp)/"index.db") as store:
            root,songs,p,profile,cache,sha,shape,report=self.fixture(tmp)
            a=SimpleNamespace(root=root,profile=profile,cache=cache,catalog=root/"catalog.zip",
                catalog_sha256="a"*64,source_dir=[songs],inventory_store=store,
                audit_only=True,cache_negative_matches=True)
            with patch.object(reform,"read_catalog",return_value=({},{},"a"*64,"b"*64)), \
                 patch.object(reform,"read_profile",return_value=([SimpleNamespace(score_key="S1")],[])), \
                 patch("tracker.incremental_index.indexed_sources",return_value=({sha:p},{})), \
                 patch.object(reform,"source_shape",return_value=(shape,0)) as parse:
                cold=reform.evaluate(a,live_report=report)
                warm=reform.evaluate(a,live_report=report)
                self.assertEqual(parse.call_count,1)
                self.assertEqual(warm["negative_match_cache"]["hits"],1)
                self.assertEqual(cold["local_attempts"],warm["local_attempts"])
                self.assertEqual(cold["counts"]["no_match"],warm["counts"]["no_match"])
                report["scores"]["S1"]["note_count"]=3
                changed=reform.evaluate(a,live_report=report)
                self.assertEqual(parse.call_count,2)
                self.assertEqual(changed["counts"]["source inventory differs"],1)

    def test_registry_warm_negative_reference_change_and_source_rehash(self):
        with TemporaryDirectory() as tmp,Store(Path(tmp)/"index.db") as store:
            root,songs,p,profile,cache,sha,shape,report=self.fixture(tmp)
            provider=lambda roots,wanted:({sha:p},{})
            with patch("tracker.player_dan.validate_trial"), \
                 patch.object(registry,"source_shape",return_value=shape) as parse, \
                 patch.object(registry,"validate_native",side_effect=ValueError("matched reference must be audited")):
                cold=registry.evaluate(report,root,profile,[songs],{},None,source_provider=provider,negative_store=store)
                warm=registry.evaluate(report,root,profile,[songs],{},None,source_provider=provider,negative_store=store)
                self.assertEqual(parse.call_count,1)
                self.assertEqual(warm["negative_match_cache"]["hits"],1)
                self.assertEqual(cold["audit_counts"],warm["audit_counts"])
                refs={registry.fingerprint(shape,with_od=False):[({"beatmap_id":1},shape)]}
                changed=registry.evaluate(report,root,profile,[songs],refs,None,source_provider=provider,negative_store=store)
                self.assertEqual(parse.call_count,2)
                self.assertEqual(changed["audit_counts"]["matched reference must be audited"],1)
                p.write_bytes(b"modified")
                invalid=registry.evaluate(report,root,profile,[songs],{},None,source_provider=provider,negative_store=store)
                self.assertEqual(invalid["audit_counts"]["source hash changed"],1)
                self.assertEqual(invalid["negative_match_cache"]["hits"],0)

if __name__=="__main__":unittest.main()
