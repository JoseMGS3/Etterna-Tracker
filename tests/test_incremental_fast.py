import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import unittest
from tracker.incremental_store import Store,canonical_path,file_hash
from tracker.incremental_fast import FileProof,reusable,score_context
from tracker.incremental import run
from tracker.profile_view import compose,read_view
from tracker.sm_chartkey import candidate_key
from tracker.incremental_index import scan

KEY="X"+"a"*40

def ordinary():
    return {"status":"simulated","player_dan_credit":None,
            "simulation":{"status":"simulated","player_dan_credit":None}}

def failed():
    return {"status":"failed","credit_eligible":False,"player_dan_credit":None,
            "partial_simulation":{"credit_eligible":False,"full_attempt":False,
                                  "simulation":ordinary()["simulation"]}}

class FastTests(unittest.TestCase):
    def test_metadata_reuse_and_arrival(self):
        with TemporaryDirectory() as d:
            base=canonical_path(Path(d));p=base/"input";p.write_bytes(b"old")
            missing=base/"missing"
            with Store(base/"index.db") as store:
                cold=FileProof(store,True)
                self.assertEqual(cold.hash(p),file_hash(p));self.assertIsNone(cold.hash(missing))
                cold.verify(strict=True);cold.publish()
                warm=FileProof(store,True)
                self.assertEqual(warm.hash(p),file_hash(p))
                self.assertEqual(warm.stats["metadata_hits"],1)
                self.assertIsNone(warm.hash(missing))
                missing.write_bytes(b"new")
                with self.assertRaises(ValueError):warm.verify()
                p.write_bytes(b"changed size")
                changed=FileProof(store,True)
                self.assertEqual(changed.hash(p),file_hash(p))
                self.assertEqual(changed.stats["hashed"],1)

    def test_completed_diagnostics_do_not_become_credit(self):
        self.assertTrue(reusable(ordinary()))
        self.assertFalse(reusable(failed()))
        self.assertTrue(reusable(failed(),diagnostics=True))
        for status in ("pending","unavailable_chart","simulated_ambiguous_variant"):
            self.assertFalse(reusable(dict(failed(),status=status),diagnostics=True))
        self.assertFalse(reusable(dict(failed(),credit_eligible=True),diagnostics=True))

    def test_context_depends_on_rates_not_number_of_independent_plays(self):
        p={"score_key":"a","chart_key":KEY,"rate":1.0}
        report={"charts":{KEY:{"format":"sm"}}}
        a=score_context(report,KEY,[p],{})
        self.assertEqual(a,score_context(report,KEY,[p,dict(p,score_key="b")],{}))
        self.assertNotEqual(a,score_context(report,KEY,[p,dict(p,rate=1.1)],{}))

    def test_profile_floor_and_registry_scope(self):
        ratings={"rc":{"raw_dan":10.72,"skillsets":{"speed":{"raw_dan":11.23},"jack":{"raw_dan":10.49}}},"ln":{"raw_dan":5.4}}
        def row(category,raw,status="local_archive_clear"):
            return {"kind":"practice" if category else "course","skillset":category,"course_raw_dan":raw,
                    "status":status,"accuracy":.98,"ordinary_simulation_reproduced":True,
                    "player_dan_credit":None,"score_key":"a","reference_id":"ref"}
        reform={"local_attempts":[row(None,6.38),row("speed",12),row("jack",15,"local_archive_near_clear")]}
        registry={"all_qualifying_attempts":[dict(row("jack",14,"verified_clear"),verified_registry_credential=False)]}
        view=compose(ratings,reform,registry)
        self.assertEqual(view["rice"]["final_raw"],10.72)
        self.assertEqual(view["speed"]["final_raw"],12)
        self.assertEqual(view["speed"]["final_source"],"reform")
        self.assertEqual(view["jack"]["final_raw"],10.49)
        self.assertEqual(view["ln"]["final_raw"],5.4)
        self.assertEqual(ratings["rc"]["raw_dan"],10.72)

    def test_unchanged_scope_skips_enumeration_and_new_file_invalidates(self):
        with TemporaryDirectory() as d:
            base=canonical_path(Path(d));root=base/"Songs";root.mkdir()
            p=root/"a.osu";p.write_bytes(b"a")
            def parse(path,token,isolated):
                return file_hash(path),{"native_keys":{},"difficulties":[]}
            with Store(base/"index.db") as store,patch("tracker.incremental_index.parse_file",side_effect=parse):
                cold=scan(store,root,quick=True,ns="test")
                self.assertTrue(cold["complete"],cold["errors"])
                with patch("tracker.incremental_index.walk",side_effect=AssertionError("scope unnecessarily rescanned")):
                    warm=scan(store,root,quick=True,ns="test")
                self.assertEqual(warm["counts"]["quick_scope_reused"],1)
                (root/"b.sm").write_bytes(b"b")
                changed=scan(store,root,quick=True,ns="test")
                self.assertTrue(changed["complete"],changed["errors"])
                self.assertEqual(changed["counts"]["files_seen"],2)
                p.unlink()
                removed=scan(store,root,quick=True,ns="test")
                self.assertEqual(removed["counts"]["files_seen"],1)

    def test_native_sm_key_research(self):
        data={"format":"sm","bpms":[(0.,120.),(2.,180.)]}
        chart={"stepstype":"dance-single","note_data":"1000\n0200\n030M\n0001"}
        expected="X"+hashlib.sha1(b"1000120020012000041800001180").hexdigest()
        self.assertEqual(candidate_key(data,chart),expected)
        self.assertEqual(candidate_key(dict(data,format="ssc"),dict(chart,bpms=data["bpms"])),expected)
        with self.assertRaises(ValueError):candidate_key(dict(data,warps=[(1,1)]),chart)
        with self.assertRaises(ValueError):candidate_key(data,dict(chart,note_data="3000\n1000"))

    def test_incremental_reuses_individual_scores_and_publishes_view(self):
        with TemporaryDirectory() as d:
            root=canonical_path(Path(d));(root/"Save").mkdir()
            for n in ("Replays","ReplaysV2","InputData"):(root/"Save"/n).mkdir()
            profile=root/"profile.xml";profile.write_text("1")
            chart=root/"a.sm";chart.write_bytes(b"chart")
            plays=[{"score_key":"a","chart_key":KEY,"rate":1.},{"score_key":"b","chart_key":KEY,"rate":1.}]
            def imported(*args,**kwargs):
                return {"scores":[dict(p) for p in plays],"charts":{KEY:{"path":str(chart),"file_sha256":file_hash(chart)}}}
            evaluated=[]
            def execute(report,*args,selected_keys,**kwargs):
                evaluated.append(set(selected_keys))
                return {"scores":{k:(failed() if k=="b" else ordinary()) for k in selected_keys},
                        "performance":{"cache_hits":{},"cache_misses":{}}}
            def summary(rows,**kwargs):return {"schema":"replay-profile-pilot-v12","scores":rows,"summary":{"considered":len(rows)}}
            a=SimpleNamespace(root=root,profile=profile,index=root/"index.db",state=root/"state.db",
                cache=root/"cache.db",engine=root/"engine",upstream=root,node="node",discovery="legacy",
                manifest=None,reuse_scores=True,reuse_diagnostics=True,fast_metadata=True,force=False,
                reuse_groups=False,workers=1,batch_groups=10,no_replay_cache=False,
                reform_catalog=None,verified_references=None,source_dir=[])
            with patch("tracker.incremental.dependencies",return_value={"cache":"same"}), \
                 patch("tracker.incremental.import_profile",side_effect=imported), \
                 patch("tracker.incremental.execute_profile",side_effect=execute), \
                 patch("tracker.incremental.summarize_results",side_effect=summary), \
                 patch("tracker.player_dan.aggregate",return_value={"summary":{},"ratings":{"rc":None,"ln":None}}):
                a.output=root/"cold.json";cold=run(a)
                self.assertEqual(evaluated,[{"a","b"}])
                a.output=root/"warm.json";warm=run(a)
                self.assertEqual(warm["scores"],cold["scores"])
                self.assertEqual(warm["performance"]["individual_scores_reused"],2)
                self.assertEqual(warm["performance"]["groups_reused_individually"],1)
                self.assertEqual(warm["performance"]["groups_dirty"],0)
                self.assertEqual(warm["performance"]["scores_to_evaluate"],0)
                self.assertEqual(evaluated,[{"a","b"}])
                # R43: a verified whole-group hit needs no individual context.
                a.reuse_groups=True
                a.output=root/"group-hit.json"
                with patch("tracker.incremental.score_context",side_effect=AssertionError("unnecessary context")):
                    group=run(a)
                self.assertEqual(group["scores"],cold["scores"])
                self.assertEqual(group["performance"]["groups_reused"],1)
                self.assertEqual(group["performance"]["individual_keys_computed"],0)
                # R44C remains private: individual-only hits must not promote a group.
                with Store(a.index) as store,store.db:
                    store.db.execute("DELETE FROM artifacts WHERE kind='validated_group'")
                a.reuse_groups=True
                a.output=root/"individual-only.json";warm=run(a)
                self.assertEqual(warm["performance"]["groups_reused_individually"],1)
                with Store(a.index) as store:
                    self.assertEqual(store.db.execute("SELECT count(*) FROM artifacts WHERE kind='validated_group'").fetchone()[0],0)
                plays.append(dict(plays[0],score_key="c"));profile.write_text("2")
                a.output=root/"added.json";added=run(a)
                self.assertEqual(evaluated[-1],{"c"})
                self.assertEqual(added["incremental"]["delta"]["added"],1)
                self.assertEqual(read_view(a.index,profile)["profile_sha256"],file_hash(profile))
                plays[2]["rate"]=1.1;profile.write_text("3")
                a.output=root/"rate.json";run(a)
                self.assertEqual(evaluated[-1],{"a","b","c"})

    def test_deferred_group_reuses_only_unchanged_inputs(self):
        with TemporaryDirectory() as d:
            root=canonical_path(Path(d));(root/"Save").mkdir()
            for n in ("Replays","ReplaysV2","InputData"):(root/"Save"/n).mkdir()
            profile=root/"profile.xml";profile.write_text("1")
            play={"score_key":"a","chart_key":KEY,"rate":1.,"chart_status":"missing_chart","replay_paths":{}}
            def imported(*args,**kwargs):
                return {"scores":[play],"charts":{},"discovery_audit":{
                    "policy":"incremental_osu_candidates_v1","scans":[],"errors":[]}}
            evaluated=[]
            def execute(report,*args,selected_keys,**kwargs):
                evaluated.append(set(selected_keys))
                row={"status":"unavailable_chart","reason":"chart unavailable","credit_eligible":False,
                     "recorded_inventory_failure":"InputData unavailable"}
                return {"scores":{k:row for k in selected_keys},
                        "performance":{"cache_hits":{},"cache_misses":{}}}
            def summary(rows,**kwargs):
                return {"schema":"replay-profile-pilot-v12","scores":rows,"summary":{"considered":len(rows)}}
            a=SimpleNamespace(root=root,profile=profile,index=root/"index.db",state=root/"state.db",
                cache=root/"cache.db",engine=root/"engine",upstream=root,node="node",discovery="legacy",
                manifest=None,reuse_scores=True,reuse_diagnostics=True,fast_metadata=True,force=False,
                reuse_groups=True,reuse_deferred=True,workers=1,batch_groups=10,no_replay_cache=False,
                reform_catalog=None,verified_references=None,source_dir=[])
            with patch("tracker.incremental.dependencies",return_value={"cache":"same"}), \
                 patch("tracker.incremental.import_profile",side_effect=imported), \
                 patch("tracker.incremental.execute_profile",side_effect=execute), \
                 patch("tracker.incremental.summarize_results",side_effect=summary), \
                 patch("tracker.player_dan.aggregate",return_value={"summary":{},"ratings":{"rc":None,"ln":None}}):
                a.output=root/"cold.json";cold=run(a)
                self.assertEqual(cold["performance"]["deferred_groups_written"],1)
                a.output=root/"warm.json";warm=run(a)
                self.assertEqual(warm["performance"]["deferred_scores_reused"],1)
                self.assertEqual(warm["scores"],cold["scores"])
                self.assertEqual(warm["performance"]["deferred_expiry"],cold["performance"]["deferred_expiry"])
                self.assertEqual(evaluated,[{"a"}])
                # A new replay changes the signature even if the XML is the same.
                replay=root/"Save"/"InputData"/"a"
                replay.write_bytes(b"new")
                play["replay_paths"]={"InputData":str(replay)}
                a.output=root/"changed.json";changed=run(a)
                self.assertEqual(changed["performance"]["deferred_scores_reused"],0)
                self.assertEqual(changed["performance"]["deferred_groups_written"],0)
                self.assertEqual(evaluated,[{"a"},{"a"}])

if __name__=="__main__":unittest.main()
