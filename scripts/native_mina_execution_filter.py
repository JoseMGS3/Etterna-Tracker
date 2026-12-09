"""Revalidate specific incomplete-execution exclusions against the current installation."""
import json
from tracker.profile import read_profile
from tracker.desktop_judgments import native_summary,parse_v2
from tracker.replay_evidence import safe_path,read_text,judgment_evidence,normalized_wife,f32
from tracker.replay_execution import inspect_execution
from tracker.charts import build_index
from tracker.incremental_store import file_hash

def exclusions(db,root,profile,profile_sha,scores,coverage):
    digest=file_hash(coverage);r=json.loads(coverage.read_text(encoding="utf-8"))
    if (r.get("kind")!="native527_offset_coverage_v3" or r.get("passed") is not True
        or r.get("profile_sha256")!=profile_sha or r.get("execution_policy")!="discrepant_wife3_current_source_only"
        or r.get("sampled")!=r.get("eligible")):raise ValueError("Full current execution coverage required")
    by_key={s["score_key"]:s for s in scores}
    eligible={k for k,s in by_key.items() if s["valid"] and not s["failed"] and s["no_cc"] and s["calc_version"]==527}
    keys=[x["score_key"] for x in r["rows"]]
    if len(keys)!=len(set(keys)) or set(keys)!=eligible:raise ValueError("Execution coverage inventory differs")
    suspects=[x for x in r["rows"] if x.get("execution",{}).get("exclude_experimental_training") is True]
    out={}
    if suspects:
        xml={s.score_key:s for s in read_profile(profile)[0]};index=build_index(root)
        for row in suspects:
            key=row["score_key"];s=by_key[key];score=xml[key]
            payload=db.execute("SELECT payload FROM plays WHERE score_key=?",(key,)).fetchone()
            if payload is None:raise ValueError("Missing execution score")
            play=json.loads(payload[0])
            if (score.chart_key!=s["chart_key"] or f32(score.rate)!=f32(s["rate"]) or score.date_time!=play.get("date_time")
                or score.chart_key!=row["chart_key"] or f32(row["rate"])!=f32(s["rate"]) or f32(row["accuracy"])!=f32(s["goal"])):
                raise ValueError("Execution score identity differs")
            path=safe_path(root,"ReplaysV2",key);before=file_hash(path)
            if before!=row["replay_sha256"]:raise ValueError("Execution replay differs")
            raw=read_text(path);events,_,drops,mines=parse_v2(raw);native=native_summary(score)
            proof=judgment_evidence(root,s,raw,native,drops,mines)
            if proof["judgments"]!="exact_totals" or native["wife_version"]!=3:raise ValueError("Exact execution evidence required")
            expected=native["normalized"] if proof["comparison"]["reference"]=="TNSNormalized" else native["counts"]
            wife=normalized_wife(raw,sum(expected),native["let_go"]+native["hold_missed"],native["mines"],s["goal"],0.)
            check=inspect_execution(root,play,events,wife,index=index)
            if (check.get("exclude_experimental_training") is not True or check!=row["execution"]
                or file_hash(path)!=before):raise ValueError("Execution evidence changed")
            out[key]=check
    if file_hash(profile)!=profile_sha or file_hash(coverage)!=digest:raise ValueError("Profile or execution coverage changed")
    return out,digest
