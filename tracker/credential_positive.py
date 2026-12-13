"""Exact positive rejudge evidence, not cached accreditation decisions.

Enabled only by the incremental fast path. The caller still checks current
reference geometry, native score/pass/modifiers, actual input SHA and trial
eligibility. Unusual recovery paths always run fresh. A hit must bind the
complete ordinary trial, exact source and replay bytes, score metadata,
engine namespace and current backend dependencies.
"""
from .incremental_store import digest,file_hash
from .replay_judge import validate_response
import math

KIND="credential_rejudge_evidence_v1"

class PositiveEvidence:
    def __init__(self,store,dependencies,namespace):
        self.store=store
        self.scope=digest([KIND,dependencies,namespace])
        self.hits=0;self.writes=0

    def run(self,rejudge,path,index,shape,entry,trial,score,timeline,judge,*,root,input_sha):
        kwargs={"root":root}
        # Deliberately do not cache recovery/quantization evidence in v1.
        if (not getattr(judge,"namespace",None) or
            any(k in trial for k in ("cached_osu_timing","input_edge_recovery")) or
            not callable(getattr(score,"to_dict",None))):
            return rejudge(path,index,shape,entry,trial,score,timeline,judge,**kwargs)
        source=trial["file_sha256"]
        if file_hash(path)!=source:raise ValueError("credential source changed before rejudge")
        key=digest([self.scope,judge.namespace,str(root),str(path),index,
                    shape.notes,shape.od,shape.hp,shape.format,shape.beatmap_id,
                    entry["reference_od"],entry["side"],trial,score.to_dict(),input_sha])
        request={"notes":shape.notes,"chart_category":"rice" if entry["side"]=="rc" else "ln",
                 "rate":trial["rate"],"od":entry["reference_od"]}
        def check(sim,clock):
            validate_response(request,sim)
            residual=clock.get("global_corrected_max_abs_ms")
            if (not clock.get("anchors") or clock.get("unmatched_press_references")!=0 or
                type(residual) not in (int,float) or not math.isfinite(residual) or not 0<=residual<=1):
                raise ValueError("invalid cached clock evidence")
        saved=self.store.get(KIND,key)
        if isinstance(saved,dict):
            try:
                sim,clock=saved["simulation"],saved["clock"]
                if saved.get("proof_sha256")!=digest([key,sim,clock]):raise ValueError("evidence digest differs")
                check(sim,clock)
            except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):
                pass
            else:
                if file_hash(path)!=source:raise ValueError("credential source changed during cache lookup")
                self.hits+=1
                return sim,clock
        sim,clock=rejudge(path,index,shape,entry,trial,score,timeline,judge,**kwargs)
        check(sim,clock)
        if file_hash(path)!=source:raise ValueError("credential source changed during rejudge")
        self.store.put(KIND,key,{"simulation":sim,"clock":clock,"proof_sha256":digest([key,sim,clock])})
        self.writes+=1
        return sim,clock
