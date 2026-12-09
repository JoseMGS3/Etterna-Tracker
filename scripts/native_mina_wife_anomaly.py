"""Investigate Wife3 denominator discrepancies without repairing scores."""
import argparse
import json
from pathlib import Path
from tracker.desktop_api import readonly,cache_metadata
from tracker.desktop_runtime import exclusive,update_lock
from tracker.profile import read_profile
from tracker.desktop_judgments import native_summary,parse_v2
from tracker.replay_evidence import safe_path,read_text,judgment_evidence,normalized_wife,input_offsets
from tracker.incremental_store import file_hash
from tracker.charts import build_index,normalize
from tracker.chart_variant import variant_key
from tracker.replay_geometry import full_geometry
from tracker.replay_rice_pilot import geometry_modifiers
from .native_mina_library import config_root
from .native_mina_desktop_gain import prepare_baseline,installed_token
from .native_mina_export import write_new

def geometry_candidates(root,score,play,events):
    from collections import Counter
    observed={(e[2],e[0]) for e in events if e[3]<=5}
    out=[]
    for entry in build_index(root).get(score.chart_key,[]):
        path=Path(entry.path)
        item={"source":str(path)}
        try:
            path=path.resolve(strict=True)
            if not path.is_relative_to(root/"Songs"):raise ValueError("Source outside Songs")
            before=file_hash(path)
            chart=normalize(entry)
            if chart["file_sha256"]!=before:raise ValueError("Source changed")
            key=variant_key(before,chart["chart_index"])
            geometry=full_geometry(chart)
            heads=set(geometry.anchors)
            # osu end lifts are possible, not proof the historical preference
            # was enabled. Report both counts without choosing by fit.
            with_lifts=heads|set(geometry.lifts)
            item.update(variant_key=key,published_variant_match=key==play.get("variant_key"),
                source_sha256=before,chart_index=chart["chart_index"],heads=len(heads),
                heads_with_lifts=len(with_lifts),holds=len(geometry.holds),rolls=len(geometry.rolls),
                lifts=len(geometry.lifts),mines=len(geometry.mines),
                replay_heads_not_in_current_heads=len(observed-heads),
                current_heads_not_in_replay=len(heads-observed),
                replay_heads_not_in_current_heads_with_lifts=len(observed-with_lifts),
                current_heads_with_lifts_not_in_replay=len(with_lifts-observed),
                coordinate_comparison_scope="untransformed_current_source_only")
            if file_hash(path)!=before:raise ValueError("Source changed")
        except (OSError,ValueError,KeyError,TypeError,ArithmeticError,NotImplementedError) as exc:
            item={"source":str(path),"reason":str(exc)[:300]}
        out.append(item)
    return out

def audit(dbpath,key):
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=config_root(dbpath);token=installed_token(root)
        saved,_,proof,path,token=prepare_baseline(db,root,config,native=cache_metadata(root),inventory_token=token)
        matching=[s for s in saved if s["score_key"]==key]
        if len(matching)!=1:raise ValueError("Score not in validated baseline")
        baseline=matching[0];scores,issues=read_profile(path)
        score=next(s for s in scores if s.score_key==key)
        p=db.execute("SELECT payload FROM plays WHERE score_key=?",(key,)).fetchone()
        if not p:raise ValueError("Score missing from publication")
        play=json.loads(p[0]);native=native_summary(score)
        if (score.chart_key!=baseline["chart_key"] or score.chart_key!=play["chart_key"]
            or score.wife_version!=3 or score.date_time!=play["date_time"]):raise ValueError("Score identity differs")
        rp=safe_path(root,"ReplaysV2",key);before=file_hash(rp);raw=read_text(rp)
        events,_,drops,mines=parse_v2(raw)
        ident={"score_key":key,"chart_key":score.chart_key,"rate":score.rate}
        evidence=judgment_evidence(root,ident,raw,native,drops,mines)
        if evidence["judgments"]!="exact_totals":raise ValueError("Exact judgment totals required for anomaly audit")
        expected=native["normalized"] if evidence["comparison"]["reference"]=="TNSNormalized" else native["counts"]
        w=normalized_wife(raw,sum(expected),native["let_go"]+native["hold_missed"],native["mines"],baseline["goal"],0.)
        numerator=w["reconstructed_j4"]*2*w["head_count"]
        inferred=numerator/(2*baseline["goal"]) if baseline["goal"]>0 else None
        sources=geometry_candidates(root,score,play,events)
        for c in sources:
            if "heads" in c:
                c["accuracy_if_current_heads"]=numerator/(2*c["heads"]) if c["heads"] else None
                c["accuracy_if_current_heads_with_lifts"]=numerator/(2*c["heads_with_lifts"]) if c["heads_with_lifts"] else None
        peers=[]
        for s in scores:
            if s.chart_key!=score.chart_key:continue
            n=native_summary(s);counts=n["normalized"]
            peers.append({"score_key":s.score_key,"rate":s.rate,"date_time":s.date_time,
                          "normalized_heads":sum(counts) if all(x is not None for x in counts) else None,
                          "ssr_norm_percent":s.ssr_norm_percent,"modifiers":s.modifiers,"grade":s.grade})
        header=input_offsets(root,ident)
        if file_hash(rp)!=before or file_hash(path)!=proof["profile_sha256"] or installed_token(root)!=token:
            raise ValueError("Replay, profile or inventory changed")
    return {"kind":"native527_wife_anomaly_v1","passed":True,"production_rating_changed":False,
            "profile_sha256":proof["profile_sha256"],"score":score.to_dict(),"published_title":play.get("title"),
            "published_variant":play.get("variant_key"),"geometry_modifiers":str(geometry_modifiers(score.modifiers)),
            "judgment_evidence":evidence,"replay_sha256":before,"input_offsets":header,"wife3":w,
            "inferred_denominator_heads":inferred,"inferred_nearest_integer_heads":round(inferred) if inferred is not None else None,
            "current_source_candidates":sources,"same_chart_saved_scores":peers,
            "notes":"Current source counts and inferred denominator are diagnostic only; no proof of historical transformed NoteData or native pmax. Never repair SSRNormPercent automatically."}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True);p.add_argument("--score-key",required=True);p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a.db,a.score_key)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError,StopIteration) as exc:
        r={"kind":"native527_wife_anomaly_v1","passed":False,"reason":str(exc),"production_rating_changed":False}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print(json.dumps(r,indent=2,allow_nan=False))
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
