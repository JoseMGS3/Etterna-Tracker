"""4H: independent verified course/practice audit; never changes player Dan.

Pinned registry membership and locally observed geometry are separate facts.
A public pack candidate cannot become a Mania Hub registered credential.
SM/SSC equivalence is local: no native osu HP claim, and no rounded/near-copy
match is sufficient. Reference files must be obtained separately.
"""
import argparse
from collections import defaultdict, Counter
from dataclasses import dataclass
import hashlib
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re
import urllib.request
import zlib

from .player_dan import REV, LABELS, jsround, interpolate, load_report

CATALOG=Path(__file__).with_name("verified_clear_catalog.json")
EXTENSIONS={".osu",".sm",".ssc"}
REGISTERED={"upstream_registry","upstream_documented"}
PUBLIC_PRACTICE_PACKS={"jack":2316976,"tech":2316993,"speed":2320002,"stamina":2317095}
LOCAL_PRACTICE_SCOPE="local_reform_public_practice"
LOCAL_RATE_SCOPE="local_reform_public_practice_rate"
LOCAL_PRACTICE_SCOPES={LOCAL_PRACTICE_SCOPE,LOCAL_RATE_SCOPE}
COURSE_ABOVE=((0,0),(.015,.11),(.02,.31),(.035,.45))
COURSE_BELOW=((0,-.26),(.5,-.29),(1,-.5))
EPS=1e-9

# Documented, independently fixed rates in the hosted Reform V1 songlist,
# https://cdn.emik.dev/archive/dan/songlist.txt (V1 2ND, lines 198–238).
# These are local original-chart equivalence candidates, not claims about
# Mania Hub's private registry. No fitted speed ratios, no cuts.
REFORM_V1_RATE_REFERENCES={
    4969889:(1.15,"speed","8","Trickstarz"),
    4961236:(1.10,"tech","10","Rave 7"),
    4961234:(1.10,"tech","alpha","Odoru Mizushibuki"),
    4961182:(1.30,"jack","delta","Aquaris"),
}
REFORM_SONGLIST_URL="https://cdn.emik.dev/archive/dan/songlist.txt"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def finite(v):
    return type(v) in (int,float) and math.isfinite(v)


def level_for(entry):
    level=entry["level"]
    if entry["side"]=="ln":
        if not level.isdecimal() or not 1<=int(level)<=17: raise ValueError("invalid LN level")
        return int(level)
    return LABELS.index(level)+1


def credit(entry,accuracy):
    """Port of pinned creditPass, 4K only, known V1/V2 currency.

    Skillset full bar has no bonus. Below-bar LN has no course/practice
    credit. Near clears are evidence only; no aggregation in this module.
    """
    if not finite(accuracy) or not 0<=accuracy<=1: raise ValueError("invalid accuracy")
    side=entry["side"]; kind=entry["kind"]; level=level_for(entry)
    if side not in ("rc","ln") or kind not in ("practice","course"): raise ValueError("invalid category")
    bar=.96 if side=="rc" else .97
    delta=accuracy-bar
    if delta>=-EPS:
        offset=0 if kind=="practice" else interpolate(COURSE_ABOVE,max(0,delta))
        status="verified_clear"
    else:
        if side=="ln" or delta < -(.01 if kind=="practice" else .02)-EPS: return None
        offset=min(-.26,interpolate(COURSE_BELOW,min(1,-delta/.02)))
        status="near_clear"
    return {"status":status,"course_raw_dan":jsround((level+offset)*100)/100,
            "registered_level":entry["level"],"accuracy":accuracy,"bar":bar,
            "currency":"stable" if side=="rc" else "v2"}


@dataclass(frozen=True)
class Shape:
    notes: tuple
    od: float | None
    hp: float | None
    format: str
    beatmap_id: int | None = None


def canonical_notes(notes):
    """Relative head/tail times at microsecond precision, exact lane and type.
    A single global offset is removed. No rate normalization or mirror.
    """
    rows=list(notes)
    if not rows: raise ValueError("empty chart")
    if any(type(c) is not int or not 0<=c<4 or not finite(h) or
           (t is not None and (not finite(t) or t<=h)) for c,h,t in rows):
        raise ValueError("invalid 4K notes")
    first=min(h for c,h,t in rows)
    out=tuple(sorted((jsround((h-first)*1000),c,-1 if t is None else jsround((t-first)*1000))
                     for c,h,t in rows))
    if len({(h,c) for h,c,t in out})!=len(out) or any(t!=-1 and t<=h for h,c,t in out):
        raise ValueError("duplicate or collapsed note")
    return out


def fingerprint(shape,*,with_od=True):
    if with_od and shape.od is None: raise ValueError("source OD absent")
    payload={"key_count":4,"notes":canonical_notes(shape.notes)}
    if with_od: payload["od"]=shape.od
    return sha(json.dumps(payload,sort_keys=True,separators=(",",":"),allow_nan=False).encode())


def osu_shape(data):
    """Strict parser for standard mania tap/hold objects, no other types."""
    section="";fields={};notes=[]
    for line in data.decode("utf-8-sig").splitlines():
        line=line.strip()
        if not line or line.startswith("//"): continue
        if line.startswith("[") and line.endswith("]"):
            section=line[1:-1];continue
        if section in ("General","Metadata","Difficulty") and ":" in line:
            k,v=line.split(":",1)
            if (section,k.strip()) in fields: raise ValueError("duplicate osu setting")
            fields[section,k.strip()]=v.strip()
        elif section=="HitObjects":
            p=line.split(",")
            if len(p)<5: raise ValueError("malformed hit object")
            x,h,typ=int(p[0]),int(p[2]),int(p[3])
            if not 0<=x<=512 or typ&~(1|4|16|32|64|128): raise ValueError("unsupported object")
            kind=typ&(1|128)
            if kind==1: tail=None
            elif kind==128 and len(p)>=6: tail=int(p[5].split(":")[0])
            else: raise ValueError("unsupported object type")
            notes.append((min(3,x*4//512),h,tail))
    if fields.get(("General","Mode"))!="3" or float(fields.get(("Difficulty","CircleSize"),"nan"))!=4:
        raise ValueError("not native mania 4K")
    od=float(fields["Difficulty","OverallDifficulty"]);hp=float(fields["Difficulty","HPDrainRate"])
    if not finite(od) or not finite(hp) or not 0<=od<=10 or not 0<=hp<=10:
        raise ValueError("invalid OD/HP")
    bid=int(fields.get(("Metadata","BeatmapID"),"0"))
    shape=Shape(tuple(notes),od,hp,"osu",bid)
    canonical_notes(shape.notes)
    return shape


def source_shape(path,index):
    if path.suffix.casefold()==".osu":
        if index!="single": raise ValueError("osu variant index differs")
        return osu_shape(path.read_bytes())
    from .vendor import chart_loader as loader
    from .replay_clock import sm_timing_clock
    from .replay_geometry import simfile_objects
    data=loader.load_chart_file(path)
    selected=[c for c in data["charts"] if c["index"]==int(index)]
    if len(selected)!=1: raise ValueError("simfile difficulty unresolved")
    c=selected[0]
    clock=sm_timing_clock(data,c)
    rows=loader._parse_sm_rows(c["note_data"])
    if any(len(symbols)!=4 or any(x not in "0123" for x in symbols) or
           not clock.is_judgable(beat) for beat,symbols in rows if any(x!="0" for x in symbols)):
        raise ValueError("special/unjudgeable simfile notes not equivalent to osu reference")
    _,mines,rolls,holds,objects,lifts=simfile_objects(rows,clock)
    if mines or rolls or lifts: raise ValueError("special simfile objects")
    shape=Shape(tuple((c,h,t if kind=="hold" else None) for c,h,t,kind in objects),None,None,data["format"])
    canonical_notes(shape.notes)
    return shape


def documented_rate_equivalence(source,reference,entry):
    """Compare every endpoint with a *fixed* independently documented rate.

    A common offset must exist such that all converted endpoints can round
    to the reference integer millisecond. This is a necessary, deliberately
    strict compatibility check, not proof of a historical converter.
    Never promote an approximate/rate match to upstream registry credit.
    """
    spec=REFORM_V1_RATE_REFERENCES.get(entry["beatmap_id"])
    if spec is None or entry.get("kind")!="practice": return None
    rate,skill,level,title=spec
    if (entry.get("side"),entry.get("skillset"),entry.get("level"))!=("rc",skill,level):
        return None
    if title.casefold() not in entry.get("name","").casefold(): return None
    if reference.format!="osu" or len(source.notes)!=len(reference.notes): return None
    # Canonical validation rejects duplicate/collapsed notes and invalid holds.
    canonical_notes(source.notes);canonical_notes(reference.notes)
    a=sorted(source.notes,key=lambda n:(n[0],n[1]))
    b=sorted(reference.notes,key=lambda n:(n[0],n[1]))
    offsets=[]
    for (c,h,t),(cc,hh,tt) in zip(a,b):
        if c!=cc or (t is None)!=(tt is None): return None
        offsets.append(hh-h/rate)
        if t is not None: offsets.append(tt-t/rate)
    lo=max(offsets)-.5
    hi=min(offsets)+.5
    if lo>hi+1e-7: return None
    offset=(lo+hi)/2
    return {"policy":"reform_v1_documented_rate_rounding_compatibility_v1",
            "required_original_rate":rate,"reference_title":title,
            "source_url":REFORM_SONGLIST_URL,"reform_version":"V1",
            "global_offset_interval_ms":[lo,hi],
            "max_endpoint_residual_ms":max(abs(x-offset) for x in offsets),
            "endpoint_count":len(offsets),
            "rounding_compatible":True,"upstream_registry_verified":False}


def matches(source,reference,entry):
    if canonical_notes(source.notes)!=canonical_notes(reference.notes):
        return None
    if source.format=="osu":
        if entry["kind"]=="course" and (source.od!=reference.od or source.hp!=reference.hp):
            return None
        if entry["kind"]=="practice" and source.hp<reference.hp: return None
        return "exact_note_od" if source.od==reference.od else "practice_od_variant"
    # SM/SSC do not encode osu OD/HP. Match all notes; rejudge at registered
    # OD; require native passed score. No claim of equivalent osu HP.
    return "local_simfile_geometry"


class _BeatmapSetJSON(HTMLParser):
    """Read only the official page's embedded beatmapset JSON."""
    def __init__(self):
        super().__init__();self.active=False;self.parts=[];self.count=0
    def handle_starttag(self,tag,attrs):
        if tag=="script" and dict(attrs).get("id")=="json-beatmapset":
            self.active=True;self.count+=1
    def handle_endtag(self,tag):
        if tag=="script": self.active=False
    def handle_data(self,data):
        if self.active:self.parts.append(data)


def public_practice_candidates(raw,set_id,skill):
    parser=_BeatmapSetJSON();parser.feed(raw.decode("utf-8-sig"))
    if parser.count!=1: raise ValueError("official beatmapset JSON unavailable")
    data=json.loads("".join(parser.parts))
    if data.get("id")!=set_id or not isinstance(data.get("beatmaps"),list):
        raise ValueError("beatmapset identity differs")
    entries=[]
    for chart in data["beatmaps"]:
        if (chart.get("beatmapset_id")!=set_id or chart.get("mode")!="mania" or chart.get("cs")!=4
                or type(chart.get("id")) is not int or chart["id"]<=0): continue
        version=chart.get("version","")
        m=re.search(r"~\s*(1st|2nd|3rd|[4-9]th|10th|alpha|beta|gamma|delta|epsilon|zeta|eta|theta|iota|kappa)\s*~",
                    version,re.I)
        if not m: continue
        level=re.sub(r"(?:st|nd|rd|th)$","",m.group(1).lower()) if m.group(1)[0].isdigit() else m.group(1).lower()
        entries.append({"beatmap_id":chart["id"],"side":"rc","kind":"practice","skillset":skill,
                        "level":level,"name":version,"registration":"public_pack_candidate",
                        "beatmapset_id":set_id,"pack_metadata_sha256":sha(raw)})
    return entries


def public_practice_eligible(entry):
    """Explicit local policy, not a claim of upstream registry membership."""
    skill=entry.get("skillset")
    level=entry.get("level",entry.get("registered_level"))
    if (entry.get("registration")!="public_pack_candidate"
            or entry.get("kind")!="practice" or entry.get("side")!="rc"
            or skill not in PUBLIC_PRACTICE_PACKS or level not in LABELS
            or type(entry.get("beatmap_id")) is not int or entry["beatmap_id"]<=0):
        return False
    # One explicit fixed catalog entry predates dynamic pack metadata.
    if (entry["beatmap_id"],skill,level)==(4969879,"speed","alpha"):
        return True
    return (entry.get("beatmapset_id")==PUBLIC_PRACTICE_PACKS[skill]
            and re.fullmatch(r"[0-9a-f]{64}",str(entry.get("pack_metadata_sha256",""))) is not None)


def local_practice_status(row):
    """Validate new local practice evidence; old candidates remain candidates."""
    scope=row.get("credential_scope")
    if (scope not in LOCAL_PRACTICE_SCOPES or not public_practice_eligible(row)
            or row.get("ordinary_simulation_reproduced") is not True
            or row.get("player_dan_credit") is not None
            or row.get("verified_registry_credential") is not False):
        return None
    rate=row.get("played_rate")
    if not finite(rate) or not 1<=rate<2.5:return None
    if scope==LOCAL_RATE_SCOPE:
        spec=REFORM_V1_RATE_REFERENCES.get(row["beatmap_id"])
        proof=row.get("rate_equivalence") or {}
        if (spec is None or (row["skillset"],row["registered_level"])!=(spec[1],spec[2])
                or proof.get("required_original_rate")!=spec[0]
                or proof.get("rounding_compatible") is not True
                or proof.get("upstream_registry_verified") is not False
                or rate+EPS<spec[0]
                or row.get("identity_relation")!="documented_rate_rounding_compatible"):
            return None
    elif row.get("identity_relation") not in ("local_simfile_geometry","exact_note_od","practice_od_variant"):
        return None
    try:
        expected=credit({"side":"rc","kind":"practice","level":row["registered_level"]},row["accuracy"])
    except (ValueError,KeyError,TypeError,ArithmeticError):return None
    if expected is None or any(row.get(k)!=expected[k] for k in ("bar","currency","course_raw_dan")):return None
    return "local_practice_clear" if expected["status"]=="verified_clear" else "local_practice_near_clear"


def fetch_osu(url):
    req=urllib.request.Request(url,headers={"User-Agent":"Etterna-Tracker/verified-clear-audit"})
    with urllib.request.urlopen(req,timeout=20) as response:
        if not response.geturl().startswith("https://osu.ppy.sh/"): raise ValueError("unexpected redirect")
        data=response.read(16*1024*1024+1)
    if len(data)>16*1024*1024: raise ValueError("official response too large")
    return data


def index_references(directory,*,download=False,discover_practice=False):
    """Only pinned catalog IDs, only canonical osu HTTPS endpoint.
    First download locks the content hash; subsequent runs never overwrite.
    Existing local files need explicit import provenance, never silently trusted.
    """
    catalog=json.loads(CATALOG.read_text(encoding="utf-8"))
    if catalog["upstream_revision"]!=REV: raise ValueError("catalog revision differs")
    directory.mkdir(parents=True,exist_ok=True)
    manifest_path=directory/"reference-manifest.json"
    manifest=json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    if not isinstance(manifest,dict): raise ValueError("invalid reference manifest")
    refs=defaultdict(list);errors={};loaded=[]
    entries={e["beatmap_id"]:e for e in catalog["entries"]}
    if discover_practice:
        for skill,set_id in catalog["practice_packsets"].items():
            try:
                p=directory/f"pack-{set_id}.html"
                if p.exists(): raw=p.read_bytes()
                else:
                    if not download: raise ValueError("public pack metadata not downloaded")
                    raw=fetch_osu(f"https://osu.ppy.sh/beatmapsets/{set_id}")
                    # Parse before preserving a cache response.
                    public_practice_candidates(raw,set_id,skill)
                    with p.open("xb") as f:f.write(raw)
                for e in public_practice_candidates(raw,set_id,skill):
                    entries.setdefault(e["beatmap_id"],e)
            except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as exc:
                errors[f"pack:{set_id}"]=str(exc)
    for e in entries.values():
        bid=str(e["beatmap_id"]);path=directory/(bid+".osu")
        try:
            if bid not in manifest:
                if path.exists(): raise ValueError("untracked reference file; no canonical download provenance")
                if not download: raise ValueError("reference not downloaded")
                url="https://osu.ppy.sh/osu/"+bid
                data=fetch_osu(url)
                shape=osu_shape(data)
                if shape.beatmap_id!=int(bid): raise ValueError("canonical BeatmapID differs")
                with path.open("xb") as f: f.write(data)
                manifest[bid]={"sha256":sha(data),"url":url}
                tmp=manifest_path.with_suffix(".tmp")
                tmp.write_text(json.dumps(manifest,indent=2),encoding="utf-8");tmp.replace(manifest_path)
            data=path.read_bytes()
            if manifest[bid]!={"sha256":sha(data),"url":"https://osu.ppy.sh/osu/"+bid}:
                raise ValueError("reference lock mismatch")
            shape=osu_shape(data)
            if shape.beatmap_id!=int(bid): raise ValueError("canonical BeatmapID differs")
            record=dict(e,reference_sha256=sha(data),note_fingerprint=fingerprint(shape,with_od=False),
                        note_od_fingerprint=fingerprint(shape),reference_od=shape.od,reference_hp=shape.hp)
            refs[record["note_fingerprint"]].append((record,shape))
            loaded.append(record)
        except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as exc:
            errors[bid]=str(exc)
    return refs,loaded,errors


def find_sources(roots,wanted):
    """Explicit scoped read-only scan; SHA256 must equal Phase 3 source.
    No persistent index or speculative title matching (Phase 5 handles that).
    """
    found={};seen=set();errors=[];count=0
    for root in roots:
        for p in sorted(root.rglob("*")):
            if p.suffix.casefold() not in EXTENSIONS or not p.is_file(): continue
            try:
                real=p.resolve(strict=True)
                if real in seen or not real.is_relative_to(root.resolve()): continue
                seen.add(real);count+=1
                digest=sha(real.read_bytes())
                if digest in wanted: found.setdefault(digest,real)
            except OSError as exc: errors.append(str(exc))
    return found,{"files_hashed":count,"errors":errors,"matched_source_hashes":len(found)}


_VISUAL=re.compile(r"(?:[0-9]+(?:\.[0-9]+)?%\s*)?(?:hidden|hiddenoffset|sudden|suddenoffset|stealth|blink|dark|mini|reverse|split|alternate|cross|centered|dizzy|drunk|tornado|tipsy|bumpy|beat|wave|expand|boomerang|overhead|hallway|distant|incoming|space|no mines|nomines|failimmediate|staticbg|nomods|none)",re.I)
_SPEED=re.compile(r"(?:[cmx][0-9]+(?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)?x(?:music)?)",re.I)


def mods_allowed(*strings, noteskins=()):
    # User's two audited NoteSkin names can be recognized only if actually
    # installed and explicitly enabled. Never accept arbitrary unknown
    # tokens or let a custom skin name override a native gameplay modifier.
    allowed_skins={n.casefold() for n in noteskins} & {"bojosedit","skinjosetterna"}
    return all(isinstance(s,str) and all(not t.strip() or _VISUAL.fullmatch(t.strip()) or _SPEED.fullmatch(t.strip())
               or t.strip().casefold() in allowed_skins for t in s.split(",")) for s in strings)


def installed_audited_noteskins(root):
    """Read-only verification of the two observed visual skins."""
    base=root/"NoteSkins"
    if not base.is_dir(): return ()
    names=set()
    for p in base.glob("*/*"):
        if p.is_dir() and p.name.casefold() in {"bojosedit","skinjosetterna"} and p.resolve().is_relative_to(base.resolve()):
            names.add(p.name.casefold())
    return tuple(sorted(names))


def rejected_modifier_tokens(*strings,noteskins=()):
    return sorted({t.strip() for s in strings if isinstance(s,str)
                   for t in s.split(",") if not mods_allowed(t,noteskins=noteskins)})


def validate_native(score,trial,root,*,noteskins=()):
    from .__main__ import replay_paths
    from .replay_events import load_input_timeline
    if (score.chart_key!=trial["chart_key"] or score.rate!=trial["rate"] or
        score.date_time!=trial.get("date_time") or score.valid is False or
        not score.grade or score.grade.casefold().endswith(("failed","nofd"))):
        raise ValueError("native score identity/pass differs")
    paths=replay_paths(root,score.score_key)
    compressed="InputDataCompressed" in paths
    path=Path(paths["InputDataCompressed" if compressed else "InputData"]).resolve(strict=True)
    if not path.is_relative_to(root.resolve()/"Save"): raise ValueError("input outside Save")
    before=sha(path.read_bytes())
    timeline=load_input_timeline(path,score,compressed=compressed)
    if sha(path.read_bytes())!=before: raise ValueError("input changed during read")
    if timeline.header.rate!=score.rate: raise ValueError("native replay rate differs")
    if not mods_allowed(score.modifiers,timeline.header.modifiers,noteskins=noteskins):
        raise ValueError("unverified or disallowed native modifiers: "+
                         repr(rejected_modifier_tokens(score.modifiers,timeline.header.modifiers,noteskins=noteskins)))
    return timeline,before


def rejudge(path,index,shape,entry,trial,score,timeline,judge,*,root=None):
    """Independent course judgment, at the downloaded reference OD.
    Existing Phase 3 simulations are never modified or substituted.
    """
    from .vendor import chart_loader as loader
    from .replay_geometry import full_geometry,validate_full_markers
    from .replay_clock import clock_residuals
    from .replay_judge import prepare_request
    from .replay_events import inspect_timeline,canonicalize_cross_lane_order
    data=loader.load_chart_file(path)
    selected=None if index=="single" else next(c for c in data["charts"] if c["index"]==int(index))
    notes=loader.normalize_chart_notes(data,selected,tap_marker=None)
    chart={"path":str(path),"file_sha256":trial["file_sha256"],"format":shape.format,
           "chart_index":None if selected is None else int(index),"notes":notes,"original_od":shape.od,
           "chart_key":trial["chart_key"]}
    # Reuse only recoveries already proved in the frozen ordinary record.
    # The downloaded reference is still compared to the raw file geometry,
    # not the native cache's quantized playback clock.
    if "cached_osu_timing" in trial:
        from .replay_cached_timing import prepare_cached_geometry,verify_cached_replay
        if root is None or shape.format!="osu": raise ValueError("cached source requires Etterna root")
        prior=trial["cached_osu_timing"]
        geometry,proof=prepare_cached_geometry(root,chart,
            source_rows=prior.get("row_clock_recovery")=="osu_cache_source_rows_source_clock_v1")
        clock,evidence=verify_cached_replay(timeline,geometry,proof)
        if evidence!=prior: raise ValueError("cached geometry evidence differs from phase3")
    else:
        geometry=full_geometry(chart)
        clock=clock_residuals(timeline,geometry.anchors,mine_rows=geometry.mines,lift_rows=geometry.lifts)
    if canonical_notes(geometry.notes)!=canonical_notes(shape.notes): raise ValueError("judge geometry differs")
    if "input_edge_recovery" in trial:
        from .replay_edges import recover_isolated_edges
        validate_full_markers(timeline,geometry)
        timeline,evidence=recover_isolated_edges(timeline,geometry.notes)
        if evidence!=trial["input_edge_recovery"]:
            raise ValueError("edge recovery evidence differs from phase3")
        projected_clock=clock_residuals(timeline,geometry.anchors,mine_rows=geometry.mines,lift_rows=geometry.lifts)
        if projected_clock!=clock: raise ValueError("edge recovery changed clock evidence")
    elif inspect_timeline(timeline,4)["backwards_events"]:
        timeline=canonicalize_cross_lane_order(timeline)
    validate_full_markers(timeline,geometry)
    clock=clock_residuals(timeline,geometry.anchors,mine_rows=geometry.mines,lift_rows=geometry.lifts)
    # Reproduce the ordinary result first: independently validate the
    # exact source and input history before any reference-OD judgment.
    baseline=prepare_request(timeline,geometry.notes,trial["od"],clock,
                             chart_category=trial["chart_category"],profile_modifiers=score.modifiers)
    ordinary=judge.judge(baseline)
    for key in ("counts","total_judgments","accuracy_mode","accuracy_percent",
                "accuracy_v1_percent","accuracy_v2_percent","rate","od"):
        if ordinary.get(key)!=trial["simulation"].get(key):
            raise ValueError("ordinary simulation not reproduced:"+key)
    req=prepare_request(timeline,geometry.notes,entry["reference_od"],clock,
                        chart_category="rice" if entry["side"]=="rc" else "ln",profile_modifiers=score.modifiers)
    sim=ordinary if req==baseline else judge.judge(req)
    return sim,clock


def evaluate(report,root,profile,roots,refs,judge,*,source_provider=None,negative_store=None,positive_evidence=None):
    from .profile import read_profile
    from .player_dan import validate_trial
    profile_hash=sha(profile.read_bytes())
    native,issues=read_profile(profile)
    by_key={s.score_key:s for s in native}
    scores=report["scores"]
    noteskins=installed_audited_noteskins(root)
    # Verified registry independently checks passed full scores; do not
    # require ordinary credit >=91%, but require verified Phase 3 source.
    # Ambiguous identities are not a certified reference match.
    eligible={k:t for k,t in scores.items() if t.get("status")=="simulated"
              and t.get("credit_eligible") is not False and finite(t.get("rate")) and 1<=t["rate"]<2.5}
    found,scan=(source_provider or find_sources)(roots,{t.get("file_sha256") for t in eligible.values()})
    shapes={};results=[];pending=[];counts=Counter()
    # Only four independently documented V1 conversions; index by note count.
    rate_refs=defaultdict(list)
    for mapped_refs in refs.values():
        for e,ref in mapped_refs:
            if e["beatmap_id"] in REFORM_V1_RATE_REFERENCES:
                rate_refs[len(ref.notes)].append((e,ref))
    negative=None
    if negative_store is not None:
        from .credential_no_match import NoMatchCache
        from .cache_namespace import credential_namespace
        # Records carry the locked source SHA; include exact note data as
        # well so direct callers with an altered reference cannot hit.
        reference_identity=[(fp,e,ref.notes,ref.od,ref.hp,ref.format,ref.beatmap_id)
                            for fp,items in sorted(refs.items()) for e,ref in items]
        negative=NoMatchCache(negative_store,credential_namespace(),"registry",reference_identity)
    for key,t in eligible.items():
        try:
            validate_trial(t)
            variant=t["variant_key"]
            if variant not in shapes:
                path=found.get(t["file_sha256"])
                if path is None: raise ValueError("source hash not found in scan scope")
                index=variant.split(":")[-1]
                if sha(path.read_bytes())!=t["file_sha256"]: raise ValueError("source hash changed")
                negative_key=negative.key(path,t["file_sha256"],index) if negative is not None else None
                if negative is not None and negative.contains(negative_key):
                    shapes[variant]=(path,index,None,[])
                    counts["no_reference_geometry_match"]+=1;continue
                shape=source_shape(path,index)
                if sha(path.read_bytes())!=t["file_sha256"]: raise ValueError("source changed during parse")
                mapped=[(e,ref,None) for e,ref in refs.get(fingerprint(shape,with_od=False),[])]
                # Do not disturb existing exact matches. A chart which is
                # already a reference must not be sped up twice.
                if not mapped:
                    for e,ref in rate_refs.get(len(shape.notes),[]):
                        proof=documented_rate_equivalence(shape,ref,e)
                        if proof is not None: mapped.append((e,ref,proof))
                if not mapped and negative is not None:negative.remember(negative_key)
                shapes[variant]=(path,index,shape,mapped)
            path,index,shape,mapped=shapes[variant]
            if not mapped: counts["no_reference_geometry_match"]+=1;continue
            score=by_key[key]
            timeline,replay_sha=validate_native(score,t,root,noteskins=noteskins)
            if len(shape.notes)!=t["note_count"]: raise ValueError("source inventory differs from phase3")
            if t.get("source_mines") or t.get("source_rolls"): raise ValueError("special chart notes")
            compatible=[(e,ref,p) for e,ref,p in mapped
                        if p is not None or matches(shape,ref,e) is not None]
            identities={(e["side"],e["kind"],e.get("skillset"),e["level"],e["reference_od"]) for e,ref,p in compatible}
            if len(identities)>1:
                pending.append({"score_key":key,"reason":"conflicting registry identities",
                                "beatmap_ids":[e["beatmap_id"] for e,ref,p in compatible]})
                continue
            for e,ref,rate_proof in mapped:
                if rate_proof is not None:
                    if t["rate"]+EPS<rate_proof["required_original_rate"]:
                        counts["below_documented_reform_rate"]+=1;continue
                    if shape.format=="osu" and shape.hp<ref.hp:
                        pending.append({"score_key":key,"beatmap_id":e["beatmap_id"],"reason":"OD/HP mismatch"});continue
                    relation="documented_rate_rounding_compatible"
                else:
                    relation=matches(shape,ref,e)
                if relation is None:
                    pending.append({"score_key":key,"beatmap_id":e["beatmap_id"],"reason":"OD/HP mismatch"});continue
                try:
                    if positive_evidence is None:
                        sim,clock=rejudge(path,index,shape,e,t,score,timeline,judge,root=root)
                    else:
                        sim,clock=positive_evidence.run(rejudge,path,index,shape,e,t,score,timeline,judge,root=root,input_sha=replay_sha)
                    metric="accuracy_v1_percent" if e["side"]=="rc" else "accuracy_v2_percent"
                    acc=sim[metric]/100
                    c=credit(e,acc)
                    if c is None: counts["below_course_window"]+=1;continue
                    local=public_practice_eligible(e)
                    scope=((LOCAL_RATE_SCOPE if rate_proof is not None else LOCAL_PRACTICE_SCOPE) if local else
                           "local_reform_rate_candidate" if rate_proof is not None else
                           "unconfirmed_catalog_candidate" if e["registration"] not in REGISTERED else
                           "local_etterna_equivalent" if relation=="local_simfile_geometry" else "registered_osu_geometry")
                    if local:
                        c["status"]="local_practice_clear" if c["status"]=="verified_clear" else "local_practice_near_clear"
                    elif scope in ("unconfirmed_catalog_candidate","local_reform_rate_candidate"):
                        c["status"]="candidate_clear" if c["status"]=="verified_clear" else "candidate_near_clear"
                    extra=({"rate_equivalence":rate_proof,
                            "relative_rate":t["rate"]/rate_proof["required_original_rate"]} if rate_proof is not None else {})
                    provenance={k:e[k] for k in ("beatmapset_id","pack_metadata_sha256") if k in e}
                    results.append(dict(c,**extra,**provenance,verified_registry_credential=(e["registration"] in REGISTERED and rate_proof is None and c["status"]=="verified_clear"),
                        ordinary_simulation_reproduced=True,score_key=key,chart_key=t["chart_key"],variant_key=variant,
                        played_rate=t["rate"],ordinary_od=t["od"],reference_od=e["reference_od"],
                        reference_hp=e["reference_hp"],native_hp=shape.hp,source_sha256=t["file_sha256"],
                        input_sha256=replay_sha,beatmap_id=e["beatmap_id"],course_name=e["name"],
                        kind=e["kind"],side=e["side"],skillset=e.get("skillset"),registration=e["registration"],
                        identity_relation=relation,credential_scope=scope,
                        reference_sha256=e["reference_sha256"],note_fingerprint=e["note_fingerprint"],
                        clock=clock,simulation=sim,player_dan_credit=None))
                except (OSError,ValueError,TypeError,KeyError,ArithmeticError,StopIteration,EOFError,zlib.error) as exc:
                    pending.append({"score_key":key,"beatmap_id":e["beatmap_id"],"reason":str(exc)})
        except (OSError,ValueError,TypeError,KeyError,ArithmeticError,StopIteration,EOFError,zlib.error) as exc:
            counts[str(exc)]+=1
    if sha(profile.read_bytes())!=profile_hash: raise ValueError("profile changed during audit")
    best={}
    for c in sorted(results,key=lambda c:(-c["course_raw_dan"],-c["accuracy"],c["score_key"])):
        best.setdefault(c["beatmap_id"],c)
    return {"policy":"independent_verified_clears_v1","upstream_revision":REV,
            "ordinary_ratings_modified":False,"player_dan_credit":None,
            "profile_scores":len(scores),"native_profile_sha256":profile_hash,
            "eligible_full_rate_candidates":len(eligible),
            "excluded_ambiguous_variants":sum(t.get("status")=="simulated_ambiguous_variant" for t in scores.values()),
            "scan":scan,"profile_issues":issues,"recognized_installed_noteskins":list(noteskins),"audit_counts":dict(counts),"pending":pending,
            "all_qualifying_attempts":results,"best_per_reference":list(best.values()),
            **({"negative_match_cache":negative.metrics()} if negative is not None else {})}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("report",type=Path);p.add_argument("--root",type=Path,required=True)
    p.add_argument("--profile",type=Path,required=True)
    p.add_argument("--references",type=Path,required=True)
    p.add_argument("--upstream",type=Path,required=True)
    p.add_argument("--source-dir",type=Path,action="append")
    p.add_argument("--download",action="store_true")
    p.add_argument("--discover-practice",action="store_true",help="include public pack candidates, never registry credentials")
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    report,digest=load_report(a.report)
    roots=a.source_dir or [a.root/"Songs"]
    if any(not x.is_dir() for x in roots): p.error("invalid source directory")
    refs,loaded,errors=index_references(a.references,download=a.download,discover_practice=a.discover_practice)
    from .replay_judge import ReplayJudge
    if refs:
        with ReplayJudge(a.upstream) as judge:
            result=evaluate(report,a.root,a.profile,roots,refs,judge)
    else:
        result={"policy":"independent_verified_clears_v1","ordinary_ratings_modified":False,
                "player_dan_credit":None,"status":"reference_data_unavailable",
                "all_qualifying_attempts":[],"best_per_reference":[]}
    result.update(source_report_sha256=digest,reference_catalog=loaded,reference_errors=errors,
                  catalog_complete=False)
    with a.output.open("x",encoding="utf-8") as f: json.dump(result,f,indent=2,allow_nan=False)
    print(json.dumps({"references_loaded":len(loaded),"reference_errors":len(errors),
                      "qualifying_attempts":len(result["all_qualifying_attempts"]),
                      "best_per_reference":len(result["best_per_reference"])},indent=2))


if __name__=="__main__":
    main()
