"""Opt-in incremental score checkpoints and guarded metadata hash reuse.

The fast path is not a cryptographic re-verification of unchanged files.
Strict mode remains the default. Never issue player credit from diagnostic
results, and never reuse an individual score across an ambiguous context.
"""
from pathlib import Path
from collections import Counter
import stat
from .incremental_store import canonical_path,io_path,stat_token,file_hash,digest

class FileProof:
    def __init__(self,store,fast=False):
        self.store=store;self.fast=fast;self.seen={};self.stats=Counter();self.pending={}
    def token(self,p):
        try:
            s=io_path(p).stat()
        except (FileNotFoundError,NotADirectoryError):return None
        if not stat.S_ISREG(s.st_mode):raise ValueError("expected regular file: "+str(p))
        return (s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_dev,s.st_ino)
    def hash(self,p):
        return self.hash_resolved(canonical_path(p,strict=False))

    def hash_resolved(self,p):
        """Internal path: caller has just resolved the source in this pass."""
        token=self.token(p)
        if p in self.seen:
            old,sha=self.seen[p]
            if old!=token:raise ValueError("file changed during update: "+str(p))
            return sha
        if token is None:
            self.seen[p]=(None,None);return None
        key=digest(["metadata_hash_v1",str(p),token])
        sha=self.store.get("file_proof",key) if self.fast else None
        if isinstance(sha,str) and len(sha)==64 and all(x in "0123456789abcdef" for x in sha):
            self.stats["metadata_hits"]+=1
        else:
            sha=file_hash(p);self.stats["hashed"]+=1
            if self.fast:self.pending[key]=sha
        if self.token(p)!=token:raise ValueError("file changed during proof")
        self.seen[p]=(token,sha)
        return sha
    def verify(self,*,strict=False):
        for p,(token,sha) in self.seen.items():
            if self.token(p)!=token:raise ValueError("file changed before publication: "+str(p))
            if strict and sha is not None and file_hash(p)!=sha:
                raise ValueError("file bytes changed before publication: "+str(p))

    def publish(self):
        # Publish hash memo in one short transaction, after validation.
        import json
        with self.store.db:
            self.store.db.executemany("INSERT OR REPLACE INTO artifacts VALUES(?,?,?)",
                [("file_proof",key,json.dumps(sha)) for key,sha in self.pending.items()])
        self.pending.clear()

def complete_simulation(r):
    return isinstance(r,dict) and r.get("status")=="simulated" and r.get("player_dan_credit") is None

def reusable(r,*,diagnostics=False):
    if not isinstance(r,dict) or r.get("player_dan_credit") is not None:return False
    status=r.get("status")
    if status=="simulated":
        return r.get("credit_eligible") is not False and complete_simulation(r.get("simulation"))
    if not diagnostics or r.get("credit_eligible") is not False:return False
    if status=="diagnostic_simulated":return complete_simulation(r.get("simulation"))
    if status=="failed":
        q=r.get("partial_simulation") or {}
        return q.get("credit_eligible") is False and q.get("full_attempt") is False and complete_simulation(q.get("simulation"))
    if status=="invalid":
        q=r.get("theoretical_dan") or {}
        return q.get("credit_eligible") is False and complete_simulation(q.get("simulation"))
    if status=="ignored_non_4k":return bool(r.get("scope_evidence"))
    # Missing, pending, theoretical-only incomplete and ambiguous attempts retry.
    return False

def independent_context(report,ck):
    chart=report["charts"].get(ck)
    candidates=report.get("replay_candidates",{}).get(ck,[])
    return bool(chart and not chart.get("source_ambiguous") and not chart.get("od_ambiguous") and not candidates)

def score_context(report,ck,plays,source_hashes):
    # Keep the complete played-rate set: classify_one prepares all rates.
    # New scores at an existing rate do not invalidate independent results.
    return digest(["individual_context_v1",report["charts"].get(ck),
        report.get("replay_candidates",{}).get(ck,[]),report.get("chart_issues",{}).get(ck,[]),
        sorted({p["rate"] for p in plays}),source_hashes])
