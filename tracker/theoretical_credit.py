"""Separate, non-accrediting 4K what-if credit for verified full judgments.

Port of Mania Hub dan-credit.ts and danClearBarFor, pinned at
ed96e5341fa5d73d13dbccbb2556c1aedee14a68.
Only the single-play credit formula, not hybrid assignment, skillset
aggregation, eligibility or player ranking. The caller must establish
chart side, resolved OD, full simulation and primary tile independently.
"""
import math

UPSTREAM_REVISION = "ed96e5341fa5d73d13dbccbb2556c1aedee14a68"
RC_ABOVE = ((0,0),(.25,0),(.675,.2),(.75,.7),(.875,1.1),(1,1.5))
RC_BELOW = ((0,0),(.2,-.5075),(.8,-1.25),(1,-1.5))
LN_ABOVE = ((0,0),(.01,0),(.015,.15),(.02,.3),(.025,.5),(.027,.7))
LN_BELOW = ((0,0),(1/6,-.5075),(4/6,-1.25),(5/6,-1.5),(1,-1.75))


def interpolate(anchors, at):
    if at<=anchors[0][0]:
        return anchors[0][1]
    for (a,x),(b,y) in zip(anchors,anchors[1:]):
        if at<=b:
            return x+(y-x)*(at-a)/(b-a)
    return anchors[-1][1]


def theoretical_credit_4k(*, chart_dan, side, simulation, primary_tile=None,
                          od_assigned, full_attempt, exclusion_reason):
    """Never feed this record to player aggregation.

    Unknown rice tile: report the full jack/non-jack range, not a chosen
    value. Partial attempts and unassigned OD have no comparable credit.
    """
    if side not in ("rc","ln") or not math.isfinite(chart_dan):
        raise ValueError("unsupported theoretical 4K chart side or Dan")
    if not isinstance(exclusion_reason,str) or not exclusion_reason.strip():
        raise ValueError("explicit exclusion reason required")
    result={"policy":"theoretical_single_play_credit_4k_v1",
            "upstream_revision":UPSTREAM_REVISION,"side":side,
            "raw_chart_dan":chart_dan,"exclusion_reason":exclusion_reason,
            "credit_eligible":False,"player_dan_credit":None,
            "theoretical_dan_credit":None,"theoretical_dan_credit_range":None}
    if not od_assigned or not full_attempt or simulation.get("full_attempt") is False:
        result["reason"]="unassigned OD or partial attempt"
        return result
    # Only fully validated physical-input simulations, not a V2 estimate.
    if (simulation.get("status")!="simulated"
            or simulation.get("upstream_revision")!=UPSTREAM_REVISION
            or simulation.get("player_dan_credit") is not None
            or simulation.get("total_judgments",0)<=0):
        raise ValueError("verified full simulation required")
    currency="stable" if side=="rc" else "v2"
    acc=simulation["accuracy_v1_percent" if side=="rc" else "accuracy_v2_percent"]/100
    if not math.isfinite(acc) or not 0<=acc<=1:
        raise ValueError("invalid accuracy")
    bar=.96 if side=="rc" else .97
    delta=acc-bar
    window=.05 if side=="rc" else .06
    result.update(accuracy=acc,bar=bar,currency=currency)
    if delta < -window-1e-9:
        result["reason"]="below theoretical credit window"
        return result
    if delta < -1e-9:
        offsets=[interpolate(RC_BELOW if side=="rc" else LN_BELOW,min(1,-delta/window))]
    elif side=="ln":
        offsets=[interpolate(LN_ABOVE,max(0,delta))]
    else:
        bonus=interpolate(RC_ABOVE,min(1,max(0,delta)/max(1-bar,.04)))
        offsets=[bonus*.5,bonus] if primary_tile is None else [bonus*(.5 if primary_tile=="jack" else 1)]
    values=[max(.5,min(chart_dan+offset,17.5) if side=="ln" else chart_dan+offset)
            for offset in offsets]
    if min(values)==max(values):
        result["theoretical_dan_credit"]=values[0]
    else:
        result["theoretical_dan_credit_range"]={"min":min(values),"max":max(values)}
    return result
