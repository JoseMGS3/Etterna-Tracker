"""Summarize Mixed chart Dan evidence in the local published desktop database."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sqlite3
from contextlib import closing
from tracker.desktop_presentation import mixed_rejection


def audit(db_path, limit=10):
    path = Path(db_path).resolve(strict=True)
    totals, reasons, rates = Counter(), Counter(), Counter()
    examples = []
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        for (payload,) in db.execute("SELECT payload FROM plays"):
            data = json.loads(payload)
            rejected = (data.get("dan_audit") or {}).get("rejections") or {}
            known = data.get("category") == "hybrid"
            identifiable = data.get("mixed_evidence") is True or mixed_rejection(rejected)
            if not known and not identifiable:
                continue
            totals["mixed_scores"] += 1
            if not known:
                totals["inferred_from_hybrid_rejection"] += 1
            rc, ln = data.get("rc"), data.get("ln")
            outcome = "both" if rc is not None and ln is not None else "rc_only" if rc is not None else "ln_only" if ln is not None else "neither"
            totals[outcome] += 1
            rates[f'{data.get("rate", "?")}x / {outcome}'] += 1
            for side, reason in rejected.items():
                reasons[f"{side}: {reason}"] += 1
            if outcome != "both" and len(examples) < limit:
                examples.append({k: data.get(k) for k in ("title","rate","category","rc","ln","od","variant_key","status","dan_sides","selected_sides")} | {"rejections": rejected})
    return {"counts": dict(totals), "by_rate":dict(rates),
            "rejections":dict(reasons.most_common()),"examples":examples,
            "note":"Existing publications may not identify every rejected Hybrid score. No ratings or files were modified."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--examples", type=int, default=10)
    args = parser.parse_args()
    if args.examples < 0:
        parser.error("examples must be nonnegative")
    print(json.dumps(audit(args.db, args.examples), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
