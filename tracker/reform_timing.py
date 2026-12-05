"""Fixed-rate, full-chart conversion checks; no fitted rates or partial charts."""
import math


def signature(notes):
    return tuple((c,t is not None) for c,h,t in sorted(notes,key=lambda n:(n[0],n[1])))


def fixed_rate_proof(source,ref,rate):
    # Preserve the exact arithmetic and output of the successful archive pilot.
    if not math.isfinite(rate) or rate<=0 or len(source)!=len(ref):return None
    offsets=[]
    for (c,h,t),(cc,hh,tt) in zip(sorted(source,key=lambda n:(n[0],n[1])),
                                   sorted(ref,key=lambda n:(n[0],n[1]))):
        if c!=cc or (t is None)!=(tt is None):return None
        offsets.append(hh-h/rate)
        if t is not None:offsets.append(tt-t/rate)
    if not offsets:return None
    lo,hi=min(offsets),max(offsets)
    residual=(hi-lo)/2
    if residual>2:return None
    return {"required_rate":rate,"endpoint_count":len(offsets),
            "max_abs_residual_ms":residual,"global_offset_ms":(hi+lo)/2,
            "rounding_compatible":residual<=.5+1e-7}


def two_stage_diagnostic(source,ref,rate):
    """Check explicitly specified candidate converters, not a wider tolerance.

    Stage 1 rounds the source to integer milliseconds, with either its
    original song origin or first head as origin. Stage 2 divides by the
    documented rate and rounds with a single common output offset.
    All lanes and hold endpoints must pass the original half-ms test.
    This does NOT establish that the historical author used either converter.
    """
    if not source or not math.isfinite(rate) or rate<=0:return []
    if signature(source)!=signature(ref):return []
    if any(h!=int(h) or (t is not None and t!=int(t)) for c,h,t in ref):return []
    results=[]
    for name,origin in (("song_zero",0.),("first_head",min(h for c,h,t in source))):
        for method,quantize in (("nearest_half_up",lambda v:math.floor(v+.5)),
                                ("truncate_toward_zero",math.trunc)):
            transformed=[(c,quantize(h-origin),None if t is None else quantize(t-origin))
                         for c,h,t in source]
            if any(t is not None and t<=h for c,h,t in transformed):continue
            if len({(c,h) for c,h,t in transformed})!=len(transformed):continue
            proof=fixed_rate_proof(transformed,ref,rate)
            if proof and proof["rounding_compatible"]:
                results.append(dict(proof,model="integer_source_then_rate_v1",origin_policy=name,
                    source_origin_ms=origin,source_quantizer=method,
                    historical_converter_corroborated=False,credit_eligible=False))
    return results
