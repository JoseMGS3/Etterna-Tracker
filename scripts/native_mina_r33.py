"""One local job per process. Keep R32 evidence and default scoring untouched."""
import contextlib
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from types import SimpleNamespace
import uuid

from tracker.desktop_runtime import REPO, atomic_json, bundle_root, exclusive, now, read_json, settings
from tracker.desktop_sessions import directory, lock, save, state, validate
from tracker.incremental_store import file_hash

DATA = REPO / "pruebasgpt"
# Relative defaults for the existing research installation. No paths from the webview.
INPUTS = {
    "r25-report": "mina-v25-temporal-20261211-012437.json",
    "r25-cache": "mina-v25-features-20261211-012437.json",
    "r28-report": "mina-v28-local-20261211-132051.json",
    "r29-report": "mina-v29-supported-20261211-134434.json",
    "r30-report": "mina-v30-results-20261211-192446.json",
    "r30-folder": "mina-v30-prospective",
    "r31-report": "mina-v31-results-20261212-153756.json",
    "r31-folder": "mina-v31-prospective",
    "analyzer": "leoblack-build-20261211-020643",
}
INPUTS["recommendations"] = "mina-v23-allocation-20261210-112541.json"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def ensure_closed():
    # Check the standard Windows executable without launching or closing the game.
    if os.name == "nt":
        tasklist = Path(os.environ["SystemRoot"]) / "System32/tasklist.exe"
        rows = subprocess.check_output([str(tasklist), "/FI", "IMAGENAME eq Etterna.exe",
                                        "/FO", "CSV", "/NH"], timeout=10)
        require(b'"etterna.exe",' not in rows.lower(), "Cierra Etterna y espera a que guarde el perfil.")


def inputs():
    from .native_mina_generalization_r32 import R28_CACHE_SHA
    overrides = read_json(DATA / "r33-inputs.json", {})
    require(isinstance(overrides, dict) and not (overrides.keys() - (INPUTS.keys() | {"local-cache"})),
            "Revisa las claves de r33-inputs.json")
    paths = {key: (DATA / name).resolve() for key, name in {**INPUTS, **overrides}.items()}
    for path in paths.values():
        require(path.is_relative_to(DATA.resolve()) and path.exists(), f"Falta un insumo local válido: {path.name}")
    if "local-cache" not in paths:
        paths["local-cache"] = next((p for p in DATA.rglob("*.gz") if p.is_file()
                                     and p.resolve().is_relative_to(DATA.resolve())
                                     and file_hash(p) == R28_CACHE_SHA), None)
    require(paths["local-cache"] and file_hash(paths["local-cache"]) == R28_CACHE_SHA,
            "No se encontró la caché original R28")
    return {k.replace("-", "_"): v for k, v in paths.items()}


def resolve(items, events, meta):
    """Preview saved scores and drafts. A played marker never fabricates a score."""
    outcomes = {e["index"]: e["status"] for e in events if e["action"] != "start"}
    for item in items:
        i = item["index"]
        source = meta[i]["source"]
        item["saved"] = source == "unique_saved_score"
        item["result"] = outcomes[i] if item["saved"] else item["mark"] if source == "unknown" else "conflict"
    return all(row["result"] not in ("pending", "played", "conflict") for row in items)


class Progress:
    """Keep native diagnostics off the JSON-lines channel."""
    def __init__(self, job):
        self.job = job
        self.line = ""

    def write(self, data):
        self.line += data
        while "\n" in self.line:
            line, self.line = self.line.split("\n", 1)
            if line.startswith(("Family geometry ", "Family backtest ", "R32B screen ", "R32B detailed ")):
                self.job.stage(line[:120])
        return len(data)

    def flush(self):
        pass


class Job:
    def __init__(self, db, s):
        self.db, self.s = db, s
        self.run = directory(db, s)

    def stage(self, message, **changes):
        save(self.db, self.s, stage=message, error="", **changes)

    def config(self):
        c = settings(self.db)
        root = Path(c["root"]).resolve(strict=True)
        profile = Path(c["profile"]).resolve(strict=True)
        require(profile.is_relative_to((root/"Save/LocalProfiles").resolve()), "Perfil fuera de Etterna")
        if self.s.get("profile"):
            require(str(profile) == self.s["profile"], "Vuelve a seleccionar el perfil original")
        return root, profile

    def capture(self, post=False):
        from . import native_mina_export as exp, native_mina_live_rating_probe as probe
        ensure_closed()
        root, profile = self.config()
        if post:
            self.check_end()
        else:
            self.stage("Verificando los insumos históricos")
            inputs()
            require((DATA/"mina-live-geometry/manifest.json").is_file(), "Falta mina-live-geometry")
        prefs = (root/"Save/Preferences.ini").read_text(encoding="utf-8-sig", errors="replace")
        require(re.search(r"(?im)^Theme=Rebirth\s*$", prefs), "Selecciona el tema Rebirth en Etterna")
        overlay = exp.overlay_path(root, "Rebirth", rating_only=True)
        require(b"local diagnostic = (function()" not in overlay.read_bytes(), "Ya hay un capturador instalado")
        before = file_hash(profile)
        self.stage("Actualizando el perfil local")
        subprocess.run([sys.executable, "-B", "-m", "tracker.desktop_runtime", "update",
                        "--db", str(self.db), "--trigger", "manual"], cwd=REPO, check=True)
        cap = self.run / uuid.uuid4().hex
        probe.prepare(self.db, cap)
        m = read_json(cap/"manifest.json")
        require(m["profile_sha256"] == before == file_hash(profile)
                and Path(m["profile_path"]).resolve() == profile and Path(m["root"]).resolve() == root,
                "El perfil cambió durante la captura")
        # Persist the recovery location before touching Rebirth.
        self.stage("Instalando capturador temporal", phase="post" if post else "capture",
                   profile=str(profile), cap=cap.name, manifest=file_hash(cap/"manifest.json"),
                   overlay_before=file_hash(overlay), source=before)
        ensure_closed()
        exp.install(cap, "Rebirth")
        self.stage("Abre Etterna y espera en la selección de canciones sin jugar")

    def capture_path(self):
        name = self.s["cap"]
        require(re.fullmatch("[a-f0-9]{32}", name), "Ruta de captura inválida")
        cap = self.run / name
        require(file_hash(cap/"manifest.json") == self.s["manifest"], "Manifiesto de captura modificado")
        return cap

    def restore(self):
        from . import native_mina_export as exp
        cap = self.capture_path()
        root = Path(read_json(cap/"manifest.json")["root"])
        overlay = exp.overlay_path(root, "Rebirth", rating_only=True)
        if file_hash(overlay) != self.s["overlay_before"]:
            install = read_json(cap/"install.json")
            require(install and Path(install["path"]).resolve() == overlay
                    and install["before"] == self.s["overlay_before"], "Revisa la copia de Rebirth")
            exp.restore(cap)
        require(file_hash(overlay) == self.s["overlay_before"], "No se pudo restaurar el tema")

    def verify_capture(self):
        from . import native_mina_live_rating_probe as probe
        cap = self.capture_path()
        root, profile = self.config()
        m = read_json(cap/"manifest.json")
        dest = root / m["destination"]
        self.stage("Esperando el rating en vivo")
        for _ in range(30):
            if dest.is_file() and dest.stat().st_size:
                digest = file_hash(dest)
                time.sleep(0.6)
                if file_hash(dest) == digest:
                    break
            time.sleep(1)
        else:
            raise ValueError("Falta la exportación. Abre selección de música y reintenta o restaura el tema.")
        self.restore()
        self.stage("Rebirth restaurado · validando los scores")
        result = probe.audit(cap)
        atomic_json(cap/"probe.json", result)
        require(result["passed"] and not any(result[k] for k in ("live_only", "saved_only", "changed_common"))
                and result["export_sha256"] == digest and file_hash(profile) == self.s["source"],
                "Perfil o inventario distinto. Repite la captura.")
        return cap

    def freeze(self, preview=False):
        from . import native_mina_geometry_revalidate as geo
        from . import native_mina_generalization_r32 as a, native_mina_generalization_r32b as b
        cap = self.verify_capture()
        work = cap / uuid.uuid4().hex
        work.mkdir()
        args = SimpleNamespace(db=self.db, rating_folder=cap, **inputs())
        for attempt in range(2):
            self.stage("Recuperando geometrías" if not attempt else "La caché cambió · revalidando una vez")
            recovery = geo.audit(self.db, DATA/"mina-live-geometry", recover_if_stale=True)
            atomic_json(work/f"geometry-{attempt}.json", recovery)
            require(recovery["passed"], "No se recuperó la geometría")
            try:
                self.stage("Validando la cohorte y las familias")
                prior = a.run(args)
                require(prior["passed"] and prior["rating"]["profile_sha256"] == self.s["source"]
                        and prior["rating"]["capture_manifest_sha256"] == self.s["manifest"],
                        "R32A no corresponde a esta captura")
                report = work/f"families-{attempt}.json"
                a.r30.dump(report, prior)
                # Only this isolated process references the fresh, verified R32A.
                b.R32A_SHA = file_hash(report)
                self.stage("Calculando la selección prospectiva")
                if preview:
                    args.preview_pool = []
                result, frozen = a.run(args, reuse=b.bound_json(report, b.R32A_SHA), search_fn=b.search)
                require(file_hash(report) == b.R32A_SHA, "R32A cambió durante la búsqueda")
                break
            except ValueError as exc:
                if attempt or not str(exc).startswith(("Historical cohort unavailable", "R32A grid or rating binding differs",
                                                        "Current geometry or DB changed")):
                    raise
        if preview:
            from tracker.desktop_session_filters import preview as summarize
            a.r30.dump(work/"candidates.json", result)
            require(result["passed"], "Búsqueda sin selección válida. Revisa candidates.json")
            summary = summarize(result, {}, [])
            require([q["chart_id"] for q in result["queue"]] == [x["chart"] for x in summary["picks"]],
                    "La vista previa difiere de la selección original")
            a.r30.dump(work/"draft.json", dict(manifest=frozen, pool=args.preview_pool))
            self.stage("Revisa la lista antes de iniciar", phase="preview", original=cap.name,
                       draft=work.name, pin=b.R32A_SHA, family_report=report.name,
                       candidates_sha=file_hash(work/"candidates.json"), draft_sha=file_hash(work/"draft.json"),
                       database_sha=file_hash(self.db), **summary)
            return
        self.seal(work, cap, report, b.R32A_SHA, result, frozen)

    def begin(self):
        from tracker import desktop_session_filters as filters
        from . import native_mina_generalization_r32b as b
        from . import native_mina_prospective_r30 as r30
        from .native_mina_export import write_new
        s = self.s
        cap = self.capture_path()
        draft = filters.source(self.db,s)
        require(draft.parent == cap and s["family_report"] in ("families-0.json","families-1.json"),
                "Vista previa inválida")
        _, profile = self.config()
        require(file_hash(profile) == s["source"] and file_hash(self.db) == s["database_sha"],
                "Cambió el perfil o la base. Archiva la vista y repite la captura.")
        # A previous worker may have committed the start before publishing the UI.
        if s.get("work") and (cap/s["work"]/"session/session-start.json").exists():
            self.start()
            return
        data = filters.checked(draft/"draft.json", s["draft_sha"])
        result = filters.checked(draft/"candidates.json", s["candidates_sha"])
        frozen = data["manifest"]
        require(result["passed"] and frozen["r32a_sha256"] == s["pin"] and
                frozen["rating"]["profile_sha256"] == s["source"], "Selección no verificada")
        summary = filters.preview(result, s["limits"], s["excluded"])
        require(summary["picks"] and summary["picks"] == s["picks"], "Actualiza la vista previa")
        q, _ = filters.select(result["rows"], s["limits"], s["excluded"])
        key = lambda x: (x["chart_id"], x["rate"])
        pool = {key(x):x for x in data["pool"]}
        rows = {key(x):x for x in result["rows"]}
        entries = []
        for i,c in enumerate(q,1):
            r, anchor = rows[key(c)], pool[key(c)]
            require(anchor["library_metadata"]["chart_key"] == c["chart_key"], "Mapa distinto")
            forecast = dict(r, gain=r["gains"][b.ARMS[c["strategy"]]])
            entries.append(dict({k:v for k,v in anchor.items() if k not in ("chart_id","rate")},
                                index=i, queue=c, forecast=forecast))
        selection = dict(mode="manual_preview_v1", limits=s["limits"], excluded=s["excluded"],
                         candidates_sha256=s["candidates_sha"], draft_sha256=s["draft_sha"])
        result.update(queue=q, selection=selection, original_queue=result["queue"])
        frozen.update(entries=entries, selection=selection, frozen_at=r30.now())
        work = cap/uuid.uuid4().hex
        work.mkdir()
        report = work/s["family_report"]
        write_new(report,(draft/report.name).read_bytes())
        require(file_hash(report) == s["pin"], "R32A modificado")
        self.seal(work, cap, report, s["pin"], result, frozen)

    def seal(self, work, cap, report, pin, result, frozen):
        from . import native_mina_prospective_r30 as r30
        from .native_mina_export import write_new
        r30.dump(work/"search.json", result)
        require(result["passed"], "Búsqueda sin selección válida. Revisa search.json")
        frozen["report_sha256"] = file_hash(work/"search.json")
        folder = work/"session"
        folder.mkdir()
        r30.dump(folder/"frozen.json", frozen)
        h = file_hash(folder/"frozen.json")
        write_new(folder/"frozen.sha256", h.encode("ascii"))
        self.stage("Validando el inicio", work=work.name, original=cap.name, pin=pin,
                   family_report=report.name, manifest_hash=h)
        self.start()

    def session(self):
        from . import native_mina_generalization_r32b as b
        require(all(re.fullmatch("[0-9a-f]{32}", self.s[k]) for k in ("original","work"))
                and self.s["family_report"] in ("families-0.json","families-1.json"), "Sesión inválida")
        work = self.run/self.s["original"]/self.s["work"]
        require(file_hash(work/self.s["family_report"]) == self.s["pin"], "R32A modificado")
        b.R32A_SHA = self.s["pin"]
        from . import native_mina_session_r32 as session
        folder = work/"session"
        m,h = session.load(folder)
        require(h == self.s["manifest_hash"] and m["profile_path"] == self.s["profile"]
                and m["report_sha256"] == file_hash(work/"search.json"), "La selección cambió")
        return session,folder,m,h

    def start(self):
        session,folder,m,h = self.session()
        self.config()
        if not (folder/"session-start.json").exists():
            session.start_record(folder,m,h)
        start,_ = session.session_start(folder,m,h)
        items = []
        for e in m["entries"]:
            q = e["queue"]
            items.append(dict(index=e["index"], title=q["title"], rate=q["rate"],
                              msd=q.get("msd"), point=q.get("point"),
                              pack=e["library_metadata"].get("pack"), difficulty=e["library_metadata"].get("difficulty"),
                              mark="pending", saved=False, result="pending"))
        self.stage("Sesión iniciada", phase="active", items=items, started=start["time"],
                   before=m["rating"]["live"]["Overall"])

    def review(self, finish):
        if finish:
            ensure_closed()
        session,folder,m,h = self.session()
        _,profile = self.config()
        if (folder/"session-end.json").exists():
            self.check_end()
            self.stage("Sesión cerrada", phase="closed")
            return
        start,sh = session.session_start(folder,m,h)
        token = file_hash(profile)
        new = session.inventory(m)
        end = session.r30.now()
        events,meta = session.resolve_entries(m,new,start["time"],end,{})
        items = self.s["items"]
        require([x["index"] for x in items] == [e["index"] for e in m["entries"]], "Lista de mapas alterada")
        complete = resolve(items, events, meta)
        matched = {k for v in meta.values() for k in v["matching_score_keys"]}
        extra = len(new) - len(matched)
        require(file_hash(profile) == token, "Etterna está guardando. Vuelve a comprobar.")
        self.stage("Scores comprobados", extra=extra)
        if not finish:
            return
        require(complete, "Faltan resultados. Revisa los pendientes y los conflictos antes de cerrar.")
        require(not extra, "Hay scores ajenos a la selección. Revisa los rates o archiva la sesión.")
        notes = session.annotations(folder,m,h,start,sh)
        for item in items:
            i = item["index"]
            if i in notes:
                require(notes[i][0]["status"] == item["result"] and not item["saved"], "Anotación previa incompatible")
            elif not item["saved"]:
                session.record(SimpleNamespace(cmd="note", folder=folder, index=i, status=item["mark"],
                                               note="R33 · " + item["marked_at"]))
        require(file_hash(profile) == token, "El inventario cambió durante el cierre")
        notes = session.annotations(folder, m, h, start, sh)
        # Seal the exact inventory we reviewed, without a second read during commit.
        session.r30.dump(folder/"session-end.json", {
            "manifest_sha256": h, "start_sha256": sh, "time": session.r30.now(),
            "notes_sha256": {str(i): v[1] for i, v in notes.items()},
            "new_scores": session.snapshot(new),
        })
        self.check_end()
        self.stage("Sesión cerrada", phase="closed")

    def check_end(self):
        session,folder,m,h = self.session()
        session.session_evidence(folder,m,h)

    def audit(self):
        cap = self.verify_capture()
        session,folder,_,_ = self.session()
        self.stage("Comprobando replays y ganancia")
        result = session.audit(SimpleNamespace(folder=folder, db=self.db, rating_folder=cap,
                            original_rating_folder=self.run/self.s["original"], ledger=self.run/"ledger"))
        manifest = read_json(folder/"frozen.json")
        if "selection" in manifest:
            result["selection"] = manifest["selection"]
        atomic_json(cap/"result.json", result)
        require(result["passed"], "La auditoría no pasó")
        self.stage("Auditoría completada", phase="done", gain=result["rating"]["whole_session_delta"]["Overall"],
                   verified=result["verified_completed_n"], report=str(cap/"result.json"))

    def execute(self, op):
        if op == "restore":
            self.restore()
            self.stage("Rebirth restaurado",phase="closed" if self.s["phase"]=="post" else "warmup")
        elif op in ("capture","post"):
            self.capture(op=="post")
        elif op == "preview":
            self.freeze(preview=True)
        elif op == "begin":
            self.begin()
        elif op == "freeze":
            if self.s.get("work") and (self.run/self.s["original"]/self.s["work"]/"session/session-start.json").exists():
                self.start()
            else:
                self.freeze()
        elif op in ("scan","finish"):
            self.review(op=="finish")
        elif op == "audit":
            self.audit()


def main(db, op, revision):
    require(not bundle_root(), "R33 requiere la versión de desarrollo")
    with exclusive(lock(db)):
        s = state(db)
        validate(s, {"op":op,"revision":revision})
        job = Job(db,s)
        try:
            with contextlib.redirect_stdout(Progress(job)):
                job.execute(op)
        except Exception as exc:
            save(db, s, error=(str(exc) or type(exc).__name__)[:480], stage="Operación detenida")
            raise


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]))
