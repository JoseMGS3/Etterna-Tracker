"""Conservative separation of desktop presentation from calculation caches.

Only explicitly reviewed presentation-only files are excluded. Unknown/new
modules, runtime orchestration, snapshot capture, ordinary scoring, rating
aggregation, credentials and their shared dependencies remain in scope.
The independent inventory namespace and exact engine request keys do not
change. A new namespace is intentionally a one-time cache miss.
"""
from pathlib import Path
from .incremental_store import digest,file_hash

PRESENTATION_PY=frozenset({
    "desktop_api.py",
    "desktop_health.py",
    "desktop_charts.py",
    "desktop_clears.py",
    "desktop_contributions.py",
    "desktop_dan_plot.py",
    "desktop_insights.py",
    "desktop_judgments.py",
    "desktop_library_analysis.py",
    "desktop_presentation.py",
    "desktop_progression.py",
    "desktop_publish.py",
})
PRESENTATION_JS=frozenset({"desktop-dan-plot.mjs"})

def backend_namespace(base=None):
    base=Path(base) if base is not None else Path(__file__).resolve().parent
    return digest(["backend_calculation_v2",[
        (p.relative_to(base).as_posix(),file_hash(p))
        for p in sorted(base.rglob("*.py"))
        if p.relative_to(base).as_posix() not in PRESENTATION_PY
    ]])

def script_namespace(base=None):
    base=Path(base) if base is not None else Path(__file__).resolve().parents[1]/"scripts"
    return digest(["backend_scripts_v2",[
        (p.name,file_hash(p)) for p in sorted(base.glob("*.mjs"))
        if p.name not in PRESENTATION_JS
    ]])

def credential_namespace(base=None):
    base=Path(base) if base is not None else Path(__file__).resolve().parent
    catalog=base/"verified_clear_catalog.json"
    return digest(["credential_calculation_v2",backend_namespace(base),
                   file_hash(catalog) if catalog.exists() else None])
