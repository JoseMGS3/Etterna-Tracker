"""Clone a validated desktop publication into a separate experimental workspace."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile

from tracker.desktop_api import load, readonly
from tracker.desktop_runtime import baseline, config_path, exclusive, published, update_lock
from tracker.incremental_store import file_hash


def copy_db(source, target):
    with closing(sqlite3.connect(source.resolve(strict=True).as_uri()+"?mode=ro", uri=True)) as src:
        with closing(sqlite3.connect(target)) as dst:
            src.backup(dst)


def recover(source, destination):
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if destination.exists() or destination.is_relative_to(source) or source.is_relative_to(destination):
        raise ValueError("Destination must be a new, separate directory")
    db = source/"desktop-ui.db"
    if not db.is_file():
        raise ValueError("Source desktop DB not found")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with exclusive(update_lock(db)):
        c = json.loads(config_path(db).read_text(encoding="utf-8"))
        pub = published(db)
        if not pub or not pub.get("profile_sha256"):
            raise ValueError("Source has no validated publication")
        report_path = Path(c["last_report"]).resolve(strict=True)
        report_hash = file_hash(report_path)
        report = load(report_path)
        if report.get("incremental", {}).get("profile_sha256") != pub["profile_sha256"]:
            raise ValueError("Source report differs from published profile")
        b = baseline(report)
        if b != c.get("baseline"):
            raise ValueError("Source settings baseline differs from report")
        engine = Path(c["engine"]).resolve(strict=True)
        if not b.get("engine_sha256") or file_hash(engine) != b["engine_sha256"]:
            raise ValueError("Dan engine differs from validated source publication")
        with readonly(db, check=True) as conn:
            rc, ln = conn.execute("SELECT COUNT(rc), COUNT(ln) FROM plays").fetchone()
        if not rc:
            raise ValueError("Source has no RC credit; do not clone this publication")
        inputs = {k: Path(c[k]).resolve(strict=True) for k in ("index", "state")}
        if len({db.resolve(), *inputs.values()}) != 3:
            raise ValueError("Source databases must be separate")
        stage = Path(tempfile.mkdtemp(prefix=".dan-recovery-", dir=destination.parent))
        try:
            copy_db(db, stage/"desktop-ui.db")
            for k, filename in (("index", "inventory.db"), ("state", "state.db")):
                copy_db(inputs[k], stage/filename)
                c[k] = str(destination/filename)
            filename = "seed-report"+report_path.suffix
            shutil.copyfile(report_path, stage/filename)
            if file_hash(stage/filename) != report_hash or file_hash(engine) != b["engine_sha256"]:
                raise ValueError("Validated inputs changed during recovery")
            c.update(engine=str(engine), seed_report=str(destination/filename),
                     last_report=str(destination/filename), auto_update=False,
                     update_on_startup=False)
            (stage/"desktop-settings.json").write_text(json.dumps(c, ensure_ascii=True, indent=2),
                                                       encoding="utf-8")
            if published(stage/"desktop-ui.db") != pub:
                raise ValueError("Copied publication differs from source")
            if destination.exists():
                raise ValueError("Destination already exists")
            stage.rename(destination)
        finally:
            if stage.exists():
                shutil.rmtree(stage)
    return {"database": str(destination/"desktop-ui.db"), "rc_credit": rc, "ln_credit": ln,
            "engine": str(engine), "auto_update": False}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--destination", type=Path, required=True)
    a = p.parse_args()
    try:
        print(json.dumps(recover(a.source, a.destination), indent=2))
    except (OSError, ValueError, KeyError, RuntimeError, sqlite3.Error) as exc:
        p.exit(1, f"Recovery stopped: {exc}\n")


if __name__ == "__main__":
    main()
