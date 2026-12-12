"""Experimental regularized accuracy estimate; no unsupported Overall fallback."""
import math

REGULARIZATION=12

def blend(overall,dominant):
    if not dominant:return None
    if not overall:return dict(dominant,hybrid_weight=1.,hybrid_components="dominant_only")
    n=dominant["maps"]
    w=n/(n+REGULARIZATION)
    # These are blended descriptive statistics, not calibrated quantiles.
    out=dict(dominant,maps=min(overall["maps"],n),hybrid_weight=w,hybrid_components="both",
             overall_maps=overall["maps"],dominant_maps=n,overall_median=overall["median"],dominant_median=dominant["median"])
    for k in ("median","q25","q75"):
        out[k]=w*dominant[k]+(1-w)*overall[k]
    out["confidence"]="high" if overall["confidence"]==dominant["confidence"]=="high" else "moderate"
    return out

def target(estimate):
    if estimate is None:return None
    value=math.floor(min(estimate["median"],.9975)*10000+1e-9)/10000
    return value if value>.8 else None
