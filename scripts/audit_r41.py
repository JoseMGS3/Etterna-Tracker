"""Read-only diagnostic replay of affected local scores without publishing an update."""
import argparse
import json
import os
from pathlib import Path

from tracker.__main__ import replay_paths
from tracker.charts import build_index, resolve_chart
from tracker.dan import DanEngine
from tracker.desktop_api import readonly
from tracker.desktop_runtime import settings, published
from tracker.incremental_store import file_hash
from tracker.profile import read_profile
from tracker.replay_judge import ReplayJudge
from tracker.replay_r41 import INPUT, DROP
from tracker.replay_rice_pilot import pilot


def targets(db):
    selected={}
    with readonly(db,check=True) as conn:
        for key,status,payload in conn.execute("SELECT score_key,status,payload FROM plays"):
            p=json.loads(payload)
            ln=((p.get("dan_audit") or {}).get("rejections") or {}).get("ln") or ""
            if ((status=="pending" and p.get("reason") in (INPUT,DROP))
                    or ln=="verified LN section analysis unavailable"
                    or ln.startswith("LN section analysis") or ln=="LN section note share below 30 percent" or p.get("r41_diagnostic")):
                selected[key]=(p["chart_key"],p["rate"])
    return selected


def run(db):
    c=settings(db)
    root=Path(c["root"]).resolve()
    if not published(db) or file_hash(Path(c["engine"])) != c["baseline"]["engine_sha256"]:
        raise ValueError("Use a published snapshot with its validated Dan engine")
    keys=targets(db)
    if not keys:
        print("No affected scores in this publication.")
        return
    scores,_=read_profile(Path(c["profile"]))
    index=build_index(root)
    report={"scores":[],"charts":{},"replay_candidates":{}}
    for score in scores:
        key,ck=score.score_key,score.chart_key
        if key not in keys or keys[key]!=(ck,score.rate):
            continue
        status,chart,_=resolve_chart(index,ck,candidate_sink=report["replay_candidates"])
        if chart is not None:
            report["charts"][ck]=chart
        report["scores"].append(dict(score.to_dict(),chart_status=status,
            replay_paths=replay_paths(root,key)))
    missing=set(keys)-{p["score_key"] for p in report["scores"]}
    for key in sorted(missing):
        print(key,"absent or changed in current profile")
    if not report["scores"]:
        return
    with DanEngine(c["engine"]) as engine, ReplayJudge(c["upstream"]) as judge:
        result=pilot(report,root,engine,judge,full=True)
        from scripts.r41_evidence import inspect_ln_cut
        plays={p["score_key"]:p for p in report["scores"]}
        for key,item in result["scores"].items():
            chart=report["charts"].get(plays[key]["chart_key"])
            hybrid=item.get("hybrid_side_evidence") or {}
            try:
                if chart and hybrid.get("ln_window_audit") and hybrid.get("unavailable_sides",{}).get("ln")=="LN section analysis: no upstream LN table rating":
                    item["ln_cut_diagnostic"]=inspect_ln_cut(chart,engine,hybrid["reference_od"],hybrid["ln_window_audit"])
            except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,EOFError) as exc:
                item["extra_diagnostic_unavailable"]=str(exc)
    for key,item in result["scores"].items():
        hybrid=item.get("hybrid_side_evidence") or {}
        row={k:item[k] for k in ("song","status","reason","r41_failure",
             "r41_original_reason","hybrid_side_unavailable","recorded_diagnostic",
             "ln_cut_diagnostic","extra_diagnostic_unavailable","recorded_diagnostic_unavailable") if k in item}
        row.update(score_key=key)
        if hybrid:
            row.update(ln_windows=hybrid.get("ln_window_audit"),rejections=hybrid["unavailable_sides"])
        if item.get("r41_diagnostic"):
            row.update(diagnostic_only=True,credit_eligible=False)
        print(json.dumps(row,ensure_ascii=True))
    print("Checked",len(result["scores"]),"scores. No ratings or publications changed.")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,default=Path(os.environ.get("LOCALAPPDATA",Path.home()))/
                   "Etterna-Tracker"/"dev-r40-recovered"/"desktop-ui.db")
    run(p.parse_args().db.resolve(strict=True))
