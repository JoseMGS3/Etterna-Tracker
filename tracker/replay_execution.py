"""Current chart coverage is independent of saved judgment integrity.

A terminal suffix plus a reconciled denominator supports incomplete
execution, not proof of why gameplay ended or historical source identity.
"""
from pathlib import Path
from .incremental_store import file_hash
from .replay_rice_pilot import geometry_modifiers

def compare_execution(events,geometry,wife,*,identity):
    observed=[(e[2],e[0]) for e in events if e[3]<=5]
    actual=set(observed)
    result={"state":"unresolved","source_identity":identity,
            "recorded_heads":len(observed),"official_accuracy":wife["saved_ssr_norm_percent"],
            "recorded_head_accuracy":wife["reconstructed_j4"],"exclude_experimental_training":False}
    if not actual or len(actual)!=len(observed) or len(actual)!=wife["head_count"]:return result
    possibilities=[]
    for policy,heads in (("heads",set(geometry.anchors)),("heads_with_lifts",set(geometry.anchors)|set(geometry.lifts))):
        if not heads or actual-heads:continue
        missing=heads-actual;last=max(r for _,r in actual)
        acc=wife["reconstructed_j4"]*len(actual)/len(heads)
        possibilities.append({"policy":policy,"chart_heads":len(heads),"missing_heads":len(missing),
            "coverage":len(actual)/len(heads),"last_recorded_row":last,
            "last_chart_row":max(r for _,r in heads),
            "first_missing_row":min((r for _,r in missing),default=None),
            "terminal_suffix_only":bool(missing) and all(r>last for _,r in missing),
            "reconstructed_chart_accuracy":acc,"error_pp":100*(acc-wife["saved_ssr_norm_percent"])})
    result["candidates"]=possibilities
    matched={p["chart_heads"]:p for p in possibilities if abs(p["error_pp"])<=.01}
    if len(matched)!=1:return result
    p=next(iter(matched.values()));result.update(p)
    if not p["missing_heads"]:result["state"]="complete_current_geometry"
    elif p["terminal_suffix_only"]:
        result.update(state="incomplete_execution_compatible",exclude_experimental_training=True)
    else:result["state"]="missing_interior_or_mixed_heads"
    return result

def inspect_execution(root,play,events,wife,*,index=None):
    from .charts import build_index,normalize
    from .chart_variant import variant_key
    from .replay_geometry import full_geometry
    root=Path(root).resolve()
    if not isinstance(play.get("modifiers"),str) or geometry_modifiers(play["modifiers"]):
        return {"state":"unavailable","reason":"Unknown or transformed geometry"}
    if play.get("status")=="simulated_ambiguous_variant":
        return {"state":"unavailable","reason":"Ambiguous played source"}
    entries=(index if index is not None else build_index(root)).get(play["chart_key"],[])
    expected=play.get("variant_key")
    if not expected and len(entries)!=1:return {"state":"unavailable","reason":"No unique current source"}
    matches=[]
    for entry in entries:
        try:
            source=Path(entry.path).resolve(strict=True)
            if entry.index_error or not source.is_relative_to(root/"Songs"):continue
            before=file_hash(source);chart=normalize(entry)
            key=variant_key(chart["file_sha256"],chart["chart_index"])
            if chart["file_sha256"]!=before or (expected and key!=expected):continue
            geometry=full_geometry(chart)
            if file_hash(source)!=before:raise ValueError("Chart changed")
            matches.append(compare_execution(events,geometry,wife,identity={
                "scope":"published_variant" if expected else "unique_current_source",
                "source":str(source),"source_sha256":before,"variant_key":key}))
        except (OSError,ValueError,KeyError,TypeError,ArithmeticError,NotImplementedError):continue
    if len(matches)!=1:return {"state":"unavailable","reason":"Current geometry not uniquely verified"}
    return matches[0]
