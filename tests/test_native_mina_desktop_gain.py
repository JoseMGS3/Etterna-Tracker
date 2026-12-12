import unittest
from types import SimpleNamespace
from scripts.native_mina_desktop_gain import reconstruct,grid_at
from scripts.native_mina_rating import selection_variants
from scripts.native_mina_perf import PreparedGain
from scripts.native_mina_gain import counterfactual
from scripts.native_mina_audit import SKILLS

def score(key,goal,rate=1.,value=20.,**changes):
    fields=dict(score_key=key,chart_key="X1",rate=rate,calc_version=527,valid=True,
                no_chord_cohesion=True,grade="Tier01",ssr_norm_percent=goal,
                stored_ssrs={k:value for k in SKILLS})
    fields.update(changes)
    return SimpleNamespace(**fields)

class DesktopGainTests(unittest.TestCase):
    def test_all_competitors_and_strict_improvement(self):
        scores,ties=reconstruct([score("a",.96),score("b",.95),score("c",.95,rate=1.1)],{"X1"})
        self.assertEqual(len(scores),3);self.assertEqual(ties,0)
        self.assertEqual({s["score_key"] for s in scores if s["pb"]},{"a","c"})
        variants=selection_variants(scores);p=PreparedGain(scores,variants)
        values={k:30. for k in SKILLS}
        old=counterfactual(scores,variants[0],"X1",1.,.95,values,prepared=p)
        self.assertEqual(old["status"],"not_pb_improvement")
        new=counterfactual(scores,variants[0],"X1",1.,.98,values,prepared=p)
        self.assertTrue(new["selected"]);self.assertGreater(new["delta"]["Overall"],0)
        self.assertEqual(set(new["delta"]),set(SKILLS))
    def test_invalid_competitor_displaces_pb(self):
        scores,_=reconstruct([score("a",.96),score("b",.97,valid=False)],{"X1"})
        self.assertEqual([s["score_key"] for s in scores if s["pb"]],["b"])
        self.assertEqual(selection_variants(scores)[0]["X1"],[])
    def test_ambiguity_and_missing_evidence(self):
        with self.assertRaises(NotImplementedError):
            reconstruct([score("a",.96),score("b",.96,value=21)],{"X1"})
        rows,ties=reconstruct([score("a",.96),score("b",.96)],{"X1"})
        self.assertEqual(ties,1)
        self.assertEqual(sum(s["pb"] for s in rows),1)
        with self.assertRaises(ValueError):reconstruct([score("a",.96,valid=None)],{"X1"})
        with self.assertRaisesRegex(ValueError,"missing/null axes"):reconstruct([score("a",.96,stored_ssrs={"Overall":20.})],{"X1"})
    def test_grid_interpolation(self):
        grid={"grid":[{k:float(i) for k in SKILLS} for i in range(14)]}
        self.assertEqual(grid_at(grid,1.05)["Overall"],3.5)
        self.assertIsNone(grid_at(grid,2.1))
    def test_saved_profile_baseline_and_stale_publication(self):
        import json
        import sqlite3
        import tempfile
        import xml.etree.ElementTree as ET
        from contextlib import closing
        from pathlib import Path
        from unittest.mock import patch
        from scripts import native_mina_desktop_gain as gain
        from tracker.incremental_store import file_hash
        samples=[score("a",.96),score("b",.95,rate=1.1)]
        rows,_=reconstruct(samples,{"X1"})
        expected=PreparedGain(rows,selection_variants(rows)).before
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);profile=root/"Save/LocalProfiles/00000000/Etterna.xml"
            profile.parent.mkdir(parents=True)
            (root/"Save/Preferences.ini").write_text("SortBySSRNormPercent=1\n")
            xml=ET.Element("Stats");general=ET.SubElement(xml,"GeneralData")
            ET.SubElement(general,"PlayerRating").text=str(expected["Overall"])
            skills=ET.SubElement(general,"PlayerSkillsets")
            for k,v in expected.items():ET.SubElement(skills,k).text=str(v)
            player=ET.SubElement(xml,"PlayerScores");chart=ET.SubElement(player,"Chart",Key="X1")
            for s in samples:
                rate=ET.SubElement(chart,"ScoresAt",Rate=str(s.rate));node=ET.SubElement(rate,"Score",Key=s.score_key)
                for k,v in (("SSRNormPercent",s.ssr_norm_percent),("SSRCalcVersion",527),("EtternaValid",1),("NoChordCohesion",1),("Grade","Tier01")):
                    ET.SubElement(node,k).text=str(v)
                values=ET.SubElement(node,"SkillsetSSRs")
                for k,v in s.stored_ssrs.items():ET.SubElement(values,k).text=str(v)
            ET.ElementTree(xml).write(profile,encoding="utf-8")
            config={"profile":str(profile)}
            pub={"native_profile":str(profile),"profile_sha256":file_hash(profile),"ratings":expected}
            with closing(sqlite3.connect(":memory:")) as db:
                db.execute("CREATE TABLE meta(key TEXT,value TEXT)")
                db.execute("INSERT INTO meta VALUES('profile',?)",(json.dumps(pub),))
                db.execute("CREATE TABLE plays(score_key TEXT)")
                db.executemany("INSERT INTO plays VALUES(?)",[(s.score_key,) for s in samples])
                with patch.object(gain,"cache_metadata",return_value={"X1":[]}):
                    _,prepared,proof,_,_=gain.prepare_baseline(db,root,config)
                    self.assertEqual(prepared.before,expected)
                    self.assertEqual(proof["max_abs_error"],0)
                    self.assertEqual(proof["xml_default_ssrs"]["total"],0)
                    (root/"Save/Preferences.ini").write_text("SortBySSRNormPercent=0\n")
                    _,_,disabled_proof,_,_=gain.prepare_baseline(db,root,config)
                    self.assertEqual(disabled_proof["reconstructed"],proof["reconstructed"])
                    self.assertEqual(disabled_proof["pb_accuracy_field"],"SSRNormPercent")
                    db.execute("DELETE FROM plays WHERE score_key='b'")
                    with self.assertRaisesRegex(ValueError,"inventories differ"):gain.prepare_baseline(db,root,config)
                    db.execute("INSERT INTO plays VALUES('b')")
                    profile.write_bytes(profile.read_bytes()+b"\n")
                    with self.assertRaisesRegex(ValueError,"Reload"):gain.prepare_baseline(db,root,config)

    def test_low_rate_float32_and_projection_geometry_rejection(self):
        from unittest.mock import Mock,patch
        from pathlib import Path
        from scripts import native_mina_desktop_gain as gain
        from scripts.native_mina_export import f32
        grid={"grid":[{k:float(i) for k in SKILLS} for i in range(14)]}
        self.assertEqual(grid_at(grid,f32(.7))["Overall"],0)
        service=Mock()
        service.calculate_chart.return_value={"rows_sha256":"other","timing_dependencies_sha256":"proof"}
        v={"variant_key":"V1:test:0","rows_sha256":"expected","source_digest":"proof"}
        with patch.object(gain,"local_simfile",return_value=Path("a.sm")),patch.object(gain.library,"valid_result",return_value=True):
            with self.assertRaisesRegex(ValueError,"geometry differs"):
                gain.project(service,Path("."),("a.sm",),v,{"chart_key":"X1","analysis_rate":1},.97,None)

    def test_recovered_xml_metadata_is_not_a_blanket_blocker(self):
        import tempfile
        from pathlib import Path
        from scripts.native_mina_desktop_gain import read_baseline_scores
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"Etterna.xml"
            template=(b'<Stats><GeneralData><DisplayName>name</DisplayName></GeneralData>'
                      b'<PlayerScores><Chart Key="X1" Song="song"><ScoresAt Rate="1.0">'
                      b'<Score Key="a"><SSRNormPercent>0.96</SSRNormPercent>'
                      b'<SSRCalcVersion>527</SSRCalcVersion><EtternaValid>1</EtternaValid>'
                      b'<NoChordCohesion>1</NoChordCohesion><Grade>Tier01</Grade>'
                      b'</Score></ScoresAt></Chart></PlayerScores></Stats>')
            for raw in (template.replace(b'Song="song"',b'Song="so\x01ng"'),
                        template.replace(b'>name<',b'>na\xffme<')):
                path.write_bytes(raw)
                rows,warnings=read_baseline_scores(path)
                self.assertEqual([r.score_key for r in rows],["a"])
                self.assertEqual(len(warnings),1)
                self.assertEqual(path.read_bytes(),raw)
            for raw in (template.replace(b'0.96',b'0.\x0196'),
                        template.replace(b'Tier01',b'Tier\x0101'),
                        template.replace(b'Key="a"',b'Key="a\x01"'),
                        template.replace(b'Rate="1.0"',b'Rate="broken"')):
                path.write_bytes(raw)
                with self.assertRaises(ValueError):read_baseline_scores(path)

    def test_publication_scope_exclusions_require_matching_evidence(self):
        import json
        import sqlite3
        import tempfile
        from contextlib import closing
        from pathlib import Path
        from scripts.native_mina_desktop_gain import validate_published_inventory
        samples=[score("a",.96),score("b",.95,chart_key="X7K")]
        profile={"profile_sha256":"test-sha","published_at":"test-time",
                 "calculated_ratings":{},"final_ratings":{}}
        records={"a":{"chart_key":"X1","rate":1.,"status":"simulated"},
                 "b":{"chart_key":"X7K","rate":1.,"status":"ignored_non_4k","scope_evidence":{"keycount":7}}}
        report={"incremental":{"profile_sha256":"test-sha"},"profile_view":dict(profile),"scores":records}
        with tempfile.TemporaryDirectory() as tmp,closing(sqlite3.connect(":memory:")) as db:
            path=Path(tmp)/"report.json"
            config={"last_report":str(path)}
            db.execute("CREATE TABLE plays(score_key TEXT)")
            db.execute("INSERT INTO plays VALUES('a')")
            def save():path.write_text(json.dumps(report),encoding="utf-8")
            save()
            self.assertEqual(validate_published_inventory(db,samples,{"X1"},profile,config),1)
            with self.assertRaisesRegex(ValueError,"missing_installed_4k=1"):
                validate_published_inventory(db,samples,{"X1","X7K"},profile,config)
            records["b"].pop("scope_evidence");save()
            with self.assertRaisesRegex(ValueError,"unproven omissions=1"):
                validate_published_inventory(db,samples,{"X1"},profile,config)
            records["b"]["scope_evidence"]={"keycount":7}
            report["profile_view"]["published_at"]="old";save()
            with self.assertRaisesRegex(ValueError,"identity mismatch"):
                validate_published_inventory(db,samples,{"X1"},profile,config)
            db.execute("INSERT INTO plays VALUES('extra')")
            with self.assertRaisesRegex(ValueError,"extra=1"):
                validate_published_inventory(db,samples,{"X1"},profile,config)
    def test_native_omitted_ssrs_keep_pb_competitors(self):
        original=score("a",.96,grade="Failed",stored_ssrs={})
        rows,_=reconstruct([original,score("b",.95)],{"X1"})
        absent=rows[0]
        self.assertEqual(absent["ssr_source"],"xml_loader_default_zero")
        self.assertEqual(absent["values"],{k:0. for k in SKILLS})
        self.assertEqual(original.stored_ssrs,{})
        self.assertTrue(absent["pb"])
        self.assertEqual(selection_variants(rows)[0]["X1"],[])
        rows,_=reconstruct([score("a",.96,stored_ssrs={}),score("b",.95)],{"X1"})
        self.assertEqual(selection_variants(rows)[0]["X1"][0]["values"],{k:0. for k in SKILLS})
        with self.assertRaises(ValueError):
            reconstruct([score("a",.96,stored_ssrs={k:None for k in SKILLS})],{"X1"})

    def test_equivalent_duplicate_grids_require_all_members(self):
        from pathlib import Path
        from unittest.mock import patch
        from scripts import native_mina_desktop_gain as gain
        members=[("a",("a.sm","","X1","","")),("b",("b.sm","","X1","",""))]
        v={"comparison":"exact_cache_match","rows_sha256":"a"*64,"row_count":100,
           "timing":gain.library.TIMING,"engine_sha256":"e"*64,
           "grid":[dict.fromkeys(SKILLS,1.)]*14,"full_grid":[dict.fromkeys(SKILLS,1.001)]*14}
        with patch.object(gain,"local_simfile",side_effect=lambda root,rel:Path(rel)),patch.object(gain.library,"valid_result",return_value=True) as check:
            self.assertEqual(set(gain.equivalent_grid_group(Path("."),members,{"a":v,"b":dict(v)})),{"a","b"})
            self.assertTrue(all(call.kwargs["strict"] for call in check.call_args_list))
            self.assertIsNone(gain.equivalent_grid_group(Path("."),members,{"a":v}))
            for field,value in (("comparison","differs_from_cache"),("rows_sha256","b"*64),
                                ("full_grid",[]),("timing","simfile"),("row_count",101)):
                self.assertIsNone(gain.equivalent_grid_group(Path("."),members,{"a":v,"b":dict(v,**{field:value})}))
            check.return_value=False
            self.assertIsNone(gain.equivalent_grid_group(Path("."),members,{"a":v,"b":v}))

    def test_shared_inventory_collision_and_snapshot(self):
        from unittest.mock import Mock
        from scripts.native_mina_desktop_gain import inventory_from_metadata
        resolver=Mock()
        resolver.identity.side_effect=lambda row:(row["id"],row["path"])
        def row(cid,key,msd):
            return {"id":cid,"path":cid+".sm","key":key,"msd":msd}
        native={"X1":[row("a","X1","1"),row("a","X1","2")],
                "X2":[row("b","X2","3"),row("b","X2","3")]}
        self.assertEqual(inventory_from_metadata(None,native,resolver),
                         {"b":("b.sm","3","X2",None,None)})

    def test_projection_groups_preserve_budget_and_unique_variant(self):
        from scripts.native_mina_desktop_gain import projection_groups,diversified_shortlist
        def entry(cid,key,rate,rank):
            return ({"chart":{"chart_id":cid,"chart_key":key,"analysis_rate":rate},
                     "_rank":(rank,),"difficulty":20.},None)
        candidates=[entry("a","X1",.9,0),entry("b","X2",1,1),
                    entry("a","X1",1,2),entry("a","X1",1.1,3),
                    entry("a","X1",1.2,4),entry("c","X3",1,5)]
        groups=projection_groups(candidates,5)
        self.assertEqual([len(g) for g in groups],[3,1,1])
        self.assertEqual([g[0][0]["chart"]["chart_id"] for g in groups],["a","b","c"])
        diverse=diversified_shortlist(candidates,{("a",90,20):[candidates[0]],("b",100,20):[candidates[1]]},4)
        self.assertEqual(len({(c[0]["chart"]["chart_id"],c[0]["chart"]["analysis_rate"]) for c in diverse}),len(diverse))

    def test_projection_batch_checks_geometry_and_preserves_order(self):
        from unittest.mock import Mock,patch
        from pathlib import Path
        from types import SimpleNamespace
        from scripts import native_mina_desktop_gain as gain
        service=Mock()
        service.calculate_chart.return_value={"rows_sha256":"expected","timing_dependencies_sha256":"proof",
            "results":[{"rows":[{"values":{"Overall":21.},"effective_goal":.93}]},
                       {"rows":[{"values":{"Overall":22.},"effective_goal":.96}]}]}
        v={"variant_key":"V1:test:0","rows_sha256":"expected","source_digest":"proof"}
        requests=[({"chart_key":"X1","analysis_rate":.9},.93),({"chart_key":"X1","analysis_rate":1.},.96)]
        with patch.object(gain,"local_simfile",return_value=Path("a.sm")),patch.object(gain.library,"valid_result",return_value=True),patch.object(gain,"counterfactual",side_effect=["first","second"]):
            self.assertEqual(gain.project_many(service,Path("."),("a.sm",),v,requests,SimpleNamespace(variants=[[]])),[("first",.93),("second",.96)])
            self.assertEqual(service.calculate_chart.call_count,1)
            self.assertEqual(service.calculate_chart.call_args.args[3],[{"command":"ssr","rate":.9,"goals":[.93]},{"command":"ssr","rate":1.,"goals":[.96]}])

    def test_impact_rank_considers_all_axes(self):
        from scripts.native_mina_desktop_gain import impact_rank
        before={k:28. for k in SKILLS};before["JackSpeed"]=21.
        def candidate(axis):
            values={k:20. for k in SKILLS};values[axis]=29.
            return {"chart":{"msds":values},"_rank":(0,)}
        self.assertLess(impact_rank(candidate("JackSpeed"),before,"Overall"),
                        impact_rank(candidate("Stream"),before,"Overall"))

    def test_multichart_chunks_and_transport_order(self):
        from unittest.mock import Mock,patch
        from scripts.native_mina_gain_batch import chunks,run_commands
        commands=[{"command":"ssr","rows":[[1,0.],[2,float(i+1)]],"rate":1.,"goals":[.93]} for i in range(9)]
        self.assertEqual([len(c) for c in chunks(commands)],[8,1])
        service=Mock();service.backend=None
        service._transport.return_value=[{},{"first":1},{"second":2}]
        with patch("scripts.native_mina_gain_batch.verify_info"),patch("scripts.native_mina_gain_batch.validate") as validate:
            self.assertEqual(run_commands(service,commands[:2]),[{"first":1},{"second":2}])
            self.assertEqual(service._transport.call_args.args[1],[{"command":"info"}]+commands[:2])
            self.assertEqual(validate.call_count,2)

    def test_impact_v2_uses_dominant_pool_without_fallback(self):
        from unittest.mock import patch
        from scripts.native_mina_desktop_gain import impact_v2_candidate
        chart={"dominant":"JackSpeed","msds":{"Overall":29.,"JackSpeed":28.}}
        a={"pool":"Overall","mode":"native"}
        model={"native":{"Overall":{"anchor":27.},"JackSpeed":{"anchor":21.}}}
        with patch("scripts.native_mina_desktop_gain.gain_candidate",return_value={"difficulty":28.,"target_accuracy":.91}) as mock:
            c=impact_v2_candidate(chart,a,model)
            self.assertEqual(mock.call_args.args[1]["pool"],"JackSpeed")
            self.assertEqual(c["estimate_skill"],"JackSpeed")
            self.assertEqual(c["difficulty"],29.)
            self.assertEqual(c["estimate_difficulty"],28.)
            mock.return_value=None
            self.assertIsNone(impact_v2_candidate(chart,a,model))

    def test_session_records_invalidated_by_token(self):
        from unittest.mock import patch,MagicMock
        from pathlib import Path
        from scripts import native_mina_desktop_gain as gain
        conn=MagicMock()
        with patch.object(gain,"_GRID_SESSION",None),patch.object(gain.library,"open_db",return_value=conn),patch.object(gain.library,"load",return_value={"a":{}}) as load,patch.object(gain,"library_token",return_value=(1,)) as token:
            self.assertFalse(gain.session_results(Path("a"),"ns")[1])
            self.assertTrue(gain.session_results(Path("a"),"ns")[1])
            self.assertEqual(load.call_count,1)
            token.return_value=(2,)
            self.assertFalse(gain.session_results(Path("a"),"ns")[1])
            self.assertEqual(load.call_count,2)

    def test_recovered_source_requires_same_geometry(self):
        from pathlib import Path
        from unittest.mock import patch
        from scripts import native_mina_gain_batch as batch
        from scripts.native_mina_legacy_overlay import EVIDENCE
        from scripts.native_mina_export import digest
        from scripts.native_mina_perf import encode
        source=Path("a.sm");rows=[[1,0.],[2,1.]]
        v={"inventory_identity":"ident","stat_digest":"token","source_digest":"proof",
           "timing":batch.lib.TIMING,"comparison":"exact_cache_match","source_evidence":EVIDENCE,
           "variant_key":"V1:"+"a"*64+":0","rows_sha256":digest(encode(rows)),"row_count":2}
        with patch.object(batch,"local_simfile",return_value=source),patch.object(batch.lib,"identity",return_value="ident"),patch.object(batch.lib,"source_snapshot",return_value=("token","proof",{str(source):"a"*64})),patch.object(batch,"recover_sm",return_value=rows) as recover:
            commands,check=batch.prepare_group(Path("."),("a.sm",),v,[({"analysis_rate":1.},.93)])
            check()
            self.assertEqual(commands[0]["rows"],rows)
            recover.return_value=[[1,0.],[2,2.]]
            with self.assertRaises(ValueError):batch.prepare_group(Path("."),("a.sm",),v,[({"analysis_rate":1.},.93)])

    def test_geometry_session_reuses_rows_but_checks_source(self):
        from collections import OrderedDict
        from pathlib import Path
        from unittest.mock import patch
        from scripts import native_mina_gain_batch as batch
        from scripts.native_mina_legacy_overlay import EVIDENCE
        from scripts.native_mina_export import digest
        from scripts.native_mina_perf import encode
        source=Path("a.sm");rows=[[1,0.],[2,1.]]
        v={"inventory_identity":"ident","stat_digest":"token","source_digest":"proof",
           "timing":batch.lib.TIMING,"comparison":"exact_cache_match","source_evidence":EVIDENCE,
           "variant_key":"V1:"+"a"*64+":0","rows_sha256":digest(encode(rows)),"row_count":2}
        args=(Path("."),("a.sm",),v,[({"analysis_rate":1.},.93)])
        with patch.object(batch,"_GEOMETRY",OrderedDict()),patch.object(batch,"local_simfile",return_value=source),patch.object(batch.lib,"identity",return_value="ident"),patch.object(batch.lib,"source_snapshot",return_value=("token","proof",{str(source):"a"*64})) as snapshot,patch.object(batch,"recover_sm",return_value=rows) as recover:
            first,check=batch.prepare_group(*args,session=True)
            self.assertFalse(check.geometry_session_hit)
            second,check=batch.prepare_group(*args,session=True)
            self.assertTrue(check.geometry_session_hit)
            self.assertEqual(first,second)
            self.assertEqual(recover.call_count,1)
            snapshot.return_value=("token","changed",{str(source):"b"*64})
            with self.assertRaises(ValueError):check()
            with self.assertRaises(ValueError):batch.prepare_group(*args,session=True)
            self.assertEqual(recover.call_count,1)

    def test_sqlite_administrative_change_requires_same_records(self):
        from pathlib import Path
        from unittest.mock import patch
        from scripts import native_mina_desktop_gain as gain
        path=Path("a");old={"a":{"grid":[1]}}
        with patch.object(gain,"library_token",return_value=(2,)),patch.object(gain,"read_grid_records",return_value=old) as read:
            self.assertEqual(gain.verify_primary_records(path,"ns",old,(1,)),(2,))
            read.assert_called_once_with(path,"ns")
            read.return_value={"a":{"grid":[2]}}
            with self.assertRaisesRegex(ValueError,"records changed"):
                gain.verify_primary_records(path,"ns",old,(1,))
