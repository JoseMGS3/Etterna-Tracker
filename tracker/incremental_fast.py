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
    # Incomplete results cannot enter the ordinary checkpoint.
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

# Deferred group outcomes are short-lived and are never promoted into the
# permanent ordinary checkpoint or independent-score checkpoint.
DEFERRED_SECONDS=900

def discovery_complete(report):
    audit=report.get("discovery_audit")
    external=report.get("external_source_audit")
    return (isinstance(audit,dict) and audit.get("policy")=="incremental_osu_candidates_v1"
            and audit.get("errors")==[] and not audit.get("withheld_keys")
            and isinstance(audit.get("scans"),list)
            and all(isinstance(s,dict) and s.get("complete") is True for s in audit["scans"])
            and (external is None or (isinstance(external,dict) and external.get("errors")==[])))

def deferred_group(rows,plays,report):
    """Admit only explicit, repeatable evidence, not arbitrary exceptions."""
    if not rows or not all(isinstance(r,dict) for r in rows.values()) or not discovery_complete(report):return False
    from .replay_variant_trials import select_best_accuracy
    from .player_dan import select_trial
    independent=tuple((sk,r) for sk,r in rows.items() if r.get("status")=="simulated")
    play_by_key={p["score_key"]:p for p in plays}
    if set(rows)!=set(play_by_key):return False
    for sk,r in rows.items():
        if reusable(r,diagnostics=True):continue
        if r.get("player_dan_credit") is not None or r.get("credit_eligible") is True:return False
        status=r.get("status")
        reason=r.get("reason")
        play=play_by_key[sk]
        paths=play.get("replay_paths") or {}
        missing_input=(not paths.get("InputData") and not paths.get("InputDataCompressed")
                        and r.get("recorded_inventory_failure")=="InputData unavailable")
        if status=="invalid" and r.get("credit_eligible") is False:
            # This branch rejects transformations directly, without an
            # incomplete theoretical or diagnostic calculation.
            if (reason=="Incompatible chart transformation" and r.get("invalid_modifiers")
                    and not r.get("theoretical_dan_unavailable")):continue
        if status=="failed" and reason=="native grade Failed" and r.get("credit_eligible") is False:
            if missing_input:continue
        if status=="unavailable_chart" and reason=="chart unavailable" and r.get("credit_eligible") is False:
            ck=play["chart_key"]
            if (play.get("chart_status")=="missing_chart" and not report["charts"].get(ck)
                    and not report.get("replay_candidates",{}).get(ck)
                    and (missing_input or (r.get("recorded_inventory") and not r.get("recorded_inventory_failure")))):
                continue
        if status=="pending" and reason in ("unsupported input sequence","hold drop marker ownership unresolved"):
            d=r.get("recorded_diagnostic") or {}
            if (r.get("r41_failure") in ("chronological order does not preserve alternating key state",
                    "incomplete recorded attempt","early hold proof requires only corroborated hold overlaps")
                    and d.get("policy")=="recorded_inventory_only" and d.get("credit_eligible") is False
                    and d.get("physical_input_simulated") is False and d.get("full_attempt") is False
                    and d.get("fixed_taps") and not d.get("fixed_taps_unavailable")
                    and not r.get("recorded_diagnostic_unavailable")):continue
        if status=="simulated_ambiguous_variant" and r.get("credit_eligible") is False:
            # The existing aggregation may credit a policy-selected variant.
            # Revalidate the exact selection using the complete group, never
            # store or reuse this outcome as an individual score.
            try:
                select_trial(r)
                selection=select_best_accuracy(r["variant_evidence"],independent)
                if r["variant_selection"]=={k:v for k,v in selection.items() if k!="selected_trial"}:
                    continue
            except (KeyError,ValueError,TypeError,ArithmeticError,IndexError):
                pass
        return False
    return True

def read_deferred(value,plays,report,now):
    if not isinstance(value,dict) or value.get("schema")!=1:return None
    when=value.get("created")
    if type(when) not in (int,float) or not 0<=now-when<DEFERRED_SECONDS:return None
    rows=value.get("rows")
    if not isinstance(rows,dict):return None
    try:
        return rows if deferred_group(rows,plays,report) else None
    except (KeyError,ValueError,TypeError,AttributeError,ArithmeticError,IndexError):
        return None
