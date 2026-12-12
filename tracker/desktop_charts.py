"""Local library and bounded, on-demand WebP artwork for the desktop read model."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import warnings
from .charts import resolve_path

LIBRARY_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS library(chart_id TEXT PRIMARY KEY, chart_key TEXT NOT NULL, title TEXT NOT NULL, pack TEXT, dominant TEXT, msd REAL, search TEXT NOT NULL, source TEXT NOT NULL, payload TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS play_charts(score_key TEXT PRIMARY KEY REFERENCES plays(score_key), chart_id TEXT NOT NULL REFERENCES library(chart_id))",
    "CREATE INDEX IF NOT EXISTS library_msd ON library(msd,chart_id)",
    "CREATE INDEX IF NOT EXISTS play_charts_id ON play_charts(chart_id,score_key)",
)
CACHE_LIMIT = 250 * 1024 * 1024
MAX_SOURCE = 32 * 1024 * 1024
MAX_PIXELS = 24_000_000
SIZES = {"small": (360, 120, 70), "large": (960, 540, 80)}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}

def local_simfile(root, value):
    root = Path(root).resolve()
    songs = root / "Songs"
    try:
        p = resolve_path(root, value).resolve(strict=True)
        if songs.resolve() != songs or not p.is_relative_to(songs) or not p.is_file():
            return None
        return p
    except (OSError, ValueError, RuntimeError):
        return None

class LibraryResolver:
    """Publication-scoped path memo, never persisted across updates.

    Resolve root and Songs once. Every distinct filename still receives
    the same strict existence, containment and regular-file checks.
    """
    def __init__(self,root):
        self.root=Path(root).resolve()
        self.songs=self.root/"Songs"
        self.paths={}
        self.identities={}
        self.hits=0
        self.checks=0
        self.songs_safe=None

    def source(self,value):
        if value in self.paths:
            self.hits+=1
            return self.paths[value]
        self.checks+=1
        result=None
        try:
            p=resolve_path(self.root,value).resolve(strict=True)
            if self.songs_safe is None:
                self.songs_safe=self.songs.resolve()==self.songs
            if self.songs_safe and p.is_relative_to(self.songs) and p.is_file():
                result=p
        except (OSError,ValueError,RuntimeError):
            pass
        self.paths[value]=result
        return result

    def identity(self,row):
        key=(row.get("path"),row.get("key"),row.get("name"),row.get("description"))
        if key in self.identities:
            self.hits+=1
            return self.identities[key]
        p=self.source(row.get("path"))
        result=None
        if p is not None and row.get("key"):
            rel=p.relative_to(self.root).as_posix()
            identity=json.dumps([row["key"],rel,row.get("name"),row.get("description")],ensure_ascii=True)
            result=(hashlib.sha256(identity.encode()).hexdigest(),rel)
        self.identities[key]=result
        return result

def library_identity(root,row):
    return LibraryResolver(root).identity(row)

def library_rows(root,native,msd_at_rate,*,resolver=None):
    resolver=resolver if resolver is not None else LibraryResolver(root)
    seen = {}
    for group in native.values():
        for row in group:
            source = resolver.identity(row)
            if source is None:
                continue
            cid, rel = source
            values = msd_at_rate(row.get("msd"), 1.0)
            axes = {k:v for k,v in (values or {}).items() if k != "Overall"}
            dominant = max(axes, key=axes.get) if axes and max(axes.values()) > 0 else None
            parts = Path(rel).parts
            pack = parts[1] if len(parts) >= 4 else None
            data = {"chart_id":cid,"chart_key":row["key"],"title":row.get("title") or "(unknown chart)",
                    "artist":row.get("artist"),"charter":row.get("charter") or row.get("song_credit"),
                    "difficulty":row.get("name") or row.get("description"),"pack":pack,
                    "msd":values["Overall"] if values else None,"msds":values,"dominant":dominant}
            search = " ".join(str(data[k]) for k in ("title","artist","charter","difficulty","pack") if data[k]).casefold()
            record=(cid,row["key"],data["title"],pack,dominant,data["msd"],search,rel,json.dumps(data,ensure_ascii=True,allow_nan=False))
            if cid in seen and seen[cid] != record:
                seen[cid] = None
            else:
                seen[cid] = record
    return [r for r in seen.values() if r is not None]

def page_args(args):
    limit, offset = args.get("limit",30),args.get("offset",0)
    if type(limit) is not int or type(offset) is not int or not 1<=limit<=100 or not 0<=offset<=10_000_000:
        raise ValueError("Invalid page")
    return limit,offset

def chart_id(args):
    v=args.get("chart_id")
    if not isinstance(v,str) or re.fullmatch("[0-9a-f]{64}",v) is None:
        raise ValueError("Invalid chart identity")
    return v

def msd_bounds(args):
    import math
    lo,hi=args.get("min_msd"),args.get("max_msd")
    for v in (lo,hi):
        if v is not None and (type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1000):
            raise ValueError("MSD bounds must be numbers between 0 and 1000")
    if lo is not None and hi is not None and lo>hi:raise ValueError("Minimum MSD exceeds maximum")
    return lo,hi

def within_msd(value,bounds):
    lo,hi=bounds
    if lo is None and hi is None:return True
    return value is not None and (lo is None or value>=lo) and (hi is None or value<=hi)

def library_analysis_policy_digest(path):
    # Query-only chart_page changes must not invalidate existing Dan results.
    # Preserve the exact 6N.1–6N.6 namespace when the reviewed calculation
    # code is unchanged, including Windows CRLF checkouts. Future changes to
    # the calculation code generate a new digest, while query changes do not.
    raw=Path(path).read_bytes()
    normalized=raw.replace(b"\r\n",b"\n")
    start=normalized.find(b"def chart_page(db,args):")
    end=normalized.find(b"def main():",start)
    if start<0 or end<0:return hashlib.sha256(raw).hexdigest()
    core=hashlib.sha256(normalized[:start]+normalized[end:]).hexdigest()
    if core=="2d55635de42814992f5dc4c7fb1781e6a1364ce527deda7679b78f2de6eca261":
        return "2d1517fd3082743240961dae160d58efe52e7f004ed2b9583153f164d8634124" if b"\r\n" in raw else "5c9f54617f37a51bb86a49e4ed31fb8ba92df9389c4ae9af5ce777a4c40c6a78"
    return core

def library_query(db,args):
    limit,offset=page_args(args)
    query=args.get("query","")
    skill=args.get("skill","Overall")
    played=args.get("played","all")
    sort=args.get("sort","msd")
    direction=args.get("direction","desc")
    if not isinstance(query,str) or len(query)>300 or skill not in ("Overall","Stream","Jumpstream","Handstream","Stamina","JackSpeed","Chordjack","Technical") or played not in ("all","played","unplayed") or sort not in ("msd","title","plays") or direction not in ("asc","desc"):
        raise ValueError("Invalid library filter")
    lo,hi=msd_bounds(args)
    where=[];params=[]
    if lo is not None:where.append("c.msd>=?");params.append(lo)
    if hi is not None:where.append("c.msd<=?");params.append(hi)
    for token in query.casefold().split():
        where.append("instr(c.search,?)>0");params.append(token)
    if skill!="Overall":
        where.append("c.dominant=?");params.append(skill)
    if played!="all":
        where.append("EXISTS(SELECT 1 FROM play_charts pc WHERE pc.chart_id=c.chart_id)" if played=="played" else "NOT EXISTS(SELECT 1 FROM play_charts pc WHERE pc.chart_id=c.chart_id)")
    base=" FROM library c"+(" WHERE "+" AND ".join(where) if where else "")
    total=db.execute("SELECT count(*)"+base,params).fetchone()[0]
    # Rank narrow library keys; count linked plays only for the selected page
    # unless the requested ordering itself depends on that count.
    count="(SELECT count(*) FROM play_charts pc WHERE pc.chart_id=c.chart_id)"
    field={"msd":"c.msd","title":"c.title COLLATE NOCASE","plays":count}[sort]
    key_order=field+" IS NULL,"+field+" "+direction+",c.chart_id"
    order="p.sort_value IS NULL,p.sort_value"+(" COLLATE NOCASE" if sort=="title" else "")+" "+direction+",p.chart_id"
    page="WITH page AS (SELECT c.chart_id,"+field+" AS sort_value"+base+" ORDER BY "+key_order+" LIMIT ? OFFSET ?)"
    linked="p.sort_value" if sort=="plays" else count
    rows=db.execute(page+" SELECT c.payload,"+linked+" FROM page p JOIN library c ON c.chart_id=p.chart_id ORDER BY "+order,params+[limit,offset])
    return {"items":[dict(json.loads(r[0]),plays=r[1]) for r in rows],"total":total,"limit":limit,"offset":offset}

def history_query(db,args):
    cid=chart_id(args);limit,offset=page_args(args)
    sort=args.get("sort","date")
    col={"date":"date_time","wife":"wife","ssr":"ssr","dan":"dan","msd":"msd"}.get(sort)
    if col is None:raise ValueError("Invalid history sort")
    base=" FROM play_charts pc JOIN plays p ON p.score_key=pc.score_key WHERE pc.chart_id=?"
    total=db.execute("SELECT count(*)"+base,(cid,)).fetchone()[0]
    rows=db.execute("SELECT p.payload"+base+" ORDER BY p."+col+" IS NULL,p."+col+" DESC,p.score_key LIMIT ? OFFSET ?",(cid,limit,offset))
    return {"items":[json.loads(r[0]) for r in rows],"total":total,"limit":limit,"offset":offset}

def source_image(root, source):
    sim=local_simfile(root, source)
    if sim is None:return None
    folder=sim.parent
    # Read only a bounded header; no script execution or dynamic backgrounds.
    with sim.open("rb") as stream:
        header=stream.read(1024*1024).decode("utf-8-sig",errors="replace")
    candidates=[]
    if sim.suffix.lower()==".osu":
        section=re.search(r"(?ims)^\[Events\]\s*(.*?)(?=^\[|\Z)",header)
        if section:
            candidates.extend(re.findall(r'(?m)^\s*0\s*,\s*0\s*,\s*"([^"\r\n]+)"',section[1]))
    else:
        for tag in ("BACKGROUND","BANNER","JACKET"):
            m=re.search(r"(?im)^\s*#"+tag+r"\s*:\s*([^;]+);",header)
            if m:candidates.append(m[1].strip())
    for name in candidates:
        try:
            raw=Path(name.replace("\\","/"))
            if raw.is_absolute() or raw.drive or ".." in raw.parts:continue
            p=(folder/raw).resolve(strict=True)
            if not p.is_relative_to(folder) or not p.is_file() or p.suffix.lower() not in IMAGE_SUFFIXES:continue
            if 0<p.stat().st_size<=MAX_SOURCE:return p
        except (OSError,ValueError,RuntimeError):continue
    return None

def prune(cache, keep, limit=CACHE_LIMIT):
    entries=[]
    for p in cache.glob("*.webp"):
        try:
            if p.is_symlink() or not re.fullmatch(r"[0-9a-f]{64}\.webp",p.name):continue
            s=p.stat();entries.append((s.st_mtime,s.st_size,p))
        except OSError:continue
    total=sum(s for _,s,_ in entries)
    for _,size,p in sorted(entries):
        if total<=limit:break
        if p==keep:continue
        try:p.unlink();total-=size
        except OSError:pass

def artwork(root, cache, source, size, *, cache_limit=CACHE_LIMIT):
    if size not in SIZES:raise ValueError("Invalid image size")
    if not root:return None
    try:
        from PIL import Image, ImageOps
        src=source_image(Path(root).resolve(),source)
        if src is None:return None
        stat=src.stat()
        identity=json.dumps([str(src),stat.st_size,stat.st_mtime_ns,size,SIZES[size],"v1"])
        key=hashlib.sha256(identity.encode()).hexdigest()
        cache=Path(cache);cache.mkdir(parents=True,exist_ok=True)
        if cache.is_symlink():return None
        dest=cache/(key+".webp")
        if dest.is_symlink():return None
        if not dest.is_file():
            w,h,q=SIZES[size]
            with warnings.catch_warnings():
                warnings.simplefilter("error",Image.DecompressionBombWarning)
                with Image.open(src) as im:
                    if im.width*im.height>MAX_PIXELS:return None
                    im=ImageOps.exif_transpose(im).convert("RGB")
                    im.thumbnail((w,h),Image.Resampling.LANCZOS)
                    with tempfile.NamedTemporaryFile(dir=cache,suffix=".tmp",delete=False) as stream:
                        tmp=Path(stream.name)
                    try:
                        im.save(tmp,format="WEBP",quality=q,method=3)
                        if (src.stat().st_size,src.stat().st_mtime_ns)!=(stat.st_size,stat.st_mtime_ns):return None
                        os.replace(tmp,dest)
                    finally:tmp.unlink(missing_ok=True)
            prune(cache,dest,cache_limit)
        if dest.stat().st_size>2*1024*1024:return None
        os.utime(dest,None)
        return "data:image/webp;base64,"+base64.b64encode(dest.read_bytes()).decode("ascii")
    except (ImportError,OSError,ValueError,RuntimeError,Warning):
        return None
    except Exception as exc:
        # Pillow's DecompressionBombError is not an OSError.
        if type(exc).__name__ == "DecompressionBombError":return None
        raise


def compare_dan_score(play,verdict,sha):
    """Compare only same linked source hash, exact rate (checked by caller)
    and OD, non-Hybrid validated score evidence. No player credit comparison."""
    if play.get("status")!="simulated" or play.get("category") not in ("rice","ln"):return "uncomparable","Not a resolved single-family simulation"
    variant=play.get("variant_key")
    if not isinstance(variant,str) or not re.fullmatch(r"V1:[0-9a-f]{64}:(?:single|[0-9]+)",variant) or variant.split(":")[1]!=sha:return "uncomparable","Score source hash differs or unavailable"
    if play.get("od")!=verdict.get("od"):return "uncomparable","Reference OD differs"
    cat=play["category"];side="rc" if cat=="rice" else "ln"
    if side not in (play.get("dan_sides") or []):return "uncomparable","No validated side evidence"
    actual=((play.get("dan_detail") or {}).get(side) or {}).get("raw")
    raw=(verdict.get(cat) or {}).get("raw_dan")
    import math
    if type(actual) not in (int,float) or not math.isfinite(actual):return "uncomparable","Missing score raw Dan"
    if verdict.get("category")!=cat:return "mismatch","Category differs"
    if type(raw) not in (int,float) or not math.isfinite(raw):return "uncomparable","Missing library raw Dan"
    if abs(actual-raw)>1e-6:return "mismatch","Raw Dan differs"
    if cat=="rice":
        score_tiles=play.get("dan_tiles") or []
        chart_tiles=verdict.get("tiles") or []
        if not score_tiles or not chart_tiles:return "raw_only","Raw Dan agrees; tiles unavailable"
        if score_tiles!=chart_tiles:return "mismatch","Rice tiles differ"
    return "match","Raw Dan and available applicable tiles agree"

def library_parity(dbpath,db,args):
    """Bounded read-only audit, using current exact source hashes.
    Source linkage is the published library identity, not a new replay proof."""
    from collections import Counter
    from contextlib import closing
    import sqlite3
    from .desktop_library_analysis import folder,config_root,namespace,APP
    from .state import file_digest
    limit=args.get("limit",80)
    if type(limit) is not int or not 1<=limit<=100:raise ValueError("Audit sample limit must be 1–100")
    config,root=config_root(dbpath);path=folder(dbpath)/"library.db"
    out={"sample_limit":limit,"counts":{},"rows":[],"reason":None,"comparable":0}
    if not path.is_file():return dict(out,reason="Run Library Analysis first")
    ns=namespace(config)
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=5)) as conn:
        if conn.execute("PRAGMA application_id").fetchone()[0]!=APP:raise ValueError("Invalid library analysis DB")
        meta=dict(conn.execute("SELECT key,value FROM meta"))
        if meta.get("root")!=str(root) or meta.get("namespace")!=ns:return dict(out,reason="No current library analysis namespace")
        conn.execute("BEGIN")
        seen=set();hashes={};counts=Counter()
        for cid,source,payload in db.execute("SELECT pc.chart_id,c.source,p.payload FROM play_charts pc JOIN plays p ON p.score_key=pc.score_key JOIN library c ON c.chart_id=pc.chart_id WHERE p.status='simulated' ORDER BY p.date_time DESC,p.score_key"):
            p=json.loads(payload);rate=p.get("rate")
            if p.get("category") not in ("rice","ln") or type(rate) not in (int,float) or not 0.7<=rate<=2:continue
            integer=round(rate*100)
            if abs(integer/100-rate)>1e-9 or not 70<=integer<=200 or integer%5:continue
            key=(cid,integer)
            if key in seen:continue
            row=conn.execute("SELECT r.sha,r.payload FROM results r JOIN active a ON a.id=r.id AND a.sha=r.sha JOIN inventory i ON i.id=r.id WHERE r.id=? AND r.rate=? AND r.namespace=? AND i.source=?",(cid,integer,ns,source)).fetchone()
            if not row:continue
            # An older play may match the current source when a newer one does
            # not. Only consume the sample after exact source confirmation.
            try:
                if source not in hashes:
                    src=local_simfile(root,source)
                    hashes[source]=file_digest(src) if src else None
                if hashes[source]!=row[0]:continue
            except (OSError,ValueError):continue
            v=json.loads(row[1]);state,reason=compare_dan_score(p,v,row[0])
            if state=="uncomparable":continue
            seen.add(key);counts[state]+=1
            side="rc" if p["category"]=="rice" else "ln"
            out["rows"].append({"title":p["title"],"chart_id":cid,"rate":rate,"category":p["category"],
               "score_key":p["score_key"],"score_raw":p["dan_detail"][side]["raw"],
               "library_raw":(v.get(p["category"]) or {}).get("raw_dan"),
               "score_tiles":p.get("dan_tiles") or [],"library_tiles":v.get("tiles") or [],
               "state":state,"reason":reason})
            if len(out["rows"])>=limit:break
        out["counts"]=dict(counts);out["comparable"]=len(out["rows"])
        if not out["comparable"]:out["reason"]="No overlapping resolved single-family scores at analyzed rates and matching source/OD"
    return out


# 6N.8 / 6N.9 — local recommendation presentation, never score mutation.
RECOMMEND_POLICY="personal-recommendations-v5"
HIGHER_RATE_MIN_PREVIOUS={"native":.96,"rc":.98,"ln":.97}
HIGHER_RATE_MIN_ESTIMATE=.95

def higher_rate_min_previous(a):
    return HIGHER_RATE_MIN_PREVIOUS["native" if a["mode"]=="native" else "ln" if a["pool"]=="ln" else "rc"]
TRAINING_BANDS={
    "native":{"comfortable":(-1.5,-.5),"progressive":(.1,1.2),"challenge":(1.25,2.)},
    "dan":{"comfortable":(-1.5,-1.),"progressive":(.1,.5),"challenge":(.75,1.)}
}
RECOMMEND_LIMIT=200
DAN_TRAINING_POOLS=("rc","ln","speed","stamina","jack","tech","hybrid_rc","hybrid_ln")

def recommend_options(args):
    from .desktop_insights import SKILLS
    allowed={"tab","mode","pool","level","rate","min_rate","max_rate","min_increase","max_increase","played","pb_mode","query","limit","offset","gain_depth","gain_model","gain_geometry","expected_distribution","expected_depth","expected_group"}
    if set(args)-allowed:raise ValueError("Invalid recommendation options")
    mode=args.get("mode","native")
    a=dict(tab="training",mode=mode,pool="Overall" if mode=="native" else "rc",
           level="progressive",min_rate=100,max_rate=100,min_increase=5,max_increase=15,
           played="all",pb_mode="same",query="",limit=20,offset=0)
    if "rate" in args and ("min_rate" in args or "max_rate" in args):raise ValueError("Use a rate or a rate interval, not both")
    if "rate" in args:a.update(min_rate=args["rate"],max_rate=args["rate"])
    a.update({k:v for k,v in args.items() if k!="rate"})
    page_args(a)
    if (a["tab"] not in ("training","pb","ssr_gain","dan_gain") or mode not in TRAINING_BANDS
        or a["pool"] not in (("Overall",*SKILLS) if mode=="native" else DAN_TRAINING_POOLS)
        or a["level"] not in ("comfortable","progressive","challenge")
        or a["played"] not in ("all","played","unplayed")
        or a["pb_mode"] not in ("same","faster")
        or any(type(a[k]) is not int or a[k]%5 for k in ("min_rate","max_rate","min_increase","max_increase"))
        or not 70<=a["min_rate"]<=a["max_rate"]<=200
        or not 5<=a["min_increase"]<=a["max_increase"]<=15
        or not isinstance(a["query"],str) or len(a["query"])>300):
        raise ValueError("Invalid recommendation filter")
    if a["tab"]=="ssr_gain" and mode!="native" or a["tab"]=="dan_gain" and mode!="dan":raise ValueError("Gain category requires its own rating system")
    if "gain_depth" in a and (a["tab"]!="ssr_gain" or a["gain_depth"] not in ("quick","deep")):raise ValueError("Invalid native gain depth")
    if "gain_model" in a and (a["tab"]!="ssr_gain" or a["gain_model"] not in ("dominant","selected","hybrid","expected")):raise ValueError("Invalid native gain model")
    if "gain_geometry" in a and (a["tab"]!="ssr_gain" or a["gain_geometry"] not in ("auto","exact")):raise ValueError("Invalid native gain geometry policy")
    if a.get("gain_model") in ("hybrid","expected") and a["pool"]!="Overall":raise ValueError("Hybrid and Expected Gain support Overall only")
    if "expected_group" in a and (a.get("gain_model")!="expected" or type(a["expected_group"]) is not bool):raise ValueError("Invalid Expected Gain grouping")
    if "expected_distribution" in a or "expected_depth" in a:
        if a.get("gain_model")!="expected" or a.get("expected_distribution","logit") not in ("global","logit","local_recent") or a.get("expected_depth","adaptive") not in ("quick","balanced","deep","adaptive"):
            raise ValueError("Invalid Expected Gain options")
    if a["tab"] in ("pb","dan_gain") and mode=="dan" and a["pool"].startswith("hybrid"):
        raise ValueError("Hybrid PB and gain require separate side validation")
    return a

def recommendation_difficulty(chart,a):
    from .desktop_insights import model_number
    pool=a["pool"]
    if a["mode"]=="native":
        if pool!="Overall" and chart.get("dominant")!=pool:return None
        value=(chart.get("msds") or {}).get(pool)
        return value if model_number(value) and value>0 else None
    v=chart.get("analysis") or {};cat=v.get("category")
    side="ln" if pool in ("ln","hybrid_ln") else "rice"
    if side not in (v.get("candidate_sides") or []):return None
    if pool.startswith("hybrid"):
        # The chart engine exposes a primary verdict, not an independently
        # validated secondary Hybrid performance model.
        if cat!="hybrid" or (v.get("primary") or {}).get("family")!=side:return None
    else:
        if cat!=side:return None
        if pool not in ("rc","ln"):
            tiles=v.get("tiles") or []
            if not tiles or tiles[0]!=pool:return None
    half=v.get("primary") or {}
    if half.get("family")!=side:return None
    raw=half.get("raw_dan")
    return raw if model_number(raw) else None

def training_recommendation(chart,a,pool):
    from .desktop_insights import estimate_personal
    anchor=pool.get("anchor")
    if anchor is None:return None
    difficulty=recommendation_difficulty(chart,a)
    if difficulty is None:return None
    lower,upper=TRAINING_BANDS[a["mode"]][a["level"]]
    delta=difficulty-anchor
    # Both endpoints are inclusive; gaps between bands are intentional.
    if not lower-1e-9<=delta<=upper+1e-9:return None
    midpoint=(lower+upper)/2
    estimate=None if a["pool"].startswith("hybrid") else estimate_personal(pool,difficulty,chart["analysis_rate"])
    return {"chart":chart,"difficulty":difficulty,"anchor":anchor,"delta":delta,"estimate":estimate,
            "reason":"training_"+a["level"],"pb":None,
            "_rank":(abs(delta-midpoint),0 if estimate else 1,chart.get("plays",0),chart["chart_id"])}

def score_source_sha(p):
    v=p.get("variant_key")
    return v.split(":")[1] if isinstance(v,str) and re.fullmatch(r"V1:[0-9a-f]{64}:(?:single|[0-9]+)",v) else None

def pb_evidence(p,chart,a,sha):
    from .desktop_insights import clean_model_score,model_number,model_dan_accuracy
    if not clean_model_score(p) or score_source_sha(p)!=sha:return None
    if a["mode"]=="native":
        wife=p.get("wife");ssr=p.get("ssr")
        if not model_number(wife) or not 0<=wife<=1 or not model_number(ssr) or ssr<=0:return None
        if a["pool"]!="Overall" and p.get("dominant")!=a["pool"]:return None
        return wife
    v=chart.get("analysis") or {};side="ln" if a["pool"]=="ln" else "rc"
    cat="ln" if side=="ln" else "rice"
    if p.get("category")!=cat or p.get("od")!=v.get("od"):return None
    if a["pool"] not in ("rc","ln"):
        tiles=p.get("dan_tiles") or []
        if not tiles or tiles[0]!=a["pool"]:return None
    return model_dan_accuracy(p,side)

def increase_allowed(base_rate,target_rate,a):
    return a["min_increase"]/100-1e-9<=target_rate-base_rate<=a["max_increase"]/100+1e-9

def pb_recommendation(chart,a,pool,plays,sha,as_of):
    from .desktop_insights import estimate_personal,timestamp
    difficulty=recommendation_difficulty(chart,a)
    if difficulty is None:return None
    rate=chart["analysis_rate"]
    estimate=estimate_personal(pool,difficulty,rate)
    # A PB target needs evidence at the candidate difficulty and rate band.
    # Training can use an anchor alone, PB cannot extrapolate an accuracy.
    if not estimate:return None
    target=estimate["median"]
    same=[];lower=[]
    for p in plays:
        accuracy=pb_evidence(p,chart,a,sha)
        if accuracy is None:continue
        item=(accuracy,p)
        if abs(p["rate"]-rate)<1e-9:same.append(item)
        elif increase_allowed(p["rate"],rate,a):lower.append(item)
    if a["pb_mode"]=="same":
        if not same:return None
        acc,best=max(same,key=lambda x:(x[0],x[1].get("date_time") or "",x[1]["score_key"]))
        gain=target-acc
        if gain<.005-1e-9:return None
        reason="improve_accuracy"
        # Rank by attainable improvement, support and age rather than raw chart difficulty.
        rank=-gain
    else:
        # Never label a known target-rate score a new rate PB. A lower-rate
        # full performance must be strong and the target empirically supported.
        if any(abs(p["rate"]-rate)<1e-9 for p in plays if type(p.get("rate")) in (int,float)) or not lower or target<HIGHER_RATE_MIN_ESTIMATE-1e-9:return None
        lower=[x for x in lower if x[0]>=higher_rate_min_previous(a)-1e-9]
        if not lower:return None
        acc,best=max(lower,key=lambda x:(x[1]["rate"],x[0],x[1]["score_key"]))
        gain=None;reason="higher_rate";rank=-(target-HIGHER_RATE_MIN_ESTIMATE)
    stamp=timestamp(best.get("date_time"));reference=timestamp(as_of)
    age=max(0,(reference-stamp).days) if reference and stamp else None
    return {"chart":chart,"difficulty":difficulty,"anchor":pool.get("anchor"),
            "delta":None if pool.get("anchor") is None else difficulty-pool["anchor"],"estimate":estimate,
            "reason":reason,"pb":{"score_key":best["score_key"],"rate":best["rate"],"accuracy":acc,
                "date_time":best.get("date_time"),"age_days":age,"attempts":len(same) if same else len(lower),
                "gain":gain},"_rank":(rank,-estimate["maps"],-(age or 0),chart["chart_id"])}

def recommendation_inventory(dbpath,root,config,min_rate,max_rate):
    """Only read the existing chart cache, no engine calls or database writes."""
    from contextlib import closing
    import sqlite3
    from .desktop_library_analysis import folder,namespace,APP
    path=folder(dbpath)/"library.db";data={};results={};ready=False
    if not path.is_file():return data,results,ready
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=5)) as conn:
        if conn.execute("PRAGMA application_id").fetchone()[0]!=APP:raise ValueError("Invalid library DB")
        conn.execute("BEGIN")
        meta=dict(conn.execute("SELECT key,value FROM meta"))
        if meta.get("root")!=str(root):return data,results,ready
        data={cid:(source,raw) for cid,source,raw in conn.execute("SELECT id,source,raw_msd FROM inventory")}
        try:ns=namespace(config)
        except (OSError,ValueError,KeyError):ns=None
        if ns is not None and meta.get("namespace")==ns:
            ready=True
            results={}
            for cid,rate,source,sha,payload in conn.execute(
                "SELECT r.id,r.rate,i.source,r.sha,r.payload FROM results r JOIN active a ON a.id=r.id AND a.sha=r.sha JOIN inventory i ON i.id=r.id WHERE r.rate BETWEEN ? AND ? AND r.rate%5=0 AND r.namespace=?",(min_rate,max_rate,ns)):
                results.setdefault(cid,{})[rate]=(source,sha,payload)
    return data,results,ready

def recommend(dbpath,db,args):
    from collections import defaultdict
    from .desktop_insights import build_personal_model,estimate_personal
    from .desktop_api import parse_msd_grid,msd_from_grid
    from .desktop_library_analysis import config_root
    from .state import file_digest
    a=recommend_options(args);config,root=config_root(dbpath)
    if a["tab"]=="ssr_gain" and config.get("mina_engine")=="native527":
        from .bundled_runtime import bundle_root
        if bundle_root():raise ValueError("MinaCalc 527 packaging pending; no legacy fallback")
        from scripts.native_mina_desktop_gain import recommend as native_gain
        depth=a.get("gain_depth");model=a.get("gain_model")
        use_live=a.get("gain_geometry","auto")=="auto"
        if model=="expected":
            from scripts.native_mina_expected_adaptive import recommend_expected
            return recommend_expected(dbpath,db,a)
        if depth is None and model is None:return native_gain(dbpath,db,a,use_live_geometry=use_live)
        return native_gain(dbpath,db,a,candidate_budget=96 if depth=="deep" else 24,multichart=True,impact=model not in ("dominant","hybrid"),impact_v2=model=="dominant",impact_v3=model=="hybrid",use_live_geometry=use_live)
    if a.get("gain_depth")=="deep" or a.get("gain_model") in ("dominant","hybrid","expected"):raise ValueError("Deep Analysis and skill-specific/hybrid estimates require experimental MinaCalc 527 in Settings")
    rates=tuple(range(a["min_rate"],a["max_rate"]+1,5))
    rows=[];history=defaultdict(list);key_history=defaultdict(list)
    for payload,cid in db.execute("SELECT p.payload,pc.chart_id FROM plays p JOIN play_charts pc ON p.score_key=pc.score_key"):
        p=json.loads(payload)
        if p.get("library_id")!=cid:continue
        rows.append(p);history[cid].append(p);key_history[p["chart_key"]].append(p)
    model=build_personal_model(rows)
    pool=model[a["mode"]][a["pool"]]
    gain_mode=a["tab"] in ("ssr_gain","dan_gain")
    gain_candidates_total=0
    if gain_mode:
        from .desktop_contributions import SSR_GAIN_LIMIT,DAN_GAIN_LIMIT,gain_candidate
        gain_buffer=4*(SSR_GAIN_LIMIT if a["mode"]=="native" else DAN_GAIN_LIMIT)
    result={"policy":RECOMMEND_POLICY,"items":[],"total":0,"limit":a["limit"],"offset":a["offset"],
            "anchor":pool["anchor"],"anchor_maps":pool["anchor_maps"],"pool_maps":pool["maps"],
            "reason":None,"as_of":model["as_of"],"cap":RECOMMEND_LIMIT,"capped":False,
            "requested_rates":list(rates),"available_rates":[]}
    if a["tab"]=="training" and pool["anchor"] is None:
        return dict(result,reason="Not enough independent recent scores for this skillset or family (at least five required)")
    data,verdicts,dan_ready=recommendation_inventory(dbpath,root,config,a["min_rate"],a["max_rate"])
    if a["mode"]=="dan":
        available={r for group in verdicts.values() for r in group}
        result["available_rates"]=[r for r in rates if r in available]
        if not dan_ready or not available:
            return dict(result,reason="No current Dan results in this interval. Run Library Analysis for the relevant MSD/rate range.")
    else:
        result["available_rates"]=list(rates) if data else [r for r in rates if r==100]
        if not result["available_rates"]:
            return dict(result,reason="Rate inventory not available. Run Library Analysis once, or include 1.00x.")
    resolver=LibraryResolver(root);hashes={};candidates=[];known_keys={p["chart_key"] for p in rows}
    def source_hash(source):
        if source not in hashes:
            path=resolver.source(source)
            try:hashes[source]=file_digest(path) if path else None
            except OSError:hashes[source]=None
        return hashes[source]
    for payload,source,search in db.execute("SELECT payload,source,search FROM library"):
        c=json.loads(payload);cid=c["chart_id"];plays=history.get(cid,[])
        linked=c["chart_key"] in known_keys
        if any(token not in search for token in a["query"].casefold().split()):continue
        if (a["tab"]=="training" or gain_mode) and (a["played"]=="played" and not linked or a["played"]=="unplayed" and linked):continue
        if a["tab"]=="pb" and not plays:continue
        info=data.get(cid);raw=info[1] if info and info[0]==source else None
        grid=parse_msd_grid(raw)
        group=verdicts.get(cid,{})
        best=None
        for r in rates:
            rate=r/100
            evidence=group.get(r)
            if evidence and evidence[0]!=source:evidence=None
            if a["mode"]=="dan" and evidence is None:continue
            if a["tab"]=="pb":
                if a["pb_mode"]=="faster" and any(abs(p["rate"]-rate)<1e-9 for p in key_history[c["chart_key"]] if type(p.get("rate")) in (int,float)):continue
                if not any(abs(p["rate"]-rate)<1e-9 if a["pb_mode"]=="same" else increase_allowed(p["rate"],rate,a) for p in plays):continue
            values=msd_from_grid(grid,rate) if grid is not None else c.get("msds") if r==100 else None
            if values is None:continue
            axes={k:v for k,v in values.items() if k!="Overall" and type(v) in (int,float)}
            dominant=max(axes,key=axes.get) if axes and max(axes.values())>0 else None
            v=json.loads(evidence[2]) if evidence and a["mode"]=="dan" else None
            current=dict(c,msd=values.get("Overall"),msds=values,dominant=dominant,plays=len(plays),
                         analysis_rate=rate,analysis=v,known_chart_key=linked)
            if a["tab"]=="training":
                candidate=training_recommendation(current,a,pool)
            elif gain_mode:
                candidate=gain_candidate(current,a,pool)
            else:
                difficulty=recommendation_difficulty(current,a)
                if difficulty is None or not estimate_personal(pool,difficulty,rate):continue
                sha=source_hash(source)
                if sha is None or a["mode"]=="dan" and sha!=evidence[1]:continue
                candidate=pb_recommendation(current,a,pool,plays,sha,model["as_of"])
            if not candidate:continue
            if gain_mode:
                gain_candidates_total+=1
                candidates.append((candidate,source,evidence))
                if len(candidates)>=2*gain_buffer:
                    candidates.sort(key=lambda x:x[0]["_rank"]);del candidates[gain_buffer:]
                continue
            # Every active rate for this identity shares the current file SHA.
            # Validate training candidates only when shortlisted; PB evidence
            # already requires a current file hash before ranking.
            candidate["_rank"]=(*candidate["_rank"][:-1],abs(r-100),r,candidate["_rank"][-1])
            if best is None or candidate["_rank"]<best[0]["_rank"]:
                best=(candidate,source,evidence)
        if best is not None:candidates.append(best)
    candidates.sort(key=lambda x:x[0]["_rank"])
    if gain_mode:
        from .desktop_contributions import evaluate_gain
        return evaluate_gain(db,root,a,result,candidates[:gain_buffer],resolver,source_hash,gain_candidates_total)
    selected=[];seen=set()
    for item,source,evidence in candidates:
        chart=item["chart"];key=chart["chart_key"]
        if key in seen or resolver.source(source) is None:continue
        if evidence and source_hash(source)==evidence[1]:
            if chart["analysis"] is None:chart["analysis"]=json.loads(evidence[2])
        elif a["mode"]=="dan":continue
        seen.add(key);item.pop("_rank",None);selected.append(item)
        if len(selected)>RECOMMEND_LIMIT:break
    result["capped"]=len(selected)>RECOMMEND_LIMIT
    selected=selected[:RECOMMEND_LIMIT]
    result["total"]=len(selected)
    result["items"]=selected[a["offset"]:a["offset"]+a["limit"]]
    if not selected:result["reason"]="No supported candidates for these filters. Try a different skillset, difficulty level, or rate interval."
    return result
