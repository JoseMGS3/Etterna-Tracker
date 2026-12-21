"""Snapshot-scoped rating-only optimization; not a library grid dependency."""
from bisect import bisect_left, bisect_right, insort
from collections import Counter, OrderedDict, defaultdict
from functools import lru_cache
import math
import time

from .native_mina_export import f32
from .native_mina_normalizer import add, sub, mul, div
from .native_mina_rating import AXES

def _rating_term(value,rating):
    den=math.erfc(.1*sub(value,rating))
    return max(0.,2./den-2.) if den else math.inf


def _aggregate_prepared(vector,term):
    """Same search and ordered double addition as aggregate_skill.

    PreparedGain owns sorted Float32 tuples. Skip only the prefix that
    the reference would skip, and reuse exact individual summands.
    Never group equal terms or replace sequential addition with fsum.
    """
    if any(not 0<=v<=100 for v in vector):
        raise ValueError("Rating input outside bounded native range")
    rating=0.;resolution=f32(10.24)
    for _ in range(11):
        for step in range(100000):
            rating=add(rating,resolution)
            total=0.
            for v in vector[bisect_right(vector,rating):]:
                total+=term(v,rating)
            if math.pow(2.,rating*.1)>=total:break
        else:raise ValueError("Rating search did not converge")
        rating=sub(rating,resolution);resolution=div(resolution,2.)
    return min(100.,max(0.,mul(add(rating,mul(resolution,2.)),f32(1.05))))


class PreparedGain:
    """Snapshot-scoped exact rating optimization. No persisted player data."""
    def __init__(self,scores,variants):
        self.groups=defaultdict(list)
        for s in scores:
            if s["score_key"]=="~native-hypothetical":raise ValueError("Synthetic score key collision")
            self.groups[s["chart_key"]].append(s)
        if not variants or sum(sum(map(len,v.values())) for v in variants)*len(AXES)>2_000_000:
            raise ValueError("Prepared rating pool exceeds bounds")
        self.variants=variants;self.vectors=[];self.memo=OrderedDict();self.memo_values=0
        self.stats=Counter()
        self._term=lru_cache(maxsize=32768)(_rating_term)
        for v in variants:
            pool=[s for group in v.values() for s in group]
            self.vectors.append({k:tuple(sorted(f32(s["values"][k]) for s in pool)) for k in AXES})
        self.before=self._invariant([self._ratings(v) for v in self.vectors])

    @staticmethod
    def _invariant(values):
        if any(v!=values[0] for v in values[1:]):raise NotImplementedError("Rating depends on ambiguous score selection")
        return values[0]

    def _axis(self,vector):
        if vector in self.memo:
            self.stats["axis_hits"]+=1;self.memo.move_to_end(vector);return self.memo[vector]
        self.stats["axis_calculations"]+=1
        start=time.perf_counter()
        value=_aggregate_prepared(vector,self._term)
        self.stats["axis_seconds"]+=time.perf_counter()-start
        if len(vector)<=500000:
            while self.memo and (self.memo_values+len(vector)>500000 or len(self.memo)>=256):
                old,_=self.memo.popitem(last=False);self.memo_values-=len(old)
            self.memo[vector]=value;self.memo_values+=len(vector)
        return value

    def metrics(self):
        cache=self._term.cache_info()
        return {**self.stats,"term_hits":cache.hits,"term_misses":cache.misses,
                "term_entries":cache.currsize,"axis_memo_entries":len(self.memo)}

    def _ratings(self,vectors):
        v={k:self._axis(vectors[k]) for k in AXES}
        total=0.
        for k in AXES:total=add(total,v[k])
        v["Overall"]=div(total,len(AXES));return v

    def after(self,key,replacement):
        out=[]
        for variant,vectors in zip(self.variants,self.vectors):
            new={}
            for k in AXES:
                remove=Counter(f32(s["values"][k]) for s in variant.get(key,[]))
                insert=Counter(f32(s["values"][k]) for s in replacement)
                if remove==insert:new[k]=vectors[k];continue
                values=list(vectors[k])
                for x in (remove-insert).elements():
                    i=bisect_left(values,x)
                    if i==len(values) or values[i]!=x:raise ValueError("Prepared contribution missing")
                    values.pop(i)
                for x in (insert-remove).elements():insort(values,x)
                new[k]=tuple(values)
            out.append(self._ratings(new))
        return self._invariant(out)
