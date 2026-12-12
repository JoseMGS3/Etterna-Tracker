import unittest
from scripts.native_mina_allocation import allocate
from scripts.native_mina_playability import diverse
from scripts.native_mina_frontier_audit import ALLOCATION_CASES,allocation_summary
from scripts.native_mina_personal_frontier import RESEARCH

def entry(i,skill,rank,key=None,rate=1.):
    return {"chart":{"chart_id":str(i),"chart_key":str(i) if key is None else key,
                     "dominant":skill,"analysis_rate":rate},"rank":rank}

def rank(e):return (e["rank"],e["chart"]["chart_id"],e["chart"]["analysis_rate"])

def ids(rows):return [e["chart"]["chart_id"] for e in rows]

class AllocationTests(unittest.TestCase):
    def test_global_prioritizes_rank_and_unique_charts(self):
        a=[entry(0,"Stream",0,"a"),entry(1,"Stream",1,"a",1.05),
           entry(2,"Stream",2,"b"),entry(3,"Technical",9,"c")]
        self.assertEqual(ids(allocate(a,3,rank,"global")),["0","2","3"])
        self.assertEqual(ids(allocate(a,4,rank,"global")),["0","2","3","1"])
        self.assertEqual(ids(allocate(a,2,rank,"diverse")),["0","3"])
        self.assertEqual(allocate(a,3,rank,"diverse"),diverse(a,3,rank))

    def test_hybrid_quarter_then_global(self):
        a=[entry(i,"Stream",i) for i in range(8)]+[entry(8,"Technical",20),entry(9,"Stamina",21)]
        self.assertEqual(ids(allocate(a,8,rank,"hybrid")),["0","8","1","2","3","4","5","6"])
        self.assertEqual(ids(allocate(a,8,rank,"global")),[str(i) for i in range(8)])
        self.assertEqual(len(allocate(a,20,rank,"hybrid")),10)
        self.assertEqual(allocate(a,0,rank,"hybrid"),[])
        self.assertEqual(allocate([],8,rank,"global"),[])
        self.assertEqual(allocate([],8,rank,"hybrid"),[])
        with self.assertRaises(ValueError):allocate(a,8,rank,"unknown")

    def test_hybrid_keeps_unique_keys_before_repeat_rates(self):
        a=[entry(i,"Stream",i,"a",.7+i*.05) for i in range(6)]
        a += [entry(6,"Stream",6,"b"),entry(7,"Stamina",7,"c"),entry(8,"Stream",8,"d")]
        result=allocate(a,6,rank,"hybrid")
        self.assertEqual(len({e["chart"]["chart_key"] for e in result[:4]}),4)
        self.assertEqual(len({id(e) for e in result}),6)
        self.assertEqual(len(result),6)

    def test_factorial_keeps_rate_and_model_fixed(self):
        self.assertIn("frontier_base",RESEARCH)
        self.assertEqual({r[2] for r in ALLOCATION_CASES},{95})
        self.assertEqual({(r[3],r[4]) for r in ALLOCATION_CASES if r[1]=="frontier_base"},
                         {("diverse","diverse"),("global","diverse"),("diverse","global"),("global","global"),("hybrid","hybrid")})

    def test_screen_hash_ignores_selection_only(self):
        def make(selected):
            rows=[{"chart_id":str(i),"rate":1.,"dominant":"Stream","gain":.01*i,
                   "selected_for_full":i==selected} for i in range(2)]
            r={"preliminary_rows":rows,"preliminary_budget":2,"candidate_budget":1}
            case={"rows":[dict(rows[selected],msds={"Overall":27.},mass=.01)],"recommendations":[]}
            allocation_summary(case,r,"diverse","global")
            return case["screen_sha256"]
        self.assertEqual(make(0),make(1))
