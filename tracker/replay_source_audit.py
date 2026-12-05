"""Read-only per-source replay trials for unresolved source ambiguities.

A passing forced-source trial is not historical identity. Never update
profile, native cache, or player credit. Compare exact judge requests,
not just equal rounded accuracies. Use the ordinary production pilot.
"""
import argparse
import hashlib
import itertools
import json
from collections import defaultdict
from pathlib import Path

from .replay_rice_pilot import pilot, import_profile
from .dan import DanEngine, default_dan_engine
from .replay_judge import ReplayJudge


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True,
        separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()).hexdigest()


class RecordingJudge:
    def __init__(self, judge):
        self.raw = judge
        self.requests = []

    def judge(self, request):
        response = self.raw.judge(request)
        self.requests.append(canonical_hash(request))
        return response


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--etterna", type=Path, required=True)
    p.add_argument("--profile", type=Path, required=True)
    p.add_argument("--upstream", type=Path, required=True)
    p.add_argument("--engine", type=Path, default=default_dan_engine())
    p.add_argument("--node", default="node")
    p.add_argument("--report", type=Path, required=True)
    p.add_argument("--exclude-chart-key", action="append", default=[])
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    root, profile, upstream, baseline, output = (
        getattr(args, k).resolve() for k in
        ("etterna", "profile", "upstream", "report", "output"))
    if (output.exists() or output.is_relative_to(root)
            or output.is_relative_to(upstream)
            or output in (profile, baseline, args.engine.resolve())):
        p.error("Use a new output outside the installations and input files")
    original = json.loads(baseline.read_text(encoding="utf-8"))
    targets = {sk: s for sk, s in original["scores"].items()
               if s.get("status") == "pending"
               and s.get("reason", "").startswith("ambiguous chart source")
               and s["chart_key"] not in args.exclude_chart_key}
    report = import_profile(root, profile, None, state=None, replay_candidates=True)
    plays_by_key = defaultdict(list)
    found = set()
    for play in report["scores"]:
        ck, sk = play["chart_key"], play["score_key"]
        if sk in targets:
            if ck != targets[sk]["chart_key"] or play["rate"] != targets[sk]["rate"]:
                p.error("Profile score identity differs from baseline")
            found.add(sk)
        plays_by_key[ck].append(play)
    if found != set(targets):
        p.error("Baseline target scores missing from profile")
    audits = {}
    with DanEngine(args.engine.resolve()) as engine, ReplayJudge(upstream,args.node) as judge:
        for ck in sorted({s["chart_key"] for s in targets.values()}):
            plays = plays_by_key[ck]
            selected = {p["score_key"] for p in plays if p["score_key"] in targets}
            candidates = {}
            for c in report.get("replay_candidates",{}).get(ck,[]):
                ident = (c["file_sha256"],c["chart_index"])
                candidates.setdefault(ident,c)
            trials = []
            for (sha,index),c in candidates.items():
                from .chart_variant import variant_key
                source = {"variant_key":variant_key(sha,index),
                          "file_sha256":sha,"chart_index":index,"path":str(c["path"]),
                          "format":c.get("format"),"original_od":c.get("original_od")}
                if hashlib.sha256(Path(c["path"]).read_bytes()).hexdigest()!=sha:
                    raise ValueError("Source changed since import")
                rec = RecordingJudge(judge)
                isolated = {"scores":plays,"charts":{},
                            "replay_candidates":{ck:[c]},
                            "chart_issues":report.get("chart_issues",{})}
                outcome = pilot(isolated,root,engine,rec,full=True,selected_keys=selected)
                scores = outcome["scores"]
                passed = [r for r in scores.values() if r["status"] in
                          ("simulated","diagnostic_simulated")]
                if len(passed)!=len(rec.requests):
                    raise ValueError("Unexpected judge request accounting")
                for r,h in zip(passed,rec.requests):
                    r["judge_request_sha256"]=h
                trials.append(dict(source,scores=scores))
                print(ck,sha[:8],index,len(passed),"/",len(selected),flush=True)
            comparisons = {}
            for sk in sorted(selected):
                passing = [(i,t["scores"][sk]) for i,t in enumerate(trials)
                           if t["scores"][sk]["status"]=="simulated"]
                pairs=[]
                for (i,a),(j,b) in itertools.combinations(passing,2):
                    fields=("od","chart_category","raw_dan","note_count","source_holds",
                            "source_mines","source_rolls","source_lift_rows")
                    pairs.append({"candidate_indices":[i,j],
                                  "request_equal":a["judge_request_sha256"]==b["judge_request_sha256"],
                                  "simulation_equal":a["simulation"]==b["simulation"],
                                  "different_fields":{f:[a.get(f),b.get(f)] for f in fields
                                                      if a.get(f)!=b.get(f)}})
                comparisons[sk]={"passing_indices":[i for i,_ in passing],"pairs":pairs,
                    "statuses":[{"status":t["scores"][sk]["status"],
                                 "reason":t["scores"][sk].get("reason")}
                                for t in trials]}
            audits[ck]={"candidates":trials,"comparisons":comparisons}
    with output.open("x",encoding="utf-8") as f:
        json.dump({"schema":"replay-source-trials-v1","diagnostic_only":True,
                   "baseline_sha256":hashlib.sha256(baseline.read_bytes()).hexdigest(),
                   "target_count":len(targets),"audits":audits},f,indent=2,
                  ensure_ascii=True,allow_nan=False)
    return 0


if __name__=="__main__":
    raise SystemExit(main())
