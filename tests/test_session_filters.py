import json
import unittest
from unittest.mock import patch
from tracker import desktop_session_filters as filters, desktop_sessions as api
from tracker.incremental_store import file_hash
from scripts import native_mina_generalization_r32b as b, native_mina_session_r32 as native
from scripts import native_mina_r33 as flow
from scripts.native_mina_leoblack_features import NAMES
import test_desktop_sessions as base


def row(i, duration, seconds=0, rate=1., score=1.):
    model = dict(point=.93, robust_p90=.91, robust_p93=.6)
    return dict(chart_id=str(i), chart_key="X"+str(i), family=str(i), title="Map "+str(i),
                rate=rate, dominant="Stream", admitted=True, msds=dict(Overall=27., Technical=25.),
                models={m:model for m in b.ARMS.values()}, gains={m:dict(expected_gain=score) for m in b.ARMS.values()},
                global_gain={k:score for k in b.ARMS}, strategy_gain={k:score for k in b.ARMS},
                completion={}, exposure=dict(duration=duration, longest_run=90.,
                patterns={k:{"60":[seconds if k=="Minijacks" else 0,0]} for k in NAMES}))


class Filters(unittest.TestCase):
    def setUp(self):
        self.rows=[row(1,480,5,score=4),row(1,510,1,.95,3),row(2,110,0,score=2),
                   row(3,180,3),dict(row(4,12),admitted=False)]

    def test_unbounded_and_families(self):
        q,n=filters.select(self.rows,{},[])
        self.assertEqual(q,b.queue(self.rows))
        self.assertEqual(n,3)
        self.assertEqual(q[0]["title"],"Map 1")
        q,n=filters.select(self.rows,{"rateMax":.95},[])
        self.assertEqual([(x["chart_id"],x["rate"]) for x in q],[("1",.95)])
        q,n=filters.select(self.rows,{"duration":120},[])
        self.assertEqual([x["chart_id"] for x in q],["2"])
        self.assertEqual(filters.select(self.rows,{},["1"])[1],2)

    def test_intersection(self):
        q,n=filters.select(self.rows,dict(duration=180,rateMin=1,overall=27,count=1),[])
        self.assertEqual((len(q),n),(1,2))
        for limit in ({"duration":60},{"overall":24},{"rateMax":.90}):
            self.assertEqual(filters.select(self.rows,limit,[]),([],0))
        for invalid in (None,{"count":0},{"rateMax":1,"rateMin":2},{"count":True},
                        {"longest":90},{"technical":25},{"Minijacks":0},{"duration":float("nan")},{"__proto__":0}):
            with self.assertRaises(ValueError): filters.validate_filters(invalid)

    def test_preview_to_sealed_session(self):
        fixture=base.SessionTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        job=fixture.job()
        cap=job.run/("d"*32)
        cap.mkdir()
        (cap/"manifest.json").write_text("{}")
        profile_sha=file_hash(fixture.profile)
        job.stage("capture",phase="capture",source=profile_sha,cap=cap.name,
                  manifest=file_hash(cap/"manifest.json"),profile=str(fixture.profile))
        rating=dict(profile_sha256=profile_sha,capture_manifest_sha256=job.s["manifest"],live={"Overall":26.})
        def run(args,**kw):
            if not kw:return dict(passed=True,rating=rating)
            for r in self.rows:
                if r["admitted"]:
                    args.preview_pool.append(dict(chart_id=r["chart_id"],rate=r["rate"],heads=50,
                       library_metadata=dict(chart_key=r["chart_key"]),anchor_sha256="anchor-"+r["chart_id"]))
            return dict(passed=True,queue=b.queue(self.rows),rows=self.rows),dict(kind=b.KIND,
                r32a_sha256=b.R32A_SHA,profile_path=str(fixture.profile),rating=rating,entries=[],prior_score_hashes={})
        with patch.object(flow.Job,"config",return_value=(fixture.root,fixture.profile)), \
             patch.object(flow.Job,"verify_capture",return_value=cap),patch.object(flow,"inputs",return_value={}), \
             patch("scripts.native_mina_geometry_revalidate.audit",return_value={"passed":True}), \
             patch("scripts.native_mina_generalization_r32.run",side_effect=run), \
             patch.object(native,"inventory",return_value=[]),patch.object(native,"R32A_SHA",native.R32A_SHA), \
             patch.object(b,"R32A_SHA",b.R32A_SHA):
            job.execute("preview")
            self.assertFalse(list(cap.rglob("frozen.json")))
            self.assertEqual(fixture.call("filter",limits={"duration":5})["picks"],[])
            with self.assertRaises(ValueError):fixture.call("begin")
            self.assertEqual(len(fixture.call("reset")["picks"]),3)
            self.assertEqual(len(fixture.call("replace",index=1)["picks"]),2)
            fixture.call("filter",limits={"duration":120})
            native.R32A_SHA=job.s["pin"]
            fixture.profile.write_text("changed")
            with self.assertRaisesRegex(ValueError,"perfil"):fixture.job().begin()
            fixture.profile.write_text("snapshot")
            draft=filters.source(fixture.db,job.s)/"candidates.json"
            data=draft.read_bytes()
            draft.write_bytes(data+b" ")
            with self.assertRaisesRegex(ValueError,"vista previa"):fixture.job().begin()
            draft.write_bytes(data)
            fixture.job().execute("begin")
            self.assertEqual(api.state(fixture.db)["phase"],"active")
            current=api.state(fixture.db)
            item=current["items"][0]
            self.assertEqual((item.pop("msd"),item.pop("point")),(27.,.93))
            api.atomic_json(api.home(fixture.db)/"current.json",current)
            restored=api.state(fixture.db)["items"][0]
            self.assertEqual((restored["msd"],restored["point"]),(27.,.93))
            frozen=json.loads(next(cap.rglob("frozen.json")).read_text())
            self.assertEqual(frozen["selection"]["excluded"],["1"])
            self.assertEqual([e["anchor_sha256"] for e in frozen["entries"]],["anchor-2"])
            self.assertEqual(frozen["entries"][0]["index"],1)
            with self.assertRaises(ValueError):fixture.call("filter",limits={})

    def test_quick_has_no_side_effects(self):
        fixture=base.SessionTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        job=fixture.job()
        work=job.run/("d"*32)/("c"*32)
        folder=work/"session"
        folder.mkdir(parents=True)
        fixture.call("cancel")
        db=fixture.db
        before=(api.home(db)/"current.json").read_bytes()
        api.atomic_json(work/"search.json",dict(passed=True,rows=self.rows))
        api.atomic_json(folder/"frozen.json",dict(entries=[dict(queue=dict(family="1"))],
            profile_path=str(fixture.profile),report_sha256=file_hash(work/"search.json"),
            frozen_at="2026-12-17T11:00:00"))
        def quick(**kw):
            return fixture.call("quick",**dict({"excluded":[],"limits":{}},**kw))
        with patch("tracker.desktop_runtime.settings",return_value=dict(profile=str(fixture.profile))):
            with self.assertRaisesRegex(ValueError,"cerrada"): quick()
            api.atomic_json(folder/"session-end.json",dict(manifest_sha256=file_hash(folder/"frozen.json")))
            self.assertEqual(quick()["phase"],"quick")
            pick=quick()["picks"][0]
            self.assertEqual((pick["values"]["overall"], pick["point"]),(27.,.93))
            self.assertEqual([r["family"] for r in quick()["picks"]],["2","3"])
            self.assertEqual([r["family"] for r in quick(excluded=["2"])["picks"]],["3"])
            self.assertEqual(quick(limits={"duration":100})["picks"],[])
            with self.assertRaises(ValueError):quick(path="xx")
            with self.assertRaises(ValueError):quick(excluded=["xx"])
            (work/"search.json").write_text("{}")
            with self.assertRaisesRegex(ValueError,"cambió"):quick()
        self.assertEqual(before,(api.home(db)/"current.json").read_bytes())
