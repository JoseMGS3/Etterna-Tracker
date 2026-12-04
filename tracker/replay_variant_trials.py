"""Represent corroborated alternative simulations without choosing a source.

One ScoreKey, multiple source trials, no historical identity or Dan credit.
Only a complete candidate set with at least two normal simulations can
yield this diagnostic status. A failed parser/marker/OD gate is not proof
that a source is historically impossible.
"""
import math
from datetime import datetime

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


def replay_concordance(trial):
    """Comparable residuals only; missing evidence never wins a tie."""
    values=(trial.get("clock", {}).get("global_corrected_max_abs_ms"),
            trial.get("geometry_max_delta_ms"), trial.get("geometry_tail_max_delta_ms"))
    return tuple(values) if all(isinstance(v,(int,float)) and math.isfinite(v) and v>=0
                                for v in values) else None


def select_best_accuracy(evidence, recent_scores=()):
    """Project policy: highest category-specific accuracy, not source identity.

    Keep the complete audit and choose only among fully validated trials.
    Exact ties use replay concordance, independent recent evidence, then key.
    This does not issue player credit (the aggregation phase is separate).
    """
    trials=evidence["variant_simulations"]
    if len(trials)<2 or evidence.get("source_identity_resolved") is not False:
        raise ValueError("multiple unresolved validated variants required")
    category=trials[0]["chart_category"]
    if category not in ("rice","ln","hybrid") or any(
            t["chart_category"]!=category or t["status"]!="simulated" for t in trials):
        raise ValueError("incompatible variant categories")
    metric="accuracy_v1_percent" if category=="rice" else "accuracy_v2_percent"
    if any(not math.isfinite(t["simulation"][metric]) for t in trials):
        raise ValueError("nonfinite variant accuracy")
    maximum=max(t["simulation"][metric] for t in trials)
    tied=[t for t in trials if t["simulation"][metric]==maximum]
    count=len(tied)
    criterion="category_accuracy" if count==1 else "stable_variant_key"
    reference=None
    if len(tied)>1 and all(replay_concordance(t) is not None for t in tied):
        best=min(replay_concordance(t) for t in tied)
        tied=[t for t in tied if replay_concordance(t)==best]
        if len(tied)==1:
            criterion="replay_concordance"
    if len(tied)>1:
        keys={t["variant_key"] for t in tied}
        recent=[]
        for score_key,r in recent_scores:
            # Only independently resolved ordinary simulations, never policy
            # selections or diagnostics. Require matching chart/category/OD.
            if (r.get("status")!="simulated" or r.get("source_resolution")!="unique_clock_candidate"
                    or r.get("variant_key") not in keys
                    or any(r.get(f)!=tied[0].get(f) for f in ("chart_key","chart_category","od"))
                    or r.get("credit_eligible") is False):
                continue
            try:
                when=datetime.fromisoformat(r["date_time"])
            except (KeyError,TypeError,ValueError):
                continue
            # Etterna profile timestamps are local, without timezones.
            if when.tzinfo is not None:
                continue
            recent.append((when,score_key,r["variant_key"]))
        if recent:
            newest=max(x[0] for x in recent)
            newest_records=[x for x in recent if x[0]==newest]
            if len({x[2] for x in newest_records})==1:
                _,reference,key=min(newest_records)
                tied=[t for t in tied if t["variant_key"]==key]
                criterion="recent_independent_score"
    chosen=min(tied,key=lambda t:t["variant_key"])
    return {"policy":"maximum_category_accuracy_v2","metric":metric,
            "tie_breaker":criterion,"recent_reference_score_key":reference,
            "variant_key":chosen["variant_key"],"source_identity_resolved":False,
            "selected_accuracy_percent":chosen["simulation"][metric],
            "ties":count,
            "selected_trial":chosen}
