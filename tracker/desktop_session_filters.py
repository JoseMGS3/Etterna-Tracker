"""Optional filters on R32B's admitted candidates, before sealing the manifest."""
from math import isfinite
from pathlib import Path
import re

from .desktop_sessions import directory

LIMITS = ("duration", "overall", "rateMin", "rateMax", "count")


def validate_filters(values):
    if not isinstance(values, dict) or set(values) - set(LIMITS):
        raise ValueError("Filtro desconocido")
    for key, value in values.items():
        if type(value) not in (int, float) or not 0 <= value <= 1e8 or not isfinite(value):
            raise ValueError("Usa valores positivos o cero")
        if key == "count" and (type(value) is not int or not 1 <= value <= 12):
            raise ValueError("Elige entre 1 y 12 mapas")
    if values.get("rateMin", 0) > values.get("rateMax", float("inf")):
        raise ValueError("El rate mínimo supera al máximo")


def metrics(r):
    return dict(duration=r["exposure"]["duration"], overall=r["msds"]["Overall"])


def select(rows, limits, excluded):
    from scripts.native_mina_generalization_r32b import queue
    validate_filters(limits)
    ready = []
    for r in rows:
        if not r["admitted"] or r["family"] in excluded:
            continue
        if not limits.get("rateMin", 0) <= r["rate"] <= limits.get("rateMax", float("inf")):
            continue
        m = metrics(r)
        if all(m[k] <= v for k, v in limits.items() if k not in ("rateMin","rateMax","count")):
            ready.append(r)
    return queue(ready)[:limits.get("count", 12)], len({r["family"] for r in ready})


def checked(path, sha):
    import json
    from hashlib import sha256
    data = Path(path).read_bytes()
    if sha256(data).hexdigest() != sha:
        raise ValueError("La vista previa cambió en disco. Descártala y repite la captura.")
    return json.loads(data)


def source(db, s):
    if not all(re.fullmatch("[0-9a-f]{32}", s[k]) for k in ("original","draft")):
        raise ValueError("Ruta de vista previa inválida")
    return directory(db, s)/s["original"]/s["draft"]


def preview(result, limits, excluded):
    queue, count = select(result["rows"], limits, excluded)
    lookup = {(r["chart_id"],r["rate"]):r for r in result["rows"]}
    picks = []
    for q in queue:
        r = lookup[q["chart_id"],q["rate"]]
        picks.append(dict(title=q["title"], rate=q["rate"], point=q["point"], dominant=q["dominant"],
                          family=q["family"], chart=q["chart_id"], values=metrics(r)))
    return dict(limits=limits, excluded=excluded, picks=picks, available=count)


def change(db, s, args):
    limits, excluded = s["limits"], s["excluded"]
    if args["op"] == "filter":
        limits = args["limits"]
    elif args["op"] == "replace":
        excluded = [*excluded, s["picks"][args["index"]-1]["family"]]
    else:
        limits, excluded = {}, []
    result = checked(source(db,s)/"candidates.json", s["candidates_sha"])
    return preview(result, limits, excluded)

def quick(db, s, args):
    """Read an existing search. This is never a new experimental session."""
    from .desktop_runtime import settings, read_json
    from .desktop_sessions import home
    from .incremental_store import file_hash
    if (s["phase"] not in ("idle", "done") or set(args) != {"op","limits","excluded","revision"}
            or type(args["revision"]) is not int or args["revision"] != s["revision"]):
        raise ValueError("Actualiza la sesión antes de abrir la lista rápida.")
    validate_filters(args["limits"])
    omit = args["excluded"]
    if not isinstance(omit,list) or len(omit)>384 or any(type(k) is not str or len(k)>64 for k in omit):
        raise ValueError("Omisiones inválidas")
    profile = Path(settings(db)["profile"]).resolve()
    base = home(db).resolve()
    files = sorted(base.glob("*/*/*/session/frozen.json"), key=lambda p:p.stat().st_mtime_ns, reverse=True)
    for path in files:
        if not path.resolve().is_relative_to(base):
            continue
        folder = path.parent
        end = read_json(folder/"session-end.json")
        if not end or not end.get("manifest_sha256"):
            continue
        if file_hash(path) != end["manifest_sha256"]:
            raise ValueError("El manifiesto guardado cambió.")
        manifest = read_json(path)
        if Path(manifest["profile_path"]).resolve() != profile:
            continue
        search = (folder.parent/"search.json").resolve()
        if not search.is_relative_to(base) or not search.is_file():
            continue
        report = checked(search, manifest["report_sha256"])
        if not report.get("passed"):
            continue
        previous = {e["queue"]["family"] for e in manifest["entries"]}
        if not set(omit) <= {r["family"] for r in report["rows"]}:
            raise ValueError("La lista guardada cambió. Abre la lista de nuevo.")
        pool = dict(rows=[r for r in report["rows"] if r["family"] not in previous])
        return dict(phase="quick", items=[], revision=s["revision"], busy=False, error="", stage="",
                    asOf=manifest["frozen_at"][:10], **preview(pool,args["limits"],omit))
    raise ValueError("No hay una búsqueda R33 cerrada para este perfil. Genera una sesión primero.")
