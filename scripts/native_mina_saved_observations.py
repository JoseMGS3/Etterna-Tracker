"""Read-only saved-score observations and baseline discrepancy diagnostics.

Deliberately does not use execution coverage or authorize any Expected Gain
calculation. Raw recorded accuracy is not execution-validated accuracy.
"""
import argparse
from collections import Counter,defaultdict
import json
import math
from pathlib import Path
from tracker.desktop_api import readonly,cache_metadata,native_summary
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_insights import timestamp
from tracker.incremental_store import file_hash
from . import native_mina_library as lib
from .native_mina_desktop_gain import (metadata,read_baseline_scores,validate_published_inventory,
    reconstruct,installed_token,BASELINE_TOLERANCE)
from .native_mina_rating import rate_key,selection_variants
from .native_mina_prepared_rating import PreparedGain
from .native_mina_export import f32,write_new

def reconstruction(xml,installed):
    rows,ties=reconstruct(xml,installed)
    variants=selection_variants(rows)
    prepared=PreparedGain(rows,variants)
    return rows,variants,prepared.before,ties

def diagnostics(xml,prior,installed,saved,old):
    out={"saved":saved,"original_reconstructed":old,"tolerance":BASELINE_TOLERANCE,
         "baseline_verified":False}
    try:
        rows,variants,current,ties=reconstruction(xml,installed)
        errors={k:current[k]-saved[k] for k in saved}
        out.update(reconstructed=current,errors=errors,max_abs_error=max(map(abs,errors.values())),
                   baseline_verified=all(abs(v)<=BASELINE_TOLERANCE for v in errors.values()),
                   selection_variants=len(variants),equivalent_pb_ties=ties)
        previous,pv,replayed,_=reconstruction([s for s in xml if s.score_key in prior],installed)
        old_errors={k:replayed[k]-old[k] for k in old}
        out.update(prior_subset_reconstructed=replayed,prior_subset_errors=old_errors,
                   prior_subset_matches=all(abs(v)<=BASELINE_TOLERANCE for v in old_errors.values()))
        def pbs(rs):return {(s["chart_key"],rate_key(s["rate"])):s for s in rs if s["pb"]}
        before=pbs(previous);after=pbs(rows)
        out["changed_pb_slots"]=[{"chart_key":k[0],"rate_key":k[1],"before":before.get(k),"after":after.get(k)}
            for k in sorted(before.keys()|after.keys()) if before.get(k)!=after.get(k)]
        def selected(vs):
            return {s["score_key"] for v in vs for group in v.values() for s in group}
        a,b=selected(pv),selected(variants)
        out["selected_union_added"]=sorted(b-a);out["selected_union_removed"]=sorted(a-b)
    except (ValueError,KeyError,TypeError,ArithmeticError,NotImplementedError) as e:
        out["reconstruction_diagnostic_error"]=str(e)
    return out

def audit(dbpath,report_path,sha256,after):
    db_before=file_hash(dbpath);before=file_hash(report_path)
    if before!=sha256.lower():raise ValueError("Original allocation report SHA-256 differs")
    report=json.loads(report_path.read_text(encoding="utf-8"))
    if report.get("kind")!="native527_allocation_audit_v1" or report.get("passed") is not True:
        raise ValueError("Successful original allocation report required")
    ev=report["evidence"];prior=set(ev["prior_score_keys"])
    if len(prior)!=len(ev["prior_score_keys"]):raise ValueError("Duplicate prior score keys")
    cutoff=timestamp(after)
    if cutoff is None or cutoff<=timestamp(ev["history_cutoff"]):raise ValueError("Invalid local cutoff")
    forecasts=defaultdict(dict)
    for name,case in report["cases"].items():
        for r in case["rows"]:
            k=(r["chart_key"],rate_key(r["rate"]))
            if name in forecasts[k]:raise ValueError("Duplicate forecast cell")
            forecasts[k][name]=r
    with exclusive(update_lock(dbpath)),readonly(dbpath,check=True) as db:
        db.execute("BEGIN")
        config,root,engine,sha=lib.config_root(dbpath);token=installed_token(root)
        if sha!=ev["engine_sha256"]:raise ValueError("Engine changed")
        profile=metadata(db,"profile");path=Path(profile.get("native_profile") or "").resolve(strict=True)
        if path!=Path(config["profile"]).resolve(strict=True) or not path.is_relative_to((root/"Save/LocalProfiles").resolve()):
            raise ValueError("Published profile differs from selected installation")
        current_hash=file_hash(path)
        if current_hash!=profile.get("profile_sha256"):raise ValueError("Saved profile changed; Reload")
        if current_hash==ev["profile_sha256"]:raise ValueError("Profile unchanged")
        xml,recovery=read_baseline_scores(path);installed=set(cache_metadata(root))
        validate_published_inventory(db,xml,installed,profile,config)
        keys={s.score_key for s in xml}
        if len(keys)!=len(xml) or not prior<=keys:raise ValueError("Prior score inventory differs")
        saved=native_summary(path)["ratings"]
        if saved!=profile.get("ratings"):raise ValueError("Published rating differs from saved rating")
        if set(saved)!=set(ev["baseline"]) or any(type(v) not in (int,float) or not math.isfinite(v) for v in saved.values()):
            raise ValueError("Invalid saved rating axes")
        links=dict(db.execute("SELECT score_key,chart_id FROM play_charts"))
        diag=diagnostics(xml,prior,installed,saved,ev["baseline"])
        rows=[];counts=Counter()
        for s in xml:
            if s.score_key in prior:continue
            when=timestamp(s.date_time)
            if when is None:counts["unknown_timestamp"]+=1;continue
            if when<=cutoff:counts["before_cutoff"]+=1;continue
            counts["new_saved_after_cutoff"]+=1
            models=forecasts.get((s.chart_key,rate_key(s.rate)),{})
            cid=links.get(s.score_key)
            row={"score_key":s.score_key,"chart_key":s.chart_key,"chart_id":cid,
                 "date_time":s.date_time,"title":s.song,"pack":s.pack,"rate":s.rate,
                 "wife_score":s.wife_score,"ssr_norm_percent":s.ssr_norm_percent,
                 "stored_ssrs":s.stored_ssrs,"grade":s.grade,"calc_version":s.calc_version,
                 "valid":s.valid,"no_cc":s.no_chord_cohesion,"judge_scale":s.judge_scale,
                 "recommended_cell":bool(models),"recommended_by":sorted(models),
                 "matches":[],"execution_validated":False}
            for name,e in models.items():
                match=cid==e["chart_id"]
                row["matches"].append({"model":name,"title":e["title"],"pack":e["pack"],
                    "rate":e["rate"],"chart_id_matches":match,"target":e["target"],"msds":e["msds"],
                    "raw_actual_minus_prediction_pp":100*(f32(s.ssr_norm_percent)-e["target"])
                        if match and s.ssr_norm_percent is not None and 0<=s.ssr_norm_percent<=1 else None})
            counts["recommended_cell" if models else "other_cell"]+=1
            rows.append(row)
        rows.sort(key=lambda r:(r["date_time"],r["score_key"]))
        if (file_hash(path)!=current_hash or installed_token(root)!=token or file_hash(report_path)!=before
            or file_hash(dbpath)!=db_before):raise ValueError("Evidence changed")
    return {"kind":"native527_saved_observations_v1","passed":True,"production_rating_changed":False,
            "execution_validated":False,"original_report_sha256":before,"old_profile_sha256":ev["profile_sha256"],
            "current_profile_sha256":current_hash,"after_local":after,"counts":dict(counts),
            "diagnostics":diag,"rows":rows,
            "notes":"Read-only raw saved scores, not eligible prospective results. No replay coverage, geometry proof, calibrated attempt inference or native marginal gain. Baseline reconstruction is diagnostic only; a mismatch never authorizes gain. Prior subset uses current saved data for old identities, not a preserved old XML snapshot. New scores outside prior installed inventory may have existed before the supplied cutoff if local clock changed."}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("db","report","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--report-sha256",required=True);p.add_argument("--after",required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:r=audit(a.db,a.report,a.report_sha256,a.after)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,NotImplementedError) as e:r={"kind":"native527_saved_observations_v1","passed":False,"reason":str(e)}
    write_new(a.output,json.dumps(r,indent=2,allow_nan=False).encode())
    print("Saved observations:",r["passed"],"scores:",len(r.get("rows",[])),flush=True)
    return 0 if r["passed"] else 1
if __name__=="__main__":raise SystemExit(main())
