"""Content-addressed negative geometry evidence, never cached credit.

The caller must hash the actual selected source before lookup and only
remember a successful, exhaustive no-match (not an error). Separate audit
policies, reference inventories and parser versions cannot share entries.
"""
import sys
from .incremental_store import digest

KIND="credential_no_match_v1"

class NoMatchCache:
    def __init__(self,store,namespace,policy,references):
        self.store=store
        self.scope=digest([KIND,namespace,sys.version,policy,references])
        self.hits=0;self.writes=0

    def key(self,path,sha,index,inventory=None):
        return digest([self.scope,path.suffix.casefold(),sha,index,inventory])

    def contains(self,key):
        hit=self.store.get(KIND,key)=={"exhaustive_no_match":True}
        if hit:self.hits+=1
        return hit

    def remember(self,key):
        self.store.put(KIND,key,{"exhaustive_no_match":True})
        self.writes+=1

    def metrics(self):
        return {"hits":self.hits,"writes":self.writes}
