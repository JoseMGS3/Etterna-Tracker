"""Development-only R33 coordinator. The webview can send decisions, never paths."""
from pathlib import Path
import re
import subprocess
import sys
import uuid

from .desktop_runtime import REPO, atomic_json, bundle_root, exclusive, hidden_flags, now, read_json

ALLOWED = {
    "idle": {"warmup"},
    "warmup": {"capture", "cancel"},
    "capture": {"freeze", "restore", "preview"},
    "preview": {"filter", "replace", "reset", "begin", "archive"},
    "active": {"mark", "scan", "finish", "archive"},
    "closed": {"post", "archive"},
    "post": {"audit", "restore"},
    "done": {"warmup"},
}
MARKS = {"played", "not_started", "abandoned", "failed", "pending"}


def home(db):
    return Path(db).parent / "r33"


def lock(db):
    return home(db) / "operation.lock"


def running(db):
    if not lock(db).exists():
        return False
    try:
        with exclusive(lock(db)):
            return False
    except RuntimeError:
        return True


def state(db):
    s = read_json(home(db) / "current.json", {
        "phase": "idle", "revision": 0, "items": [], "error": "", "stage": ""
    })
    # Older R33 panels stored only titles and rates. Recover display values
    # from the original snapshot, never a prediction using today's profile.
    try:
        if s["phase"] == "preview" and any("point" not in p for p in s["picks"]):
            from .desktop_session_filters import checked, source, preview
            report = checked(source(db,s)/"candidates.json", s["candidates_sha"])
            fresh = preview(report, s["limits"], s["excluded"])["picks"]
            if [dict(p, point=None) for p in fresh] == [dict(p, point=None) for p in s["picks"]]:
                s["picks"] = fresh
        if s["phase"] in ("active","closed","post","done") and any(
                "point" not in item or "msd" not in item for item in s["items"]):
            from .desktop_session_filters import checked
            if all(re.fullmatch("[a-f0-9]{32}",s[k]) for k in ("original","work")):
                path = directory(db,s)/s["original"]/s["work"]/"session/frozen.json"
                entries = checked(path, s["manifest_hash"])["entries"]
                by_index = {entry["index"]:entry["queue"] for entry in entries}
                for item in s["items"]:
                    q = by_index.get(item["index"])
                    if q and (q["title"],q["rate"]) == (item["title"],item["rate"]):
                        item.update(msd=q.get("msd"),point=q.get("point"))
    except (OSError, KeyError, TypeError, ValueError):
        # Display-only fallback. Start and audit still perform their own checks.
        pass
    return s


def save(db, s, **changes):
    s.update(changes)
    s["revision"] += 1
    atomic_json(home(db) / "current.json", s)


def directory(db, s):
    if not re.fullmatch("[a-f0-9]{32}", s["id"]):
        raise ValueError("Identificador de sesión inválido")
    return home(db) / s["id"]


def validate(s, args):
    op = args.get("op")
    if not isinstance(op, str) or op not in ALLOWED[s["phase"]]:
        raise ValueError("Acción incompatible con la fase actual")
    required = {"op", "revision"}
    if op == "filter":
        from .desktop_session_filters import validate_filters
        required.add("limits")
        validate_filters(args.get("limits"))
    if op == "replace":
        required.add("index")
        if type(args.get("index")) is not int or not 1 <= args["index"] <= len(s["picks"]):
            raise ValueError("Mapa inválido")
    if op == "begin" and not s["picks"]:
        raise ValueError("Sin mapas. Ajusta los filtros.")
    if op == "mark":
        required.update(("index", "result"))
        i = args.get("index")
        if (type(i) is not int or not 1 <= i <= len(s["items"]) or
                not isinstance(args.get("result"), str) or args["result"] not in MARKS):
            raise ValueError("Mapa o resultado inválido")
    if set(args) != required or type(args["revision"]) is not int or args["revision"] != s["revision"]:
        raise ValueError("La sesión cambió. Actualiza la vista.")
    return op


def dispatch(controller, args):
    if bundle_root():
        raise ValueError("R33 requiere la versión de desarrollo")
    db = controller.db
    if not args:
        busy = controller.busy()
        s = state(db)
        child = controller.session_child
        if not busy and child and child.poll() and not s.get("error"):
            s = dict(s, error="El proceso se interrumpió. Reintenta la operación o restaura el tema.")
        return dict(s, busy=busy)
    if controller.busy():
        raise ValueError("Hay otra operación en curso")
    with exclusive(lock(db)):
        s = state(db)
        if args.get("op") == "quick":
            from .desktop_session_filters import quick
            return quick(db, s, args)
        op = validate(s, args)
        controller.session_child = None
        if op == "warmup":
            s = dict(phase="warmup", revision=s["revision"], id=uuid.uuid4().hex,
                     items=[], error="", stage="", warmup=now())
            directory(db, s).mkdir()
            save(db, s)
        elif op in ("cancel", "archive"):
            # Preserve the snapshot, even if deliberately left unfinished.
            atomic_json(directory(db, s) / "archived.json", dict(s, archived=now()))
            s = dict(phase="idle", revision=s["revision"], items=[], stage="", error="")
            save(db, s)
        elif op in ("filter", "replace", "reset"):
            from .desktop_session_filters import change
            save(db, s, **change(db, s, args), stage="", error="")
        elif op == "mark":
            item = s["items"][args["index"] - 1]
            if item.get("saved"):
                raise ValueError("Ya tiene un score guardado")
            if item["result"] == "conflict":
                raise ValueError("Revisa los scores en conflicto")
            item.update(mark=args["result"], result=args["result"], marked_at=now())
            save(db, s, error="", stage="")
        else:
            save(db, s, stage="Preparando…", error="")
            revision = s["revision"]
    if op in ("capture", "freeze", "preview", "begin", "scan", "finish", "post", "audit", "restore"):
        # Controller.guard serializes dispatch until this handle is installed.
        controller.session_child = subprocess.Popen(
            [sys.executable, "-B", "-u", "-m", "scripts.native_mina_r33",
             str(db.resolve()), op, str(revision)], cwd=REPO,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            **hidden_flags())
        return dict(s, busy=True)
    return dict(s, busy=False)
