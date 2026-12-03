"""Represent corroborated alternative simulations without choosing a source.

One ScoreKey, multiple source trials, no historical identity or Dan credit.
Only a complete candidate set with at least two normal simulations can
yield this diagnostic status. A failed parser/marker/OD gate is not proof
that a source is historically impossible.
"""
import math

from .chart_variant import variant_key

POLICY = "ambiguous_variant_ranges_v1"


def collect_variant_trials(trials):
    """Return diagnostic ranges or reject incomplete/heterogeneous trials.

    trials: pairs of source chart records and their isolated pilot results.
    No representative score is selected or forwarded to rating aggregation.
    """
    accepted, rejected, seen = [], [], set()
    for chart, result in trials:
        key = variant_key(chart["file_sha256"],chart["chart_index"])
        if key in seen:
            raise ValueError("duplicate variant trial")
        seen.add(key)
        if result["status"] == "simulated":
            if (result.get("variant_key") != key
                    or result.get("file_sha256") != chart["file_sha256"]
                    or result.get("player_dan_credit") is not None):
                raise ValueError("variant trial identity differs")
            accepted.append(result)
        else:
            evidence=result.get("source_candidate_diagnostics",[])
            if (result["status"]!="pending"
                    or result.get("reason")!="ambiguous chart source: no candidate passes clock"
                    or len(evidence)!=1 or evidence[0].get("clock_passed") is not False
                    or evidence[0].get("file_sha256")!=chart["file_sha256"]
                    or evidence[0].get("chart_index")!=chart["chart_index"]):
                raise ValueError("variant trial has unresolved source validation")
            rejected.append({"variant_key":key,"clock_evidence":evidence[0]})
    if len(accepted)<2:
        raise ValueError("variant trials require multiple corroborated sources")
    # Only comparable performances, not distinct rulesets or note inventories.
    fields=("chart_key","rate","od","chart_category","note_count",
            "source_holds","source_mines","source_rolls")
    first=accepted[0]
    if any(a[f]!=first[f] for a in accepted[1:] for f in fields):
        raise ValueError("variant trials disagree on score semantics")
    if any(a["simulation"][f]!=first["simulation"][f]
           for a in accepted[1:] for f in ("accuracy_mode","total_judgments","upstream_revision","windows")):
        raise ValueError("variant trials disagree on judge semantics")
    def interval(values):
        values=list(values)
        if any(not isinstance(v,(int,float)) or not math.isfinite(v) for v in values):
            raise ValueError("nonfinite variant result")
        return {"min":min(values),"max":max(values)}
    return {"policy":POLICY,"source_identity_resolved":False,
            "variant_simulations":sorted(accepted,key=lambda a:a["variant_key"]),
            "clock_rejected_variants":sorted(rejected,key=lambda a:a["variant_key"]),
            "candidate_count":len(seen),
            "accuracy_v1_percent_range":interval(a["simulation"]["accuracy_v1_percent"] for a in accepted),
            "accuracy_v2_percent_range":interval(a["simulation"]["accuracy_v2_percent"] for a in accepted),
            "raw_dan_range":interval(a["raw_dan"] for a in accepted)}
