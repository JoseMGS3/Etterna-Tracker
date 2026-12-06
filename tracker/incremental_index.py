"""Incremental file inventory and staged candidate lookup.

An indexed key is a search hint, never historical replay evidence.
SM/SSC native keys come from Etterna's cache; uncached SM/SSC geometry
is inventoried but not assigned a guessed native key.
"""
from collections import Counter,defaultdict
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import time

from .incremental_store import digest,stat_token,file_hash,io_path,plain_path,canonical_path
from .charts import Chart,normalize
from .replay_discovery import KEY_POLICY,osu_key_candidates
from .replay_osu_clock import sections

EXT={".sm",".ssc",".osu"}
KEY=re.compile(r"X[0-9a-f]{40}")

def namespace():
    base=Path(__file__).resolve().parent
    return digest([(str(p.relative_to(base)),file_hash(p)) for p in sorted(base.rglob("*.py"))])

def index_namespace():
    base=Path(__file__).resolve().parent
    files=[base/p for p in ("incremental_index.py","incremental_store.py","charts.py",
          "replay_discovery.py","replay_osu_clock.py","replay_geometry.py","replay_clock.py","sm_chartkey.py")]
    files.extend(sorted((base/"vendor").rglob("*.py")))
    return digest([(str(p.relative_to(base)),file_hash(p)) for p in files])

def walk(root,errors,*,directory_tokens=None):
    # No reparse points/symlink traversal; os.walk reports inaccessible dirs.
    def error(e):errors.append(str(e))
    visited=set()
    for base,dirs,files in os.walk(io_path(root),followlinks=False,onerror=error):
        try:
            real=canonical_path(base)
            if real in visited or not real.is_relative_to(root):
                dirs[:]=[];continue
            visited.add(real)
            if directory_tokens is not None:directory_tokens[str(real)]=stat_token(real)
        except OSError as exc:
            errors.append(str(exc));dirs[:]=[];continue
        safe=[]
        for d in dirs:
            p=io_path(Path(base)/d)
            try:
                if not p.is_symlink() and not getattr(p,"is_junction",lambda:False)() and canonical_path(p)==plain_path(p):
                    safe.append(d)
            except OSError as exc:errors.append(str(exc))
        dirs[:]=sorted(safe)
        for name in sorted(files):
            p=Path(base)/name
            if p.suffix.casefold() in EXT and not p.is_symlink():yield plain_path(p)

def parse_file(p,token,isolated):
    from .vendor import chart_loader as loader
    sha=file_hash(p)
    payload={"format":p.suffix.casefold()[1:],"native_keys":{},"difficulties":[]}
    try:
        if p.suffix.casefold()==".osu":
            raw=io_path(p).read_bytes()
            import hashlib
            if hashlib.sha256(raw).hexdigest()!=sha:raise ValueError("OSU changed during read")
            text=raw.decode("utf-8-sig")
            fields=lambda name:dict((k.strip(),v.strip()) for k,v in (s.split(":",1) for s in sections(text).get(name,[]) if ":" in s))
            g,d=fields("General"),fields("Difficulty")
            payload["key_count"]=float(d.get("CircleSize","0")) if g.get("Mode")=="3" else None
            if isolated and payload["key_count"]==4:
                payload["native_keys"]=osu_key_candidates(text)
            payload["isolated_osu"]=isolated
        else:
            data=loader.load_chart_file(io_path(p))
            from .sm_chartkey import candidates
            payload["sm_candidate_keys"],payload["sm_candidate_errors"]=candidates(data)
            for c in data["charts"]:
                # Inventory only; the native resolver selects the difficulty.
                payload["difficulties"].append({k:c.get(k) for k in ("index","stepstype","difficulty","description")})
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,NotImplementedError) as exc:
        payload["parse_error"]=str(exc)
    if stat_token(p)!=token or file_hash(p)!=sha:raise ValueError("source changed during indexing")
    return sha,payload

def scan(store,root,*,native=None,workers=2,strict=False,stop=lambda:False,ns=None,canonical_hints_ready=False,quick=False):
    if not 1<=workers<=4:raise ValueError("index workers must be 1..4")
    start=time.perf_counter();root=canonical_path(root);ns=ns or index_namespace()
    if not io_path(root).is_dir():raise ValueError("scan root must be directory")
    seen=set();errors=[];stats=Counter()
    if native is not None and not canonical_hints_ready:
        canonical_hints=defaultdict(set)
        for path,keys in native.items():
            canonical_hints[str(canonical_path(path,strict=False))].update(keys)
        native=canonical_hints
    # Optional metadata proof for a previously complete root. It includes
    # every visited directory, not merely the directory containing a match.
    import json
    proof_key=digest(["inventory_scope_v1",str(root),ns,None if native is None else
        [(p,sorted(keys)) for p,keys in sorted(native.items()) if Path(p).is_relative_to(root)]]) if quick else None
    def root_rows():
        return list(store.db.execute("SELECT f.path,f.token,f.sha,f.namespace,f.payload FROM files f JOIN roots r ON r.path=f.path WHERE r.root=? ORDER BY f.path",(str(root),)))
    if quick and not strict:
        previous=store.get("inventory_scope",proof_key)
        if previous:
            try:
                rows=root_rows()
                unchanged=digest(rows)==previous["rows_digest"]
                if unchanged:
                    for p,tok in previous["directories"]:
                        if stop():raise KeyboardInterrupt()
                        if list(stat_token(Path(p)))!=tok:unchanged=False;break
                if unchanged:
                    for p,tok,*_ in rows:
                        if stop():raise KeyboardInterrupt()
                        if list(stat_token(Path(p)))!=json.loads(tok):unchanged=False;break
                if unchanged:
                    counts=dict(previous["counts"])
                    counts["files_read"]=0
                    counts["metadata_hits"]=len(rows)
                    counts["quick_scope_reused"]=1
                    return {"root":str(root),"counts":counts,"errors":[],"complete":True,
                            "seconds":round(time.perf_counter()-start,6)}
            except (OSError,ValueError,KeyError,TypeError):
                pass
    directory_tokens={}
    def process(items,pool):
        tasks=[]
        for p in items:
            if stop():raise KeyboardInterrupt()
            try:
                p=canonical_path(p)
                if not p.is_relative_to(root):raise ValueError("source outside root")
                tok=stat_token(p)
                isolated=p.suffix.casefold()==".osu" and sum(x.is_file() for x in io_path(p.parent).iterdir() if x.suffix.casefold()==".osu")==1
                scope=digest([ns,isolated])
                cached=store.file(p,tok,scope)
                if cached and not strict:
                    sha,payload=cached;stats["metadata_hits"]+=1
                    tasks.append((p,tok,scope,(sha,payload),None))
                else:
                    stats["files_read"]+=1
                    tasks.append((p,tok,scope,None,pool.submit(parse_file,p,tok,isolated)))
            except (OSError,ValueError) as exc:errors.append(str(exc))
        with store.db:
            for p,tok,scope,cached,task in tasks:
                if stop():raise KeyboardInterrupt()
                try:
                    sha,payload=cached if task is None else task.result()
                    if stat_token(p)!=tok:raise ValueError("source changed before index publication")
                    # Keep native cache hints separate from independently calculated OSU keys.
                    hints=sorted(native.get(str(p),())) if native is not None else payload.get("native_cache_hints",[])
                    payload=dict(payload,native_cache_hints=hints)
                    smkeys=set(payload.get("sm_candidate_keys",{}))
                    if smkeys:
                        stats["sm_reconstructed_keys"]+=len(smkeys)
                        stats["sm_matching_native_keys"]+=len(smkeys&set(hints))
                        stats["sm_unconfirmed_keys"]+=len(smkeys-set(hints))
                    stats["sm_unsupported_difficulties"]+=len(payload.get("sm_candidate_errors",{}))
                    if task is not None or cached[1]!=payload:
                        store.put_file(p,tok,sha,scope,payload,set(hints)|set(payload["native_keys"])|smkeys)
                    store.mark(root,p);seen.add(str(p));stats["files_seen"]+=1
                    if payload.get("parse_error"):stats["parse_errors"]+=1
                except (OSError,ValueError,TypeError,KeyError,ArithmeticError,IndexError) as exc:errors.append(str(exc))
    with store.job("inventory"),ThreadPoolExecutor(max_workers=workers) as pool:
        if stop():raise KeyboardInterrupt()
        batch=[]
        for p in walk(root,errors,directory_tokens=directory_tokens if quick else None):
            if stop():raise KeyboardInterrupt()
            batch.append(p)
            if len(batch)>=64:process(batch,pool);batch=[]
        if batch:process(batch,pool)
        if stop():raise KeyboardInterrupt()
        # Permission and race errors do not prove absence.
        if quick and not errors:
            try:
                rows=[row for row in root_rows() if row[0] in seen]
                if not (all(stat_token(Path(p))==tok for p,tok in directory_tokens.items()) and
                        all(list(stat_token(Path(p)))==json.loads(tok) for p,tok,*_ in rows)):
                    errors.append("inventory changed during scan")
            except OSError as exc:errors.append(str(exc))
        if not errors:
            with store.db:store.finish_root(root,seen)
            if quick:
                store.put("inventory_scope",proof_key,{"rows_digest":digest(root_rows()),
                    "directories":sorted(directory_tokens.items()),"counts":dict(stats)})
    return {"root":str(root),"counts":dict(stats),"errors":errors,"complete":not errors,
            "seconds":round(time.perf_counter()-start,6)}

def native_hints(index):
    out=defaultdict(set)
    for key,entries in index.items():
        for e in entries:
            if e.stepstype.strip().casefold()=="dance-single" and not e.index_error:
                out[str(canonical_path(e.path,strict=False))].add(key)
    return out

def discover(store,root,scores,index,*,normalizer=normalize,extra_roots=(),deep=False,workers=2,stop=lambda:False,quick=False):
    """Native cache remains authoritative for existing keys.
    Exhaust each selected scope; do not stop at the first matching variant.
    """
    targets={s.chart_key for s in scores if s.chart_key not in index and KEY.fullmatch(s.chart_key)}
    audit={"policy":"incremental_osu_candidates_v1","targets":len(targets),"scans":[],"errors":[]}
    if not targets:return {},audit
    songs=canonical_path(Path(root)/"Songs",strict=False)
    target_packs=defaultdict(set)
    for s in scores:
        if (s.chart_key in targets and s.pack and Path(s.pack).name==s.pack and
            s.pack not in (".","..") and "/" not in s.pack and chr(92) not in s.pack):
            p=songs/s.pack
            if io_path(p).is_dir() and canonical_path(p).is_relative_to(songs):target_packs[s.chart_key].add(canonical_path(p))
    scopes=sorted({p for packs in target_packs.values() for p in packs})
    if deep:
        scopes=[]
        for p in [songs,*map(Path,extra_roots)]:
            p=canonical_path(p)
            if any(p.is_relative_to(base) for base in scopes):continue
            scopes=[base for base in scopes if not base.is_relative_to(p)]
            scopes.append(p)
    ns=index_namespace();hints=native_hints(index)
    for base in dict.fromkeys(scopes):
        audit["scans"].append(scan(store,base,native=hints,workers=workers,stop=stop,ns=ns,canonical_hints_ready=True,quick=quick))
    found=defaultdict(list)
    audit["sm_candidates_unconfirmed"]=[]
    for key in sorted(targets):
        for p in store.lookup(key):
            try:
                if stop():raise KeyboardInterrupt()
                allowed=scopes if deep else target_packs[key]
                if not any(p.is_relative_to(canonical_path(s,strict=False)) for s in allowed):continue
                if p.suffix.casefold()!=".osu":
                    row=store.db.execute("SELECT sha,payload FROM files WHERE path=?",(str(p),)).fetchone()
                    if row:
                        import json
                        candidate=json.loads(row[1]).get("sm_candidate_keys",{}).get(key)
                        if candidate and file_hash(p)==row[0]:
                            audit["sm_candidates_unconfirmed"].append({"chart_key":key,"path":str(p),"sha256":row[0],"indices":candidate,"credit_eligible":False})
                    continue
                if sum(x.is_file() for x in p.parent.iterdir() if x.suffix.casefold()==".osu")!=1:continue
                raw=p.read_bytes();text=raw.decode("utf-8-sig")
                import json,hashlib
                row=store.db.execute("SELECT sha,payload FROM files WHERE path=?",(str(p),)).fetchone()
                # Reuse independently calculated key only for byte-identical
                # source in this completed index scan; no historical inference.
                if not row or hashlib.sha256(raw).hexdigest()!=row[0]:
                    raise ValueError("source differs from current inventory")
                matches=json.loads(row[1]).get("native_keys",{})
                if key not in matches:continue
                fields=dict((k.strip(),v.strip()) for k,v in (s.split(":",1) for s in sections(text).get("Metadata",[]) if ":" in s))
                c=dict(normalizer(Chart(key,str(io_path(p) if os.name=="nt" and len(str(p))>=248 else p),"","","beginner",1,fields.get("Title",""),fields.get("Artist",""),"dance-single")))
                import hashlib
                if c["file_sha256"]!=hashlib.sha256(raw).hexdigest():raise ValueError("candidate changed")
                c.update(key_source=KEY_POLICY,key_independently_verified=True,
                         discovery_lift_modes=matches[key],discovery_pack=(p.relative_to(songs).parts[0] if p.is_relative_to(songs) else p.parent.parent.name))
                found[key].append(c)
            except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,NotImplementedError) as exc:
                audit["errors"].append({"key":key,"path":str(p),"reason":str(exc)})
    audit["matched_keys"]=len(found)
    audit["unresolved_keys"]=sorted(targets-found.keys())
    # Incomplete scans cannot certify a complete candidate set.
    if audit["errors"] or any(not s["complete"] for s in audit["scans"]):
        audit["withheld_keys"]=sorted(found);return {},audit
    return dict(found),audit


def indexed_sources(store,roots,wanted,*,workers=2,strict=False,quick=False):
    """Reform source lookup: rehash selected content before returning it."""
    found={};audits=[]
    ns=index_namespace()
    for root in roots:
        root=Path(root).resolve(strict=True)
        audit=scan(store,root,workers=workers,strict=strict,ns=ns,quick=quick and not strict)
        audits.append(audit)
        if not audit["complete"]:raise ValueError("incomplete Reform inventory")
        # Restrict by inventory membership and deterministic root/path order.
        rows=store.db.execute("SELECT f.path,f.sha FROM files f JOIN roots r ON r.path=f.path WHERE r.root=? ORDER BY f.path",(str(root),))
        for p,sha in rows:
            if sha not in wanted or sha in found:continue
            path=Path(p)
            if not canonical_path(path).is_relative_to(root) or file_hash(path)!=sha:
                raise ValueError("indexed Reform source changed")
            found[sha]=io_path(path) if os.name=="nt" and len(str(path))>=248 else path
    return found,{"files_hashed":sum(a["counts"].get("files_read",0) for a in audits),
                  "metadata_hits":sum(a["counts"].get("metadata_hits",0) for a in audits),
                  "errors":[],"matched_source_hashes":len(found),"inventory_scans":audits}
