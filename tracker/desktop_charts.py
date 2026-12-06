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

def library_query(db,args):
    limit,offset=page_args(args)
    query=args.get("query","")
    skill=args.get("skill","Overall")
    played=args.get("played","all")
    sort=args.get("sort","msd")
    direction=args.get("direction","desc")
    if not isinstance(query,str) or len(query)>300 or skill not in ("Overall","Stream","Jumpstream","Handstream","Stamina","JackSpeed","Chordjack","Technical") or played not in ("all","played","unplayed") or sort not in ("msd","title","plays") or direction not in ("asc","desc"):
        raise ValueError("Invalid library filter")
    where=[];params=[]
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
