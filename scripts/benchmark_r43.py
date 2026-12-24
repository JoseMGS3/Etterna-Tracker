"""Guided R43B benchmark of the recovered development publication."""
import argparse
from collections import Counter
import csv
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

from scripts.validate_r42 import SCORE_FIELDS, read_plays
from tracker.desktop_api import load
from tracker.desktop_runtime import atomic_json, exclusive, settings, status_path
from tracker.incremental_store import file_hash

REPO = Path(__file__).resolve().parents[1]
SCENARIOS = (
    ("T01", "Actualizacion inicial", "Cierra Etterna-Tracker. Guarda el perfil de Etterna."),
    ("T02", "Sin cambios", "No juegues ni modifiques el perfil."),
    ("T03", "Repeticion sin cambios", "Mantén el perfil intacto."),
    ("T04", "Chart conocido, mismo rate", "Juega UNA vez un chart ya registrado, al mismo rate. Guarda el perfil."),
    ("T05", "Chart conocido, rate nuevo", "Juega UNA vez un chart ya registrado a un rate que nunca hayas jugado en ese chart. Guarda el perfil."),
    ("T06", "Chart nuevo", "Juega UNA vez un chart sin scores anteriores. Guarda el perfil."),
    ("T07", "Cinco charts diferentes", "Juega cinco charts distintos, una vez cada uno, y guarda el perfil."),
    ("T08", "Reinicio de la aplicacion", "Abre Dev con tu comando habitual, espera a que aparezcan tus stats y cierrala. No actualices ni juegues."),
    ("T09", "Sin cambios final", "No juegues ni modifiques el perfil."),
)
NO_CHANGE = {"T02", "T03", "T08", "T09"}
FIELDS = (*SCORE_FIELDS, "status", "display_simulations", "variant_key",
          "geometry_policy", "geometry_transform", "cached_osu_source_rows")
RATINGS = ("ratings", "calculated_ratings", "final_ratings")
CSV_FIELDS = ("id", "name", "state", "scenario_valid", "elapsed_seconds",
              "total_seconds", "import_seconds", "pilot_seconds", "desktop_seconds",
              "added", "removed", "changed", "scores_reused", "scores_to_evaluate",
              "groups_reused", "groups_dirty", "individual_keys_computed", "groups_promoted",
              "deferred_groups_reused", "deferred_scores_reused", "fast_path", "regression")


def snapshot(db):
    profile, rows = read_plays(db)
    return profile, rows


def compare(ident, before, after):
    old, a = before
    new, b = after
    added = set(b) - set(a)
    removed = set(a) - set(b)
    existing = {(p["chart_key"], p["rate"]) for p in a.values()}
    charts = {c for c, _ in existing}
    new_pairs = [(b[k]["chart_key"], b[k]["rate"]) for k in added]
    old_rate = sum(pair in existing for pair in new_pairs)
    new_rate = sum(c in charts and (c, r) not in existing for c, r in new_pairs)
    fresh = sum(c not in charts for c, _ in new_pairs)
    fields = Counter()
    for k in set(a) & set(b):
        fields.update(name for name in FIELDS if a[k].get(name) != b[k].get(name))
    rating_changes = [k for k in RATINGS if old.get(k) != new.get(k)]
    same_profile = bool(old.get("profile_sha256")) and old["profile_sha256"] == new.get("profile_sha256")
    unchanged = not added and not removed and same_profile
    if ident in NO_CHANGE:
        valid = unchanged
    elif ident == "T04":
        valid = len(added) == old_rate == 1 and not removed
    elif ident == "T05":
        valid = len(added) == new_rate == 1 and not removed
    elif ident == "T06":
        valid = len(added) == fresh == 1 and not removed
    elif ident == "T07":
        valid = len(added) == len({c for c, _ in new_pairs}) == 5 and not removed
    else:
        valid = True
    return {"scenario_valid": valid, "same_profile": same_profile,
            "added": len(added), "removed": len(removed),
            "new_scores_same_rate": old_rate, "new_scores_new_rate": new_rate,
            "new_scores_new_chart": fresh, "distinct_new_charts": len({c for c, _ in new_pairs}),
            "changed_existing_fields": dict(fields), "changed_rating_fields": rating_changes,
            "regression": bool(fields or rating_changes) if unchanged else None,
            "ratings_before": {k: old.get(k) for k in RATINGS},
            "ratings_after": {k: new.get(k) for k in RATINGS}}


def numeric_metrics(values):
    # Exclude paths, logs and identifiers from the shareable report.
    return {k: (numeric_metrics(v) if isinstance(v, dict) else v)
            for k, v in values.items()
            if isinstance(v, dict) or type(v) in (int, float, bool)}


def fingerprint(db):
    c = settings(db)
    return {"workspace": hashlib.sha256(str(db).encode()).hexdigest(),
            "engine_sha256": file_hash(Path(c["engine"])),
            "config": {k: c.get(k) for k in ("workers", "fast_metadata", "cpu_limit", "process_priority")},
            "python": sys.version.split()[0],
            "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()}


def run_update(db, *, full=False, no_unchanged=False):
    c = settings(db)
    previous_report = c.get("last_report")
    before = snapshot(db)
    start = time.perf_counter()
    env = dict(os.environ, ETTERNA_TRACKER_EXPERIMENTAL="1", PYTHONIOENCODING="utf-8")
    command=[sys.executable, "-m", "tracker.desktop_runtime", "update",
             "--db", str(db), "--trigger", "manual"]
    if full:command.append("--full")
    if no_unchanged:command.append("--no-unchanged")
    with subprocess.Popen(command, env=env, cwd=REPO) as process:
        last = None
        while process.poll() is None:
            try:
                status = json.loads(status_path(db).read_text(encoding="utf-8"))
                progress = (status.get("stage"), status.get("done"), status.get("total"))
                if status.get("state") == "running" and progress != last:
                    print("  " + str(progress[0]) + (f" {progress[1]}/{progress[2]}" if progress[1] is not None else ""), flush=True)
                    last = progress
            except (OSError, ValueError):
                pass
            time.sleep(.3)
    elapsed = round(time.perf_counter()-start, 3)
    if process.returncode:
        raise RuntimeError(f"Update failed (exit {process.returncode}). Check desktop-update.json.")
    status = json.loads(status_path(db).read_text(encoding="utf-8"))
    path = settings(db).get("last_report")
    after = snapshot(db)
    unchanged=status.get("fast_path")=="unchanged_inputs"
    if (status.get("state") != "success" or not path
            or status.get("publication") != after[0].get("profile_sha256")
            or (unchanged and (full or no_unchanged or path!=previous_report or before!=after))
            or (not unchanged and path==previous_report)):
        raise ValueError("No matching publication; another update may have interfered")
    report = load(Path(path))
    inc = report.get("incremental", {})
    if inc.get("profile_sha256") != status["publication"]:
        raise ValueError("Update report does not match publication")
    timing = numeric_metrics(status.get("timings") or {})
    # No-op must not report the previous run's backend work.
    perf = {} if unchanged else numeric_metrics(report.get("performance") or {})
    delta = numeric_metrics((status if unchanged else inc).get("delta") or {})
    live_matches=file_hash(Path(c["profile"])) == status["publication"]
    if unchanged and not live_matches:raise ValueError("Profile changed during no-op benchmark")
    return before, after, {"elapsed_seconds": elapsed, "timings": timing,
                          "performance": perf, "delta": delta,
                          "fast_path":status.get("fast_path","full"),
                          "quick_reason":status.get("quick_reason"),
                          "unchanged_seal_reason":(status.get("timings") or {}).get("unchanged_seal_reason"),
                          "unchanged_scope":status.get("unchanged_scope"),
                          "policy": {k: v for k,v in inc.items() if k.endswith("_enabled")},
                          "snapshot_matches_live": live_matches,
                          "warning_present": bool(status.get("warning"))}


def flattened(row):
    values = {**row.get("performance", {}), **row.get("timings", {}), **row}
    values["changed"] = row.get("delta", {}).get("changed")
    return {k: values.get(k) for k in CSV_FIELDS}


def save(folder, state):
    # The JSON is authoritative and is written before derived formats.
    atomic_json(folder/"r43_benchmark.json", state)
    rows = [flattened(r) for r in state["results"]]
    with (folder/"r43_benchmark.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    warm = [r["total_seconds"] for r in rows if r["id"] in NO_CHANGE
            and (not state.get("quick") or r.get("fast_path")=="unchanged_inputs")
            and r["state"] == "completed" and r["scenario_valid"] and
            r["regression"] is False and isinstance(r["total_seconds"], (float, int))]
    lines = ["# R43B benchmark", "", f"Completed scenarios: {sum(r['state']=='completed' for r in rows)}/{4 if state.get('quick') else 9}",
             "", "| Test | Status | Scenario valid | Seconds | Reused | Evaluated | Regression |",
             "|---|---|---|---:|---:|---:|---|"]
    for r in rows:
        lines.append("| " + " | ".join(str(r[k]) if r[k] is not None else "—" for k in
                     ("id", "state", "scenario_valid", "total_seconds", "scores_reused",
                      "scores_to_evaluate", "regression")) + " |")
    if warm:
        lines += ["", f"Median unchanged-profile update: {statistics.median(warm):.3f} s"]
    lines += ["", "T01 bypasses R44 unchanged/deferred reuse, but is not a cold cache." if state.get("quick") else
              "T01 is a reference run, not a forced cold cache or a pre-R43 measurement.",
              "T08 measures the update after a manual app restart, not startup duration.",
              "Regression checks compare published score fields and ratings when the profile is identical.",
              "Scenario mismatch, interrupted updates and skipped tests remain visible."]
    (folder/"r43_benchmark.md").write_text("\n".join(lines)+"\n", encoding="utf-8")


def benchmark(db, folder, *, quick=False):
    folder.mkdir(parents=True, exist_ok=True)
    with exclusive(folder/"benchmark.lock"):
        path = folder/"r43_benchmark.json"
        info = fingerprint(db)
        state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {
            "schema": "r43-benchmark-v1", "environment": info, "quick":quick, "results": []}
        if state["schema"] != "r43-benchmark-v1" or state["environment"] != info or bool(state.get("quick"))!=quick:
            raise ValueError("Environment changed. Use --out for a new benchmark.")
        if state.get("in_progress"):
            state["results"].append({**state.pop("in_progress"), "state":"interrupted"})
        save(folder,state)
        for ident, name, instructions in ((*SCENARIOS[:3],SCENARIOS[-1]) if quick else SCENARIOS):
            if any(r["id"] == ident and r["state"] in ("completed", "skipped") for r in state["results"]):
                continue
            print(f"\n[{ident}/{'R44' if quick else '09'}] {name}\n{instructions}\nCierra Tracker antes de continuar.", flush=True)
            answer = "" if quick else input("ENTER = medir | s = omitir | q = pausar: ").strip().lower()
            while answer not in ("", "s", "q"):
                answer = input("ENTER, s o q: ").strip().lower()
            if answer == "q":
                break
            entry = {"id":ident,"name":name}
            if answer == "s":
                state["results"].append({**entry,"state":"skipped"})
                save(folder,state)
                continue
            state["in_progress"] = entry
            save(folder,state)
            try:
                # Detect publication changes between benchmark steps (e.g. automatic updates).
                previous = state.get("last_publication")
                if quick and ident=="T01":before, after, metrics = run_update(db,full=True)
                elif quick and ident in ("T02","T03"):before, after, metrics = run_update(db,no_unchanged=True)
                else:before, after, metrics = run_update(db)
                comparison = compare(ident, before, after)
                intervened = previous is not None and previous != before[0].get("published_at")
                comparison["intervening_publication"] = intervened
                if intervened or not metrics["snapshot_matches_live"]:
                    comparison["scenario_valid"] = False
                state["last_publication"] = after[0].get("published_at")
                row = {**entry, **metrics, **comparison, "state":"completed"}
            except (OSError, RuntimeError, ValueError, KeyError) as e:
                # Error details can contain local paths, so keep them on the console.
                print("Prueba detenida:", e)
                state["results"].append({**entry,"state":"failed","error_type":type(e).__name__})
                state.pop("in_progress")
                save(folder,state)
                break
            state["results"].append(row)
            state.pop("in_progress")
            save(folder,state)
            print(f"Guardado. {row['elapsed_seconds']} s | escenario valido: {row['scenario_valid']} | regresion: {row['regression']}")
        print("\nInforme:", path, flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    data = Path(os.environ.get("LOCALAPPDATA") or Path.home()/".local"/"share")/"Etterna-Tracker"
    p.add_argument("--out", type=Path, help="New folder for another benchmark")
    p.add_argument("--quick", action="store_true", help="Four automatic updates without playing; baseline, two incremental and one unchanged check")
    a = p.parse_args()
    db = (data/"dev-r40-recovered"/"desktop-ui.db").resolve()
    if not db.is_file() or os.environ.get("ETTERNA_TRACKER_BUNDLE"):
        p.error("Recovered dev database required")
    os.environ["ETTERNA_TRACKER_EXPERIMENTAL"] = "1"
    folder = (a.out or db.parent/("r44-benchmark" if a.quick else "r43-benchmark")).resolve()
    if folder == db.parent or folder in db.parents:
        p.error("Choose a separate output folder")
    try:
        benchmark(db, folder,quick=a.quick)
    except (KeyboardInterrupt, EOFError):
        print("\nPausado. Ejecuta el mismo comando para continuar.")
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as e:
        p.exit(1, f"Benchmark stopped: {e}\n")


if __name__ == "__main__":
    main()
