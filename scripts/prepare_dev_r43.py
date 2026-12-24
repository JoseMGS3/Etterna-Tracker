"""Detach the recovered development workspace from the preview Dan worker."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from uuid import uuid4

from tracker.bundled_runtime import bundle_root, reference_tree, reference_bytes, REFERENCE_FILES
from tracker.dan import DanEngine
from tracker.desktop_api import load, readonly
from tracker.desktop_runtime import (PATH_FIELDS, atomic_json, baseline, blockers,
    config_path, exclusive, published, update_lock)
from tracker.incremental_store import file_hash

REPO = Path(__file__).resolve().parents[1]


def probe(engine):
    notes = [(i % 4, i * 120, None) for i in range(800)]
    with DanEngine(engine) as worker:
        verdict = worker.estimate(("synthetic", None, [(0, 125)], notes), 8., 1.)
    tile = verdict.get("tile_base") or {}
    chart = tile.get("classification") or {}
    if (tile.get("policy") != "upstream_lean_base_v1" or chart.get("keyCount") != 4
            or not isinstance(chart.get("patterns"), list)
            or not isinstance(chart.get("clusters"), list)
            or not isinstance((chart.get("jackDemand") or {}).get("detected"), bool)
            or not (tile.get("length_seconds") or 0) > 0):
        raise ValueError("Dan worker lacks verified 4K tile evidence")


def pin_worker(repo, folder, source, sha):
    target = folder/"dan-workers"/sha/"etterna-dan-engine.exe"
    if not target.resolve().is_relative_to(folder):
        raise ValueError("Worker directory outside development workspace")
    if not target.exists():
        local = repo/"dan-engine"/"target"/"release"/target.name
        candidate = local if local.is_file() and file_hash(local) == sha else source
        if file_hash(candidate) != sha:
            raise ValueError("No Dan worker matches the validated report")
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            staged = Path(tmp)/target.name
            shutil.copy2(candidate, staged)
            if file_hash(staged) != sha:
                raise ValueError("Dan worker changed during copy")
            staged.rename(target)
    if file_hash(target) != sha:
        raise ValueError("Pinned Dan worker differs from validated report")
    probe(target)
    return target


def prepare(folder, repo=REPO):
    folder = folder.resolve(strict=True)
    if bundle_root() or folder.name != "dev-r40-recovered":
        raise ValueError("Only the recovered development workspace is supported")
    db = folder/"desktop-ui.db"
    path = config_path(db)
    if any(p.resolve(strict=True).parent != folder for p in (db, path)):
        raise ValueError("Unexpected workspace link")
    with exclusive(update_lock(db)):
        raw = path.read_bytes()
        c = json.loads(raw)
        pub = published(db)
        report = load(Path(c["last_report"]))
        dep = report["incremental"]["dependencies"]
        b = baseline(report)
        if (not pub or not pub.get("profile_sha256") or
                pub["profile_sha256"] != report["incremental"]["profile_sha256"]
                or b != c.get("baseline")):
            raise ValueError("Report, database and settings must match")
        with readonly(db, check=True) as conn:
            scores, rc, ln = conn.execute("SELECT COUNT(*), COUNT(rc), COUNT(ln) FROM plays").fetchone()
        if not rc:
            raise ValueError("Missing RC credit in recovered database")
        upstream = (repo/"reference-mania-hub").resolve(strict=True)
        if not upstream.is_relative_to(repo.resolve()) or reference_tree(upstream) != dep.get("upstream"):
            raise ValueError("Development Mania Hub tree differs from validated report")
        for name in REFERENCE_FILES:
            if not reference_bytes(upstream, name):
                raise ValueError("Missing reference file " + name)
        sha = b["engine_sha256"]
        if not isinstance(sha, str) or len(sha) != 64 or set(sha)-set("0123456789abcdef"):
            raise ValueError("Missing validated engine SHA256")
        worker = pin_worker(repo, folder, Path(c["engine"]), sha)
        proposed = dict(c, engine=str(worker), upstream=str(upstream))
        problems = blockers(proposed, db, strict=True)
        if problems:
            raise ValueError(" / ".join(problems))
        if path.read_bytes() != raw or published(db) != pub:
            raise ValueError("Workspace changed during preparation")
        paths = [proposed[k] for k in (*PATH_FIELDS, "last_report") if proposed.get(k)]
        paths.extend(proposed.get("source_dirs", []))
        remaining = [p for p in paths if "etterna-tracker-r34" in str(Path(p).resolve()).lower()]
        backup = None
        if proposed != c:
            backup = folder/("desktop-settings.before-r43-"+uuid4().hex+".json")
            with backup.open("xb") as out:
                out.write(raw)
            atomic_json(path, proposed)
    return dict(database=str(db), scores=scores, rc_credit=rc, ln_credit=ln,
                engine=str(worker), upstream=str(upstream), tile_verified=True,
                backup=str(backup) if backup else None, remaining_r34_paths=remaining)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--abrir", action="store_true")
    args = parser.parse_args()
    data = Path(os.environ.get("LOCALAPPDATA") or Path.home()/".local"/"share")
    try:
        result = prepare(data/"Etterna-Tracker"/"dev-r40-recovered")
    except (OSError, RuntimeError, KeyError, TypeError, ValueError, sqlite3.Error, subprocess.SubprocessError) as exc:
        parser.exit(1, f"R43 stopped: {exc}\n")
    print(json.dumps(result, indent=2), flush=True)
    if args.abrir:
        return subprocess.call([sys.executable, str(REPO/"scripts/desktop_dev.py"),
                                "--experimental", "--db", result["database"]], cwd=REPO)


if __name__ == "__main__":
    raise SystemExit(main())
