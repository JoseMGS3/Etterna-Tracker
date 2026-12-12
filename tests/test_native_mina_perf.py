import copy
import tempfile
import unittest
from pathlib import Path
from scripts.native_mina_export import SKILLS,f32,DEFAULT_ENGINE
from scripts.native_mina_audit import REV,SCHEMA
from scripts.native_mina_perf import EngineCache
from scripts.native_mina_prepared_rating import PreparedGain
from scripts.native_mina_rating import selection_variants
from scripts.native_mina_gain import counterfactual

def score(id,rate,goal,value):
    return {"score_key":id,"chart_key":"X1","rate":rate,"goal":goal,"calc_version":527,
            "valid":True,"no_cc":True,"failed":False,"pb":True,"values":{k:value for k in SKILLS}}

def transport(engine,commands,timeout=180):
    info={"schema":SCHEMA,"calc_version":527,"binding_revision":REV,"experimental":True,
          "ssr_goal_cap":.965,"low_acc_cutoff":.9,"ssr_rating_cap":40,"msd_goal":.93,"grind_scaling":True}
    out=[]
    for c in commands:
        mode=c["command"]
        if mode=="info":out.append(info);continue
        answer={"schema":SCHEMA,"calc_version":527,"mode":mode}
        if mode=="ssr":
            answer["rate"]=f32(c["rate"]);answer["rows"]=[{"goal":f32(g),"effective_goal":min(f32(g),f32(.965)),
                "grind_scaler":1.,"values":{k:float(len(c["rows"])) for k in SKILLS}} for g in c["goals"]]
        else:answer["rows"]=[{"rate":f32(r),"values":{k:float(len(c["rows"])) for k in SKILLS}} for r in c["rates"]]
        out.append(answer)
    return out

class PerfTests(unittest.TestCase):
    def test_cache_roundtrip_invalidation_and_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);engine=root/"engine";engine.write_bytes(b"test-engine");cache=root/"cache.db"
            c={"command":"ssr","rows":[[1,0.],[2,.1]],"rate":1.,"goals":[.95,.98]}
            cmd=[{"command":"info"},c,c]
            with EngineCache(cache,engine,create=True,transport=transport) as b:
                expected=b.request(engine,cmd);self.assertEqual(b.summary()["misses"],1)
                self.assertEqual(b.summary()["coalesced"],1)
                self.assertEqual(b.summary()["processes"],1)
            with EngineCache(cache,engine,transport=transport) as b:
                self.assertEqual(b.request(engine,cmd),expected);self.assertEqual(b.summary()["hits"],2)
                self.assertEqual(b.summary()["misses"],0);self.assertEqual(b.summary()["processes"],1)
                for changed in (dict(c,rate=1.1),dict(c,goals=[.93]),dict(c,rows=[[1,0.],[2,.100001]])):
                    b.request(engine,[{"command":"info"},changed])
                self.assertEqual(b.summary()["misses"],3)
                b.db.execute("UPDATE results SET payload=?",(b"{}",));b.db.commit()
                with self.assertRaises(ValueError):b.request(engine,cmd)
            engine.write_bytes(b"changed-engine")
            with EngineCache(cache,engine,transport=transport) as b:
                self.assertEqual(b.request(engine,cmd),expected);self.assertEqual(b.summary()["misses"],1)
            with self.assertRaises(FileExistsError):EngineCache(cache,engine,create=True,transport=transport)

    def test_no_failed_response_cached(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);engine=root/"engine";engine.write_bytes(b"engine")
            def bad(e,cmd,timeout):return transport(e,cmd,timeout)[:1]+[{"error":"bad"}]
            with EngineCache(root/"c.db",engine,create=True,transport=bad) as b:
                with self.assertRaises(ValueError):b.request(engine,[{"command":"info"},{"command":"msd","rows":[[1,0.]],"rates":[1.]}])
                self.assertEqual(b.summary()["entries"],0)

    def test_prepared_exact_replacement_nonselection_and_tie(self):
        a=score("a",1.,.94,30.);b=score("b",1.1,.94,20.);c=score("c",1.2,.94,20.)
        c["values"]["Stream"]=19.
        scores=[a,b,c];original=copy.deepcopy(scores)
        variants=selection_variants(scores);prepared=PreparedGain(scores,variants)
        for rate,goal,value in [(1.,.98,40.),(1.,.9,35.),(1.3,.98,10.),(1.3,.98,40.),(1.1,.98,32.)]:
            args=(scores,variants[0],"X1",rate,goal,{k:value for k in SKILLS})
            def evaluate(p):
                try:return counterfactual(*args,variants=variants,prepared=p)
                except NotImplementedError as e:return str(e)
            self.assertEqual(evaluate(None),evaluate(prepared))
        self.assertEqual(scores,original)
        self.assertGreater(prepared.stats["axis_hits"],0)

    def test_real_engine_batched_and_reopened_cache(self):
        if not DEFAULT_ENGINE.is_file():self.skipTest("Build native release engine first")
        from scripts.native_mina_export import request
        rows=[[1<<(i%4),i*.09] for i in range(400)]
        cmds=[{"command":"info"},{"command":"msd","rows":rows,"rates":[.7,1.,2.]},
              {"command":"ssr","rows":rows,"rate":1.,"goals":[.93,.965,.98]},
              {"command":"ssr","rows":rows,"rate":1.2,"goals":[.95]}]
        ref=[request(DEFAULT_ENGINE,[cmds[0],c])[1] for c in cmds[1:]]
        with tempfile.TemporaryDirectory() as tmp:
            cache=Path(tmp)/"cache.db"
            with EngineCache(cache,DEFAULT_ENGINE,create=True) as b:
                self.assertEqual(b.request(DEFAULT_ENGINE,cmds)[1:],ref)
                self.assertEqual(b.summary()["processes"],1)
            with EngineCache(cache,DEFAULT_ENGINE) as b:
                self.assertEqual(b.request(DEFAULT_ENGINE,cmds)[1:],ref)
                self.assertEqual(b.summary()["hits"],3)
                self.assertEqual(b.summary()["misses"],0)

    def test_specific_counterfactual_paths(self):
        scores=[score("a",1.,.94,30.),score("b",1.1,.94,25.)]
        variants=selection_variants(scores);prepared=PreparedGain(scores,variants)
        for rate,goal,value,status,selected in [(1.,.98,40.,"projected",True),
            (1.,.94,40.,"not_pb_improvement",None),(1.2,.98,10.,"projected",False)]:
            args=(scores,variants[0],"X1",rate,goal,{k:value for k in SKILLS})
            a=counterfactual(*args,variants=variants)
            b=counterfactual(*args,variants=variants,prepared=prepared)
            self.assertEqual(a,b);self.assertEqual(b["status"],status)
            self.assertEqual(b.get("selected"),selected)
        for prep in (None,prepared):
            with self.assertRaisesRegex(NotImplementedError,"Ambiguous top-two"):
                counterfactual(scores,variants[0],"X1",1.2,.98,{k:25. for k in SKILLS},variants=variants,prepared=prep)

    def test_prepared_aggregation_matches_reference_exactly(self):
        from functools import lru_cache
        from random import Random
        from scripts.native_mina_prepared_rating import _aggregate_prepared,_rating_term
        from scripts.native_mina_rating import aggregate_skill
        rng=Random(527)
        term=lru_cache(maxsize=32768)(_rating_term)
        vectors=[[],[0.],[100.],[25.]*300,[0.,.00001,20.,20.,100.],
                 [f32(rng.uniform(0,40)) for _ in range(3622)]]
        for _ in range(80):
            vectors.append([rng.choice([0.,18.,25.,30.,40.,f32(rng.uniform(0,100))])
                            for _ in range(rng.randrange(1,160))])
        for values in vectors:
            v=tuple(sorted(map(f32,values)))
            self.assertEqual(aggregate_skill(values),_aggregate_prepared(v,term))
        self.assertGreater(term.cache_info().hits,0)
        for v in ((-1.,),(101.,),(float("nan"),)):
            with self.assertRaises(ValueError):_aggregate_prepared(v,term)
