"""Read-only desktop API over a separately published SQLite read model."""
import argparse
from collections import defaultdict
from contextlib import closing, contextmanager
import json
import math
from pathlib import Path
import sqlite3
import sys
import time
import zipfile
from .charts import resolve_path
from .incremental_store import canonical_path, file_hash
from .profile import read_profile, _load_xml, number
from .player_dan import aggregate, select_trial, validate_trial, side_targets, accuracy_for, tiles_for, label
from .profile_view import read_view, compose
from .ssr import SKILLSETS
from .desktop_presentation import activity, avatar_data, grade_for, j4_accuracy, rejection_details, mixed_rejection
from .desktop_insights import insights, judgment_counts
from .desktop_progression import dan_history, native_history
from .desktop_clears import clears_view
from .desktop_contributions import contribution_inputs, contributions
from .desktop_charts import LIBRARY_SCHEMA, LibraryResolver, library_rows, library_query, history_query, chart_id, artwork
from .desktop_judgments import native_summary as native_judgment_summary, detail as judgment_detail
from .desktop_publish import publish

APP=0x45545549
VERSION=1
SCHEMA="""
CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE plays(
 score_key TEXT PRIMARY KEY, chart_key TEXT NOT NULL, title TEXT NOT NULL,
 artist TEXT, charter TEXT, difficulty TEXT, pack TEXT, date_time TEXT,
 rate REAL NOT NULL, wife REAL, msd REAL, ssr REAL, dominant TEXT,
 rc REAL, ln REAL, dan REAL, has_rc INTEGER NOT NULL, has_ln INTEGER NOT NULL,
 status TEXT NOT NULL, unrated INTEGER NOT NULL, search TEXT NOT NULL,
 payload TEXT NOT NULL
);
CREATE INDEX date_idx ON plays(date_time DESC,score_key);
CREATE INDEX msd_idx ON plays(msd DESC,score_key);
CREATE INDEX ssr_idx ON plays(ssr DESC,score_key);
CREATE INDEX wife_idx ON plays(wife DESC,score_key);
CREATE INDEX dan_idx ON plays(dan DESC,score_key);
CREATE INDEX rc_idx ON plays(has_rc,rc DESC,score_key);
CREATE INDEX ln_idx ON plays(has_ln,ln DESC,score_key);
CREATE INDEX dominant_idx ON plays(dominant,date_time DESC,score_key);
CREATE INDEX unrated_idx ON plays(unrated,date_time DESC,score_key);
CREATE TABLE skill_scores(skill TEXT NOT NULL,score_key TEXT NOT NULL REFERENCES plays(score_key),
 ssr REAL NOT NULL,PRIMARY KEY(skill,score_key));
CREATE INDEX skill_ssr_idx ON skill_scores(skill,ssr DESC,score_key);
"""
def dumps(v):
    return json.dumps(v,ensure_ascii=True,allow_nan=False,separators=(",",":"))

def finite(v):
    return v if type(v) in (int,float) and math.isfinite(v) else None

def parse_msd_grid(serialized):
    """Validate the native cache's fourteen eight-axis rows once."""
    try:
        rows=[[float(x) for x in row.split(",")] for row in serialized.split(":")]
        if len(rows)!=14 or any(len(row)!=8 or any(finite(x) is None or x<0 for x in row) for row in rows):
            return None
        return rows
    except (AttributeError,ValueError,TypeError,IndexError):
        return None

def msd_from_grid(rows,rate):
    """Same native Steps::GetMSD display policy, without repeated parsing."""
    try:
        if rows is None or not math.isfinite(rate) or rate<=0:return None
        if rate>2:result=[x*(1+(rate-2)*.5) for x in rows[-1]]
        elif rate<.7:result=[max(x*(1-(.7-rate)),0) for x in rows[0]]
        else:
            pos=round(rate*10-7,10);i=int(pos);f=pos-i
            result=rows[i] if not f else [a+(b-a)*f for a,b in zip(rows[i],rows[i+1])]
        return dict(zip(SKILLSETS,result))
    except (AttributeError,ValueError,TypeError,IndexError):return None

def msd_at_rate(serialized,rate):
    """Native Steps::GetMSD from 14 cached rows (0.7–2.0), display only."""
    return msd_from_grid(parse_msd_grid(serialized),rate)

@contextmanager
def readonly(path,check=False):
    with closing(sqlite3.connect(Path(path).resolve(strict=True).as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        if check and (db.execute("PRAGMA application_id").fetchone()[0],db.execute("PRAGMA user_version").fetchone()[0])!=(APP,VERSION):
            raise ValueError("Not a supported desktop read model")
        yield db

def cache_metadata(root):
    groups=defaultdict(list)
    with readonly(root/"Cache/cache.db") as db:
        db.text_factory=lambda b:b.decode("utf-8",errors="replace")
        for row in db.execute("""SELECT st.CHARTKEY AS key,st.STEPFILENAME AS path,
            st.CHARTNAME AS name,st.DESCRIPTION AS description,st.STEPSTYPE AS mode,
            st.CREDIT AS charter,st.MSD AS msd,s.CREDIT AS song_credit,s.TITLE AS title,s.ARTIST AS artist
            FROM steps st JOIN songs s ON s.ID=st.SONGID WHERE st.STEPSTYPE='dance-single'"""):
            groups[row["key"]].append(dict(row))
    return groups

def metadata_for(root,native,trial,hashes,*,resolver=None,paths=None):
    resolver=resolver if resolver is not None else LibraryResolver(root)
    paths={} if paths is None else paths
    sha=trial.get("file_sha256")
    if not sha:return None
    matches=[]; identities=set()
    for row in native.get(trial["chart_key"],[]):
        try:
            filename=row["path"]
            if filename not in paths:paths[filename]=canonical_path(resolve_path(root,filename))
            p=paths[filename]
            if not p.is_relative_to(root/"Songs"):continue
            if p not in hashes:hashes[p]=file_hash(p)
            if hashes[p]!=sha:continue
            if any(trial.get(k) and str(trial[k]).strip().casefold()!=str(row.get(n) or "").strip().casefold()
                   for k,n in (("chart_name","name"),("description","description"))):continue
            matches.append({k:row[k] for k in ("title","artist","charter","song_credit","msd","name","description")})
            identity=resolver.identity(row)
            if identity:identities.add(identity[0])
        except (OSError,ValueError):continue
    if not matches or not all(x==matches[0] for x in matches):return None
    return dict(matches[0],library_id=next(iter(identities)) if len(identities)==1 else None)

def load(path):
    path=Path(path)
    if path.suffix.lower()==".zip":
        with zipfile.ZipFile(path) as z:
            name="profile-fast.json"
            if z.namelist().count(name)!=1 or z.getinfo(name).file_size>512*1024*1024:
                raise ValueError("Expected a Phase 5J ZIP containing profile-fast.json")
            return json.loads(z.read(name))
    return json.loads(path.read_text(encoding="utf-8"))

def native_summary(profile):
    general=_load_xml(profile,[]).find("GeneralData")
    if general is None:return {"name":"Local player","ratings":{s:None for s in SKILLSETS}}
    ratings={s:number(general.findtext("PlayerSkillsets/"+s)) for s in SKILLSETS}
    overall=number(general.findtext("PlayerRating"))
    if overall is not None:ratings["Overall"]=overall
    return {"name":general.findtext("DisplayName") or general.findtext("LastUsedHighScoreName") or "Local player","ratings":ratings}

def display_simulations(trial, side_counts, *, verified, diagnostics=None):
    """Presentation-only full simulations; never feed these into Dan credit,
    side eligibility, insights, or ranking queries."""
    out={}
    def note(reason):
        if diagnostics is not None and reason not in diagnostics:diagnostics.append(reason)
    status=trial.get("status")
    if verified and status=="simulated":
        for side,counts in side_counts.items():
            out[side]={"counts":counts,"od":trial["od"],"scope":"verified"}
    if status not in ("simulated","diagnostic_simulated"):
        return out
    if not verified and status!="diagnostic_simulated" and trial.get("credit_eligible") is not False:
        note("Full replay failed publication validation")
        return out
    sim=trial.get("simulation")
    cat=trial.get("chart_category")
    side="rc" if cat=="rice" else "ln" if cat in ("ln","hybrid") else None
    if not side:
        note("Base simulation category unavailable")
        return out
    if side in out:return out
    try:
        od=finite(trial.get("od"))
        if od is None or not 0<=od<=10:
            note("Base simulation OD unavailable or invalid")
            return out
        accuracy_for(sim,trial,side)
        counts=judgment_counts(sim)
        if counts is None:
            note("Base simulation judgments do not match the reported accuracies")
            return out
    except (ValueError,TypeError,KeyError,ArithmeticError) as exc:
        note("Base simulation display: "+str(exc))
        return out
    # Hybrid's base ScoreV2 simulation is not evidence of secondary LN
    # eligibility. Its display slot describes the judgment mode only.
    out[side]={"counts":counts,"od":od,
               "scope":"simulation_only" if verified else "diagnostic"}
    return out


def make_rows(scores,report,aggregation,root,native,*,resolver=None):
    resolver=resolver if resolver is not None else LibraryResolver(root)
    candidates=defaultdict(dict)
    for c in aggregation["candidate_clears"]:candidates[c["score_key"]][c["side"]]=c
    selected={(c["score_key"],c["side"]) for c in aggregation["selected_clears"]}
    hashes={};art_ids={};paths={};metadata={};msds={}
    for score in scores:
        p=score.to_dict();key=p["score_key"];r=report["scores"][key]
        if p["chart_key"]!=r.get("chart_key") or p["rate"]!=r.get("rate"):raise ValueError("Profile/report identity differs")
        if r["status"]=="ignored_non_4k":continue
        trial=r;verified=False;display_diagnostics=[];sides=set();dan_tiles=[];side_labels={};primary_counts=None;side_details={};side_counts={};verified_category=None
        try:
            t=select_trial(r);validate_trial(t)
            verified_category=t.get("chart_category")
            trial=t;verified=True
            targets,_=side_targets(t)
            for side,item in targets:
                try:
                    if not item.get("unavailable"):
                        accuracy_for(item.get("simulation"),t,side)
                        sides.add(side)
                        counts=judgment_counts(item.get("simulation"))
                        if counts is not None:side_counts[side]=counts
                        raw=finite(item.get("raw_dan"))
                        if raw is not None:side_details[side]={"raw":raw,"raw_label":label(raw,side)}
                        if item.get("role")=="primary":
                            primary_counts=judgment_counts(item.get("simulation"))
                        if side=='rc':
                            try:dan_tiles=tiles_for(item.get('rice_tile_evidence'),t)
                            except (ValueError,TypeError,KeyError):pass
                except (ValueError,TypeError,KeyError,ArithmeticError):pass
        except (ValueError,TypeError,KeyError,ArithmeticError) as exc:
            if r["status"]=="simulated":display_diagnostics.append("Publication validation: "+str(exc))
        credits=candidates[key];sides.update(credits)
        if 'rc' in credits:dan_tiles=credits['rc'].get('tiles',[])
        for side,c in credits.items():
            side_labels[side]=c['credited_dan_label']
            side_details[side]=dict(raw=c['chart_dan'],raw_label=c['chart_dan_label'],credit=c['credited_dan'],credit_label=c['credited_dan_label'])
        normalized=j4_accuracy(p)
        audit=aggregation['score_audit'][key]
        reasons=rejection_details(r,audit) if not sides else []
        simulation_display=display_simulations(trial,side_counts,verified=verified,diagnostics=display_diagnostics) if r["status"]!="simulated_ambiguous_variant" else {}
        simulation_reasons=(rejection_details(r,audit)
                            if not credits or not simulation_display or audit.get("rejections")
                            or any(x["scope"]!="verified" for x in simulation_display.values())
                            else [])
        if not simulation_display:
            simulation_reasons=list(dict.fromkeys(simulation_reasons+display_diagnostics))
        # All fields used by metadata_for, including source identity, are
        # in this key. Do not share a result across distinct variants.
        mk=tuple(trial.get(k) for k in ("chart_key","file_sha256","chart_name","description"))
        if mk not in metadata:metadata[mk]=metadata_for(root,native,trial,hashes,resolver=resolver,paths=paths)
        meta=metadata[mk]
        values=None
        if meta:
            vk=(meta["msd"],p["rate"])
            if vk not in msds:msds[vk]=msd_at_rate(*vk)
            values=msds[vk]
        dominant=max(SKILLSETS[1:],key=lambda s:values[s]) if values and max(values[s] for s in SKILLSETS[1:])>0 else None
        ssrs={s:finite(p["stored_ssrs"].get(s)) for s in SKILLSETS}
        valid=p["valid"] is not False and not str(p["grade"] or "").casefold().endswith("failed")
        ssr=ssrs["Overall"] if valid and ssrs["Overall"] is not None and ssrs["Overall"]>0 else None
        rc=credits.get("rc",{}).get("credited_dan");ln=credits.get("ln",{}).get("credited_dan")
        dan=max((x for x in (rc,ln) if x is not None),default=None)
        sim=(trial.get("simulation") or {}) if sides else {}
        title=(meta or {}).get("title") or p["song"] or "(unknown chart)"
        artist=(meta or {}).get("artist") or None
        charter=(meta or {}).get("charter") or (meta or {}).get("song_credit") or None
        difficulty=(meta or {}).get("name") or trial.get("chart_name") or trial.get("difficulty")
        data={"score_key":key,"chart_key":p["chart_key"],"title":title,"artist":artist,"charter":charter,
              "difficulty":difficulty,"pack":p["pack"],"date_time":p["date_time"],"rate":p["rate"],
              "wife":normalized,"wife_original":p["wife_score"],"judge_scale":p["judge_scale"],
              "wife_grade":grade_for(normalized,p["grade"]),"msd":values["Overall"] if values else None,"msds":values,
              "msd_source":"native_cache_at_played_rate" if values else None,"ssr":ssr,"ssrs":ssrs,
              "ssr_calc_version":p["calc_version"],"dominant":dominant,"rc":rc,"ln":ln,"dan":dan,
              "dan_sides":sorted(sides),"dan_tiles":dan_tiles,"dan_labels":side_labels,"selected_sides":sorted(s for s in credits if (key,s) in selected),
              "raw_dan":trial.get("raw_dan") if sides else None,"od":trial.get("od") if sides else None,
              "variant_key":trial.get("variant_key"),"status":r["status"],"reason":r.get("reason"),
              "dan_audit":audit,"mixed_evidence":verified_category=="hybrid" or mixed_rejection(audit.get("rejections")),"unrated_reasons":reasons,"grade":p["grade"],"modifiers":p["modifiers"],
              "accuracy_v1":sim.get("accuracy_v1_percent"),"accuracy_v2":sim.get("accuracy_v2_percent")}
        ck=p["chart_key"]
        if ck not in art_ids:
            group=native.get(ck,[])
            identities=[resolver.identity(entry) for entry in group]
            unique={x[0] for x in identities if x is not None}
            art_ids[ck]=next(iter(unique)) if len(unique)==1 and all(x is not None for x in identities) else None
        library_id=(meta or {}).get("library_id") if r["status"]!="simulated_ambiguous_variant" else None
        data.update(library_id=library_id,art_id=library_id or art_ids[ck],
                    max_combo=p.get("max_combo"),played_seconds=p.get("played_seconds"),
                    judgments=primary_counts,side_judgments=side_counts,dan_detail=side_details,
                    display_simulations=simulation_display,simulation_reasons=simulation_reasons,
                    geometry_transform=trial.get("geometry_transform"),
                    geometry_policy=trial.get("geometry_policy"),
                    r41_diagnostic=trial.get("r41_diagnostic") if r["status"]=="diagnostic_simulated" else None,
                    cached_osu_source_rows=(bool((trial.get("cached_osu_timing") or {}).get("row_clock_recovery"))
                                            if trial.get("cached_osu_timing") else None),
                    native_judgments=native_judgment_summary(score),
                    category=verified_category,
                    note_count=trial.get("note_count") if sides else None,holds=trial.get("source_holds") if sides else None)
        search=" ".join(x for x in (title,artist,charter) if x).casefold()
        row=(key,p["chart_key"],title,artist,charter,difficulty,p["pack"],p["date_time"],
             p["rate"],normalized,data["msd"],ssr,dominant,rc,ln,dan,
             int("rc" in sides),int("ln" in sides),r["status"],int(not sides),search,dumps(data))
        skills=[(s,key,v) for s,v in ssrs.items() if valid and v is not None and v>0]
        # Only the aggregate input retains these fields; no larger score payload.
        yield row,skills,dict(data,played_seconds=p.get("played_seconds"),insight_judgments=primary_counts)

def prepare(root,profile,index,report_path,db_path,*,profile_snapshot=None):
    start=time.perf_counter();root=canonical_path(root);identity=canonical_path(profile,strict=profile_snapshot is None);db_path=Path(db_path).resolve()
    profile=canonical_path(profile_snapshot) if profile_snapshot is not None else identity
    if db_path in {Path(index).resolve(),Path(report_path).resolve(),profile,identity} or db_path.is_relative_to(root):
        raise ValueError("Desktop DB must be separate and outside Etterna")
    report=load(report_path);expected=report.get("profile_view")
    if not isinstance(expected,dict):raise ValueError("Phase 5 report has no published view")
    if profile_snapshot is not None and (profile==identity or profile.is_relative_to(root) or report.get("incremental",{}).get("profile_identity")!=str(identity)):
        raise ValueError("Snapshot publication identity differs")
    def check_native_dependencies():
        if profile_snapshot is None:return
        deps=report.get("incremental",{}).get("dependencies",{})
        from .incremental import optional_hash
        cache=root/"Cache/cache.db"
        current={"cache":file_hash(cache),"cache_wal":optional_hash(Path(str(cache)+"-wal")),"prefs":optional_hash(root/"Save/Preferences.ini")}
        if any(deps.get(k)!=v for k,v in current.items()):raise ValueError("Native cache or preferences changed before desktop publication")
    check_native_dependencies()
    stored=read_view(index,identity);stored.pop("freshness",None)
    if stored!=expected:raise ValueError("Report does not match last published inventory view")
    sha=file_hash(profile)
    if sha!=report.get("incremental",{}).get("profile_sha256") or sha!=expected.get("profile_sha256"):
        raise ValueError("Profile changed since publication; update phase 5 first")
    scores,issues=read_profile(profile)
    if {s.score_key for s in scores}!=set(report["scores"]):raise ValueError("Profile/report score identities differ")
    aggregation=aggregate(report)
    if aggregation["ratings"]!=expected["calculated_ratings"] or aggregation["summary"]!=expected["summary"]:
        raise ValueError("Published Dan aggregation differs")
    if compose(aggregation["ratings"],report.get("reform_audit"),report.get("mania_hub_audit"))!=expected["final_ratings"]:
        raise ValueError("Published credential floor differs")
    summary=native_summary(profile);native=cache_metadata(root)
    resolver=LibraryResolver(root)
    timings={};t=time.perf_counter()
    rows=list(make_rows(scores,report,aggregation,root,native,resolver=resolver))
    timings["desktop_rows_seconds"]=round(time.perf_counter()-t,3)
    if file_hash(profile)!=sha or read_view(index,identity)!=dict(expected,freshness="last_published_not_revalidated"):
        raise ValueError("Profile publication changed during preparation")
    data=[d for _,_,d in rows]
    general=_load_xml(profile,[]).find("GeneralData")
    guid=general.findtext("Guid") if general is not None else None
    t=time.perf_counter()
    library=library_rows(root,native,msd_at_rate,resolver=resolver)
    timings["desktop_path_checks"]=resolver.checks
    timings["desktop_path_cache_hits"]=resolver.hits
    timings["desktop_library_seconds"]=round(time.perf_counter()-t,3)
    t=time.perf_counter()
    library_ids={r[0] for r in library}
    summary.update(activity(data),avatar=avatar_data(root,guid),avatar_guid=guid,ui_revision=7,insights=insights(data),library_count=len(library))
    summary.update(schema="desktop-profile-v1",native_root=str(root),native_profile=str(identity),published_at=expected["published_at"],
                   freshness="last_published_not_revalidated",profile_sha256=sha,plays=len(rows),
                   selected_scores=aggregation["summary"]["selected_scores"],final_ratings=expected["final_ratings"],
                   calculated_ratings=expected["calculated_ratings"],native_rating_source="saved Etterna GeneralData (not recalculated)",
                   metadata_coverage=sum(d["msd"] is not None for d in data),issues=issues)
    history={"dan":dan_history(aggregation,expected["final_ratings"]),
             "native":native_history(scores,native,summary["ratings"])}
    credentials=clears_view(report,data,expected['final_ratings'],expected['published_at'])
    contribution_data=contribution_inputs(aggregation,scores,native,history)
    timings["desktop_stats_seconds"]=round(time.perf_counter()-t,3)
    if file_hash(profile)!=sha or read_view(index,identity)!=dict(expected,freshness="last_published_not_revalidated"):
        raise ValueError("Profile publication changed before desktop commit")
    check_native_dependencies()
    desired={"plays":[r for r,_,_ in rows],
             "skill_scores":[s for _,skills,_ in rows for s in skills],
             "library":library,
             "play_charts":[(d["score_key"],d["library_id"]) for d in data if d.get("library_id") in library_ids],
             "meta":[("profile",dumps(summary)),("progression",dumps(history)),("clears",dumps(credentials)),("contribution_inputs",dumps(contribution_data))]}
    t=time.perf_counter()
    db_path.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(db_path,timeout=10)) as db:
        app=db.execute("PRAGMA application_id").fetchone()[0];version=db.execute("PRAGMA user_version").fetchone()[0]
        tables=db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
        if (app,version)!=(APP,VERSION):
            if app or version or tables:raise ValueError("Refusing to overwrite unrelated database")
            db.executescript(SCHEMA);db.execute(f"PRAGMA application_id={APP}");db.execute(f"PRAGMA user_version={VERSION}")
        db.execute("PRAGMA journal_mode=WAL");db.execute("PRAGMA foreign_keys=ON")
        with db:
            db.execute("BEGIN IMMEDIATE")
            for statement in LIBRARY_SCHEMA:db.execute(statement)
            delta=publish(db,desired)
            if file_hash(profile)!=sha or read_view(index,identity)!=dict(expected,freshness="last_published_not_revalidated"):
                raise ValueError("Profile publication changed before desktop commit")
            check_native_dependencies()
    timings["desktop_sqlite_seconds"]=round(time.perf_counter()-t,3)
    for table in ("plays","library"):
        for kind,n in delta[table].items():timings["desktop_"+table+"_"+kind]=n
    return {"plays":len(rows),"metadata_coverage":summary["metadata_coverage"],"profile_sha256":sha,"seconds":round(time.perf_counter()-start,3),"timings":timings,"publication_delta":delta}

def query_plays(db,args):
    tab=args.get("tab","tracked")
    if tab not in ("tracked","top","rated","dan","unrated"):raise ValueError("Unknown tab")
    skill=args.get("skill","Overall");side=args.get("side","rc")
    if skill not in SKILLSETS or side not in ("rc","ln"):raise ValueError("Invalid skill or side")
    sort=args.get("sort","date")
    allowed={"tracked":("date","msd","dan","wife"),"top":("ssr","dan"),"rated":("date","ssr"),"dan":("date","dan"),"unrated":("date",)}
    if sort not in allowed[tab]:raise ValueError("Invalid sort for tab")
    direction=args.get("direction","desc")
    if direction not in ("asc","desc"):raise ValueError("Invalid direction")
    limit=args.get("limit",30);offset=args.get("offset",0)
    if type(limit)!=int or type(offset)!=int or not 1<=limit<=100 or not 0<=offset<=10_000_000:raise ValueError("Invalid page")
    search=args.get("query","")
    if not isinstance(search,str) or len(search)>300:raise ValueError("Invalid search")
    where=[];values=[];join=""
    column={"date":"date_time","msd":"msd","dan":"dan","wife":"wife","ssr":"ssr"}[sort]
    if tab=="rated":
        join=" JOIN skill_scores ss ON ss.score_key=p.score_key AND ss.skill=?";values.append(skill)
        if skill!="Overall":where.append("p.dominant=?");values.append(skill)
        if sort=="ssr":column="ss.ssr"
    if tab=="dan":
        where.append("p.has_"+side+"=1")
        if sort=="dan":column=side
    if tab=="top":where.append("p."+column+" IS NOT NULL")
    if tab=="unrated":where.append("p.unrated=1")
    status=args.get("status","all")
    if not isinstance(status,str) or status not in ("all","simulated","diagnostic_simulated",
            "pending","diagnostic_pending","invalid","failed","unavailable_chart","simulated_ambiguous_variant"):
        raise ValueError("Invalid simulation status")
    if status!="all":
        if tab not in ("tracked","unrated"):raise ValueError("Simulation status filter requires Tracked or Unrated")
        where.append("p.status=?");values.append(status)
    for token in search.casefold().split():where.append("instr(p.search,?)>0");values.append(token)
    col=column if "." in column else "p."+column
    base=" FROM plays p"+join+(" WHERE "+" AND ".join(where) if where else "")
    if tab in ("top","rated","dan"):
        # Choose the best score for each exact chart/rate before sorting
        # or paging. Rated and Dan keep the best selected skill/family
        # metric even in date order. The side is validated above.
        metric="ss.ssr" if tab=="rated" else "p."+side if tab=="dan" else col
        order="p.ranking_metric" if sort in ("ssr","dan") else col
        ranked=("WITH ranked AS (SELECT p.score_key,p.date_time,"+metric+" AS ranking_metric,"
                "ROW_NUMBER() OVER (PARTITION BY p.chart_key,p.rate ORDER BY "
                +metric+" DESC,p.wife DESC,p.date_time DESC,p.score_key ASC) AS rank_in_chart"+base+")")
        best=" FROM ranked p WHERE p.rank_in_chart=1"
        # Count exact groups without ranking or carrying large JSON payloads.
        total=db.execute("SELECT count(*) FROM (SELECT p.chart_key,p.rate"+base+" GROUP BY p.chart_key,p.rate)",values).fetchone()[0]
        # Only materialize ranking keys; fetch payloads after page selection.
        order_by=order+" IS NULL,"+order+" "+direction+",p.score_key"
        page_sql=ranked+", page AS (SELECT p.score_key,p.date_time,p.ranking_metric"+best+" ORDER BY "+order_by+" LIMIT ? OFFSET ?)"
        result=db.execute(page_sql+" SELECT original.payload FROM page p JOIN plays original ON original.score_key=p.score_key ORDER BY "+order_by,values+[limit,offset])
    else:
        total=db.execute("SELECT count(*)"+base,values).fetchone()[0]
        result=db.execute("SELECT p.payload"+base+" ORDER BY "+col+" IS NULL,"+col+" "+direction+",p.score_key LIMIT ? OFFSET ?",values+[limit,offset])
    return {"items":[json.loads(r[0]) for r in result],"total":total,"limit":limit,"offset":offset}

def regular_rating_details(db,args):
    """Read the exact counted windows from the published aggregation.

    Do not infer membership from ordinary Dan plays or recalculate replays.
    A credential floor can exceed the calculated window; keep them separate.
    """
    axes=("jack","tech","speed","stamina")
    axis=args.get("skill")
    if axis is not None and axis not in axes:raise ValueError("Invalid Regular Dan skill")
    row=db.execute("SELECT value FROM meta WHERE key='profile'").fetchone()
    if row is None:raise ValueError("No published desktop profile")
    profile=json.loads(row[0]);rc=(profile.get("calculated_ratings") or {}).get("rc") or {}
    ratings=profile.get("final_ratings") or {};skills=rc.get("skillsets") or {}
    def summary(k):
        v=skills.get(k) or {};keys=v.get("window_score_keys") or []
        return {"skill":k,"rating":ratings.get(k),"unique_clears":v.get("unique_clears"),
                "primary_clears":(rc.get("primary_counts") or {}).get(k,0),
                "counted":len(keys),"ignored_strays":v.get("ignored_strays",0)}
    result={"name":profile.get("name"),"rating":ratings.get("rice"),
            "headline_method":rc.get("headline_method"),"skills":[summary(k) for k in axes],
            "skill":axis,"items":[]}
    if axis is None:return result
    v=skills.get(axis) or {};keys=v.get("window_score_keys") or []
    if (not isinstance(keys,list) or len(keys)>20 or
        any(not isinstance(k,str) for k in keys) or len(set(keys))!=len(keys)):
        raise ValueError("Invalid published Regular Dan window")
    if not keys:return result
    rows=db.execute("SELECT score_key,payload FROM plays WHERE score_key IN ("+
                    ",".join("?" for _ in keys)+")",keys)
    plays={k:json.loads(payload) for k,payload in rows}
    for k in keys:
        p=plays.get(k)
        if not p or p.get("score_key")!=k or "rc" not in p.get("selected_sides",[]) or axis not in p.get("dan_tiles",[]) or finite(p.get("rc")) is None:
            raise ValueError("Published Regular Dan window differs from score data")
        result["items"].append(p)
    from .player_dan import jsround,js_sum
    if jsround(js_sum(p["rc"] for p in result["items"])/len(keys)*100)/100!=v.get("raw_dan"):
        raise ValueError("Published Regular Dan window does not reproduce calculated rating")
    return result


def dispatch(path,command,args):
    if command in ("recommended","personal_model","library_parity"):
        from .desktop_runtime import experimental_enabled
        if not experimental_enabled():raise ValueError("Unavailable in the public edition")
    if not isinstance(args,dict):raise ValueError("Arguments must be an object")
    if command in ("health","export_health"):
        from .desktop_health import check,export
        return check(path) if command=="health" else export(path)
    if command in ("library_preview","library_charts"):
        if "native527" in (args.get("engine"),args.get("msd_engine")):
            from .desktop_runtime import experimental_enabled
            if not experimental_enabled():raise ValueError("Unavailable in the public edition")
        native=(args.get("engine")=="native527" if command=="library_preview" else args.get("msd_engine")=="native527")
        if native:
            from .desktop_runtime import experimental_enabled
            if not experimental_enabled():raise ValueError("Unavailable in the public edition")
            from scripts.native_mina_library import preview,chart_page
        else:
            from .desktop_library_analysis import preview,chart_page
        return preview(path,args) if command=="library_preview" else chart_page(path,args)
    with readonly(path,check=True) as db:
        db.execute("BEGIN")
        if command=="profile":
            row=db.execute("SELECT value FROM meta WHERE key='profile'").fetchone()
            if row is None:raise ValueError("No published desktop profile")
            data=json.loads(row[0])
            # Current avatar can change independently of the published score data.
            import os
            native_root=data.get("native_root") or os.environ.get("ETTERNA_TRACKER_NATIVE_ROOT")
            if native_root and data.get("avatar_guid"):
                data["avatar"]=avatar_data(Path(native_root),data["avatar_guid"])
            return data
        if command in ("progression","clears"):
            row=db.execute("SELECT value FROM meta WHERE key=?",(command,)).fetchone()
            if row is None:raise ValueError("Presentation not published; prepare desktop cache")
            return json.loads(row[0])
        if command=="contributions":
            row=db.execute("SELECT value FROM meta WHERE key='contribution_inputs'").fetchone()
            if row is None:raise ValueError("Contribution inputs not published; prepare desktop cache")
            result=contributions(json.loads(row[0]),args.get("mode"),args.get("axis"),args.get("start"),args.get("end"))
            for item in result["items"]:
                score=db.execute("SELECT payload FROM plays WHERE score_key=?",(item["score_key"],)).fetchone()
                item["play"]=json.loads(score[0]) if score else None
            return result
        if command=="recommended":
            from .desktop_charts import recommend
            experimental={"expected_accuracy","expected_playability","expected_max_msd","expected_max_jack"}
            if not experimental.intersection(args):return recommend(path,db,args)
            from .desktop_charts import recommend_options
            from .desktop_library_analysis import config_root
            from .bundled_runtime import bundle_root
            accuracy=args.get("expected_accuracy","v3")
            policy=args.get("expected_playability","unrestricted")
            a=recommend_options({k:v for k,v in args.items() if k not in experimental})
            if (accuracy not in ("v3","continuous") or policy not in ("unrestricted","comfort","balanced","challenge")
                or a["tab"]!="ssr_gain" or a.get("gain_model")!="expected"
                or (accuracy=="continuous" or policy!="unrestricted") and a.get("expected_distribution","logit")!="logit"):
                raise ValueError("Invalid Expected Gain accuracy or playability policy (experimental modes require Logit)")
            limits={}
            for k in ("expected_max_msd","expected_max_jack"):
                if k not in args:continue
                v=args[k]
                if type(v) not in (int,float) or not 1<=v<=100:
                    raise ValueError("Invalid Expected Gain MSD limit")
                limits[k]=v
            if accuracy=="v3" and policy=="unrestricted" and not limits:
                return recommend(path,db,{k:v for k,v in args.items() if k not in experimental})
            config,_=config_root(path)
            if config.get("mina_engine")!="native527" or bundle_root():raise ValueError("Experimental Expected Gain requires development MinaCalc 527")
            from scripts.native_mina_expected_adaptive import recommend_expected
            return recommend_expected(path,db,dict(a,expected_accuracy=accuracy,expected_playability=policy,**limits))
        if command=="personal_model":
            from .desktop_insights import personal_model_query
            return personal_model_query(db,args)
        if command=="library_parity":
            from .desktop_charts import library_parity
            return library_parity(path,db,args)
        if command=="regular_rating":return regular_rating_details(db,args)
        if command=="plays":return query_plays(db,args)
        if command=="charts":return library_query(db,args)
        if command=="history":return history_query(db,args)
        if command=="artwork":
            import os
            cid=chart_id(args)
            row=db.execute("SELECT source FROM library WHERE chart_id=?",(cid,)).fetchone()
            from .desktop_runtime import config_path,read_json
            profile=db.execute("SELECT value FROM meta WHERE key='profile'").fetchone()
            root=json.loads(profile[0]).get("native_root") if profile else None
            prefs=read_json(config_path(path),{}) or {}
            size=args.get("size")
            if size=="small" and not prefs.get("thumbnails",True) or size=="large" and not prefs.get("backgrounds",True):return None
            return artwork(root or os.environ.get("ETTERNA_TRACKER_NATIVE_ROOT"),Path(path).resolve().parent/"chart-art-v1",row[0],size,cache_limit=prefs.get("cache_mib",250)*1024*1024) if row else None
        if command in ("score","judgments","dan_judgments","score_chart_difficulty"):
            key=args.get("score_key")
            if not isinstance(key,str) or len(key)>200:raise ValueError("Invalid ScoreKey")
            row=db.execute("SELECT payload FROM plays WHERE score_key=?",(key,)).fetchone()
            if row is None:raise ValueError("Unknown score")
            play=json.loads(row[0])
            if command=="score_chart_difficulty":
                from .desktop_runtime import settings
                from .desktop_presentation import score_chart_difficulty
                import subprocess
                meta=db.execute("SELECT value FROM meta WHERE key='profile'").fetchone()
                profile=json.loads(meta[0]) if meta else {}
                try:return score_chart_difficulty(profile.get("native_root"),play,settings(path))
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError,subprocess.SubprocessError) as e:
                    return {"complete":False,"reason":str(e)[:500],"production_rating_changed":False}
            if command=="dan_judgments":
                from .desktop_runtime import settings
                from .desktop_dan_plot import detail
                import subprocess
                meta=db.execute("SELECT value FROM meta WHERE key='profile'").fetchone()
                profile=json.loads(meta[0]) if meta else {}
                try:return detail(profile.get("native_root"),play,args.get("side"),settings(path).get("upstream"))
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError,subprocess.SubprocessError) as e:
                    return {"complete":False,"reason":str(e)[:1000]}
            if command=="judgments":
                meta=db.execute("SELECT value FROM meta WHERE key='profile'").fetchone()
                profile=json.loads(meta[0]) if meta else {}
                return judgment_detail(profile.get("native_root"),profile.get("native_profile"),play,profile_sha256=profile.get("profile_sha256"))
            return play
        raise ValueError("Unknown command")

def serve(path):
    for line in sys.stdin:
        try:
            if len(line)>65536:raise ValueError("Request too large")
            req=json.loads(line)
            response={"ok":True,"data":dispatch(path,req["command"],req.get("args",{}))}
        except (ValueError,KeyError,TypeError,OSError,sqlite3.Error) as exc:response={"ok":False,"error":str(exc)}
        print(dumps(response),flush=True)

def main():
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest="cmd",required=True)
    p=sub.add_parser("prepare")
    for name in ("root","profile","index","report","db"):p.add_argument("--"+name,type=Path,required=True)
    p=sub.add_parser("serve");p.add_argument("--db",type=Path,required=True)
    p=sub.add_parser("query");p.add_argument("--db",type=Path,required=True)
    p.add_argument("command",choices=("profile","plays","score","charts","history","artwork","progression","clears","contributions"));p.add_argument("--args",default="{}")
    a=parser.parse_args()
    if a.cmd=="prepare":print(dumps(prepare(a.root,a.profile,a.index,a.report,a.db)))
    elif a.cmd=="serve":serve(a.db)
    else:print(dumps(dispatch(a.db,a.command,json.loads(a.args))))

if __name__=="__main__":main()
