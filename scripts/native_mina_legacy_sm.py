"""Read-only legacy SM recovery candidate; never edit a source or admit a grid."""
import re
import math
from pathlib import Path
from .native_mina_normalizer import sm_ssc,MAX_BYTES,MAX_ROWS,sub

DISPLAY_TAGS={"TITLE","SUBTITLE","ARTIST","TITLETRANSLIT","SUBTITLETRANSLIT","ARTISTTRANSLIT","CREDIT","GENRE"}
MEDIA_TAGS={"MUSIC","BANNER","BACKGROUND","LYRICSPATH"} # Geometry only: never resolve or open repaired paths.
TAG=re.compile(r"#([A-Za-z0-9_]+)\s*:\s*(.*?);",re.S)
BAD=re.compile(r"[\udc80-\udcff]")

def repair_bgchanges(value):
    # Only the first filename of a conventional beat=file=... record
    # may be repaired. Do not alter beat, rate, flags, effect or delimiters.
    if any(c in value for c in ("#","\\","//")):raise ValueError("Ambiguous BGCHANGES")
    entries=value.split(",");out=[]
    for entry in entries:
        if not BAD.search(entry):out.append(entry);continue
        fields=entry.split("=")
        if not 2<=len(fields)<=11 or not BAD.search(fields[1]) or any(BAD.search(x) for i,x in enumerate(fields) if i!=1):
            raise ValueError("Invalid UTF-8 outside BGCHANGES filename")
        try:beat=float(fields[0])
        except ValueError as exc:raise ValueError("Invalid BGCHANGES beat") from exc
        if not math.isfinite(beat) or not fields[1].strip():raise ValueError("Invalid BGCHANGES filename record")
        fields[1]=BAD.sub("\ufffd",fields[1]);out.append("=".join(fields))
    return ",".join(out)


def safe_sm_text(raw):
    text=raw.decode("utf-8-sig",errors="surrogateescape")
    if "\x00" in text:raise ValueError("NUL in legacy SM")
    # Only repair invalid bytes within recognized display fields. Require
    # unambiguous tag boundaries; never change notes or identity fields.
    def replace(m):
        k,v=m.group(1).upper(),m.group(2)
        if not BAD.search(v):return m.group(0)
        if k=="BGCHANGES":
            return m.group(0)[:m.start(2)-m.start()]+repair_bgchanges(v)+";"
        if k not in DISPLAY_TAGS | MEDIA_TAGS or any(c in v for c in ("#","\\","//")):
            raise ValueError("Invalid UTF-8 in structural or ambiguous SM tag: "+k)
        return m.group(0)[:m.start(2)-m.start()]+BAD.sub("\ufffd",v)+";"
    clean=TAG.sub(replace,text)
    if BAD.search(clean):raise ValueError("Invalid UTF-8 outside display tags")
    return clean

def recover_sm(path,index):
    path=Path(path)
    if path.suffix.lower()!=".sm" or path.stat().st_size>MAX_BYTES:raise ValueError("Unsupported legacy source")
    raw=path.read_bytes()
    text=safe_sm_text(raw)
    masks,timing=sm_ssc(text,"sm",index,emulate_cache=True)
    rows=[r for r in sorted(masks) if timing.judgable(r)]
    if not rows or len(rows)>MAX_ROWS:raise ValueError("Native row count out of bounds")
    absolute=[[r,masks[r],t] for r,t in zip(rows,timing.elapsed(rows))]
    origin=absolute[0][2]
    serialized=[[m,sub(t,origin)] for _,m,t in absolute if m]
    if not serialized or any(not 0<=t<=3600 for _,t in serialized) or any(b[1]<a[1] for a,b in zip(serialized,serialized[1:])):
        raise ValueError("Invalid serialized native times")
    if raw!=path.read_bytes():raise ValueError("Source changed during normalization")
    return serialized
