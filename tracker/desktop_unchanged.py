"""Development-only, bounded reuse of a complete desktop publication.

The opt-in metadata policy detects normal file changes, not hostile writes
that preserve metadata. Unsupported source scopes always run the full update.
A new seal is created only around a successful normal update.
"""
import os
from pathlib import Path
import stat
from types import SimpleNamespace
import time

from .incremental_store import digest, file_hash, io_path

MAX_AGE_SECONDS = 900
CHART_EXTENSIONS = {".sm", ".ssc", ".osu"}


def seal_path(db):
    return Path(db).parent/"desktop-unchanged-r44.json"


def supported(c):
    # Credential/custom-source audits have broader input scopes. Do not
    # bypass them until they have their own complete publication proof.
    return bool(c.get("fast_metadata") and not any(c.get(k) for k in
        ("manifest", "source_dirs", "reform_catalog", "verified_references",
         "verified_practice")))


def token(s):
    if stat.S_ISLNK(s.st_mode) or getattr(s, "st_file_attributes", 0) & 0x400:
        raise ValueError("Linked source scope requires full update")
    return (s.st_mode, s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_dev, s.st_ino)


def tree(root, extensions=None):
    """Enumerate the whole relevant namespace, including its absent entries.

    scandir retains directory-entry metadata on Windows and avoids resolving
    each chart and replay path separately. Refuse junctions/symlinks.
    """
    root=io_path(root)
    try:
        s=root.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISDIR(s.st_mode):
        raise ValueError("Expected directory")
    rows=[]
    def visit(p, rel, before):
        t=token(before)
        rows.append((rel, t))
        with os.scandir(p) as it:
            entries=sorted(it, key=lambda e:e.name)
        for e in entries:
            name=rel+"/"+e.name
            # Inspect even an irrelevant extension: it might be a junction.
            s=e.stat(follow_symlinks=False)
            t=token(s)
            if stat.S_ISDIR(s.st_mode):
                visit(Path(e.path), name, s)
            elif extensions is None or Path(e.name).suffix.casefold() in extensions:
                if not stat.S_ISREG(s.st_mode):
                    raise ValueError("Non-regular source")
                rows.append((name, t))
        # Directory modification while enumerating means no complete proof.
        # Use lstat for the paired read; DirEntry stamps on Windows can differ
        # in inode/device fields from os.stat.
        end=p.lstat()
        if (end.st_mtime_ns, end.st_ctime_ns)!=(before.st_mtime_ns,before.st_ctime_ns):
            raise ValueError("Source directory changed during scan")
    visit(root, "", s)
    return digest(rows)


def file_token(path):
    try:
        s=io_path(path).lstat()
        if not stat.S_ISREG(s.st_mode):
            raise ValueError("Non-regular configuration")
        return token(s)
    except FileNotFoundError:
        return None


def input_fingerprint(c, profile_sha):
    """Return a complete comparable digest for the supported local scope."""
    from .incremental import dependencies
    from .incremental_index import namespace
    root=Path(c["root"]).resolve(strict=True)
    save=root/"Save"
    songs=root/"Songs"
    # No linked ancestors for the relevant top-level scopes.
    if save.resolve()!=save or songs.resolve()!=songs:
        raise ValueError("Linked Etterna directories")
    cache=root/"Cache/cache.db"
    if Path(str(cache)+"-journal").exists():
        raise ValueError("Native cache has a rollback journal")
    deps=dependencies(SimpleNamespace(root=root,cache=cache,node="node",
        upstream=Path(c["upstream"]),engine=Path(c["engine"]),manifest=None,
        theory=c.get("theory")))
    # Include the desktop/presentation code too (excluded from ordinary
    # replay checkpoint namespace). A code update invalidates the seal.
    config={k:c.get(k) for k in ("root","profile","index","state","engine","upstream",
        "theory","fast_metadata","workers","source_dirs","manifest","reform_catalog",
        "verified_references","verified_practice")}
    if (root/"Assets").resolve()!=root/"Assets":
        raise ValueError("Linked assets")
    scopes={ "songs":tree(songs,CHART_EXTENSIONS),
        "replays":{n:tree(save/n) for n in ("Replays","ReplaysV2","InputData")},
        "avatars":tree(root/"Assets/Avatars") }
    configs=[]
    for p in sorted(save.glob("*_settings")):
        if p.resolve()!=p:
            raise ValueError("Linked theme settings")
        q=p/"assetsConfig.lua"
        configs.append((str(q),file_token(q)))
    if file_hash(Path(c["profile"]))!=profile_sha:
        raise ValueError("Live profile differs from captured snapshot")
    return digest(["r44-local-inputs-v1",config,deps,namespace(),profile_sha,
                   scopes,configs])


def native_scope_complete(c):
    """All native indexed chart paths must be covered by the Songs scan."""
    from .charts import build_index
    root=Path(c["root"]).resolve(strict=True)
    songs=root/"Songs"
    for entries in build_index(root,root/"Cache/cache.db").values():
        for e in entries:
            if e.index_error:
                return False
            p=Path(e.path)
            if (not p.is_absolute() or not p.is_relative_to(songs)
                    or ".." in p.parts or p.suffix.casefold() not in CHART_EXTENSIONS):
                return False
    return True


def artifact_fingerprint(db, report_path):
    # Compare exact DB/report bytes, including any WAL. No reads from cache
    # artifacts are used to issue new credit on the unchanged path.
    db=Path(db)
    wal=Path(str(db)+"-wal")
    return digest([file_hash(db),file_hash(wal) if wal.is_file() else None,
                   str(report_path),file_hash(report_path)])


def eligible_seal(seal, current, pub, c, db, *, now=None):
    now=time.time() if now is None else now
    if not isinstance(seal,dict) or seal.get("schema")!=1:
        return False
    created,expires=seal.get("created"),seal.get("expires")
    if type(created) not in (int,float) or type(expires) not in (int,float):return False
    age=now-created
    if not now<expires or not 0<=age<MAX_AGE_SECONDS or current!=seal.get("inputs") or not pub:
        return False
    if pub.get("profile_sha256")!=seal.get("profile_sha256") or pub.get("published_at")!=seal.get("published_at"):
        return False
    if (type(seal.get("considered")) is not int or seal["considered"]<0
            or pub.get("plays")!=seal.get("plays") or seal.get("report")!=c.get("last_report")):
        return False
    return seal.get("artifacts")==artifact_fingerprint(db,Path(c["last_report"]))


def create_seal(db,c,inputs,pub,considered,*,deferred_expiry=None):
    if not pub or not native_scope_complete(c):
        return None
    created=time.time()
    expires=created+MAX_AGE_SECONDS
    if deferred_expiry is not None:expires=min(expires,deferred_expiry)
    return dict(schema=1,created=created,expires=expires,inputs=inputs,
        profile_sha256=pub["profile_sha256"],published_at=pub["published_at"],
        plays=pub["plays"],considered=considered,report=c["last_report"],
        artifacts=artifact_fingerprint(db,Path(c["last_report"])))
