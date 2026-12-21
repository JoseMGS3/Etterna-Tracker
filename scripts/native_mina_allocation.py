"""Research allocation policies; no changes to native rating or accuracy.

All policies prioritize distinct ChartKeys before repeat rates. A hybrid
reserves one quarter of its slots (rounded up) for round-robin exploration.
The remaining slots compete globally by the same rank, not skill identity.
"""
from .native_mina_playability import diverse

POLICIES=("diverse","global","hybrid")

def allocate(entries,budget,rank,policy):
    if policy not in POLICIES or budget<0:raise ValueError("Invalid allocation")
    if not budget:return []
    if policy=="diverse":return diverse(entries,budget,rank)
    ordered=sorted(entries,key=rank)
    if policy=="hybrid":
        # Use only unique charts in the exploration quota; do not spend
        # a reserved slot on another rate when new charts are available.
        first=[];seen=set()
        for e in ordered:
            key=e["chart"]["chart_key"]
            if key not in seen:first.append(e);seen.add(key)
        out=diverse(first,(budget+3)//4,rank)
    else:out=[]
    used={id(e) for e in out};seen={e["chart"]["chart_key"] for e in out}
    repeats=[]
    for e in ordered:
        if len(out)>=budget:break
        if id(e) in used:continue
        key=e["chart"]["chart_key"]
        if key in seen:repeats.append(e);continue
        out.append(e);seen.add(key)
    return out+repeats[:budget-len(out)]
