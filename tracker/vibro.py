"""Presentation-only interpretation of pinned upstream 4K vibro evidence.

Keep original verdicts and candidate eligibility intact. Do not infer the
detector branch from the classifier's LN ratio: that ratio may come from
the mixed estimator. In the pinned MSD implementation, vibroAnalysis is
serialized exactly when uses_section_vibro(map) is true (not values_only).
The phase 3 worker always requests the full MSD payload.
"""
UPSTREAM_REV = "ed96e5341fa5d73d13dbccbb2556c1aedee14a68"
PRESENTATION_VERSION = "vibro-display-v1"


def interpret_vibro(verdict):
    status = verdict.get("vibro_status")
    vibro = verdict.get("vibro")
    ln_vibro = verdict.get("ln_vibro")
    method = "unknown"
    msd = verdict.get("msd")
    if (verdict.get("upstream_revision") == UPSTREAM_REV
            and verdict.get("version") == "dan-chart-v1"
            and isinstance(msd, dict) and msd.get("etternaVersion") == "0.72.3"
            and isinstance(msd.get("lnSkill"), dict)
            and msd["lnSkill"].get("keyCount") == 4
            and "vibro_status" in verdict):
        if "vibroAnalysis" in msd:
            if isinstance(msd["vibroAnalysis"], dict):
                method = "sectional"
        else:
            method = "alternative"

    # A positive detector takes precedence over a clean sectional result.
    if status == "excluded" or vibro is True or ln_vibro is True:
        display = "excluded"
    elif (method == "unknown" or verdict.get("supported") is not True
            or vibro is not False or ln_vibro is not False):
        display = "unknown"
    elif method == "sectional" and status in ("clean", "adjusted"):
        display = status
    elif method == "alternative" and status is None:
        # Clustering errors mean a negative longjack check is not assured.
        warnings = verdict.get("warnings")
        if not isinstance(warnings, list) or any(
            not isinstance(w, str) or w.startswith("Pattern clustering failed:")
            for w in warnings
        ):
            display = "unknown"
        else:
            display = "clean"
    else:
        display = "unknown"
    return {"vibro_detection_method": method, "vibro_display_status": display}


def annotate_report(charts):
    """Return counts for played-rate verdicts; annotate only report objects."""
    from collections import Counter
    counts = Counter()
    for chart in charts.values():
        if chart.get("status") != "calculated":
            continue
        bootstrap = chart.get("bootstrap_at_od9")
        if isinstance(bootstrap, dict):
            bootstrap.update(interpret_vibro(bootstrap))
        for verdict in chart["rate_verdicts"].values():
            verdict.update(interpret_vibro(verdict))
            counts[(verdict["vibro_detection_method"], verdict["vibro_display_status"])] += 1
    return {f"{method}:{status}": n for (method, status), n in sorted(counts.items())}
