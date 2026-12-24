"""Development-only, bounded reuse of a complete desktop publication.

The opt-in metadata policy detects normal file changes, not hostile writes
that preserve metadata. Unsupported source scopes always run the full update.
A new seal is created only around a successful normal update.
"""
from collections import Counter
from contextlib import closing
import os
from pathlib import Path
import stat
import sqlite3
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
    baseline=c.get("baseline") or {}
    if any(baseline.get(k) for k in ("reform_required","registry_required","verified_practice","manifest_sha256","needs_seed")):
        return False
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
                # On Windows DirEntry may retain a delayed directory stamp.
                # Use the same fresh lstat API before and after enumeration.
                # Still reject links and a directory replaced by another type.
                child=Path(e.path)
                before_child=child.lstat()
                if not stat.S_ISDIR(before_child.st_mode):
                    raise ValueError("Source directory changed during scan")
                visit(child, name, before_child)
            elif extensions is None or Path(e.name).suffix.casefold() in extensions:
                if not stat.S_ISREG(s.st_mode):
                    raise ValueError("Non-regular source")
                rows.append((name, t))
        # Directory modification while enumerating means no complete proof.
        # Use lstat for the paired read; DirEntry stamps on Windows can differ
        # in inode/device fields from os.stat.
        end=p.lstat()
        if token(end)!=token(before):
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
    from .bundled_runtime import node_binary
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
    deps=dependencies(SimpleNamespace(root=root,cache=cache,node=node_binary(),
        upstream=Path(c["upstream"]),engine=Path(c["engine"]),manifest=None,
        theory=c.get("theory")))
    # Include the desktop/presentation code too (excluded from ordinary
    # replay checkpoint namespace). A code update invalidates the seal.
    config={k:c.get(k) for k in ("root","profile","index","state","engine","upstream",
        "theory","fast_metadata","workers","source_dirs","manifest","reform_catalog",
        "verified_references","verified_practice")}
    if (root/"Assets").resolve()!=root/"Assets":
        raise ValueError("Linked assets")
    # All regular files in Songs are covered, including native cache paths
    # with unusual extensions. Only metadata is read; no audio is opened.
    scope=native_scope_audit(c)
    if not scope["complete"]:raise ScopeUnavailable(scope)
    scopes={ "songs":tree(songs),
        "native_references":scope["fingerprint"],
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
    # A cache replacement during the scope enumeration cannot certify the
    # set of native references. Recheck the exact cache/WAL bytes.
    from .incremental import optional_hash
    if (file_hash(cache)!=deps["cache"] or
            optional_hash(Path(str(cache)+"-wal"))!=deps["cache_wal"] or
            Path(str(cache)+"-journal").exists()):
        raise ValueError("Native cache changed during scope proof")
    return digest(["r44-local-inputs-v2",config,deps,namespace(),profile_sha,
                   scopes,configs])


class ScopeUnavailable(ValueError):
    def __init__(self, audit):
        super().__init__("Native source scope could not be proved")
        self.audit={k:v for k,v in audit.items() if k!="fingerprint"}


def native_path_issue(path,root):
    """Reject ambiguous paths before inspecting any referenced file."""
    if not path.is_absolute() or ".." in path.parts or "\0" in str(path):
        return "ambiguous_path"
    # Never contact remote shares or device paths. Only the configured
    # installation volume is eligible for precise extra-reference proofs.
    if os.name=="nt":
        if len(path.drive)!=2 or path.drive[1]!=":" or path.drive.casefold()!=root.drive.casefold():
            return "outside_local_volume"
        reserved=getattr(os.path,"isreserved",None)
        if any((reserved(part) if reserved else
                (":" in part or part.endswith((" ",".")))) for part in path.parts[1:]):
            return "ambiguous_windows_path"
    return None


def exact_reference(path, memo):
    """Prove one explicitly named local path or its absent ancestor.

    Walk without following any reparse point. Shared parent stamps are read
    once per audit. No sibling enumeration or external file content reads.
    """
    stamps=[]
    for part in reversed((path,*path.parents)):
        key=str(part)
        if key not in memo:
            try:
                st=io_path(part).lstat()
            except FileNotFoundError:
                memo[key]=None
            else:
                memo[key]=(token(st),stat.S_ISDIR(st.st_mode),stat.S_ISREG(st.st_mode))
        row=memo[key]
        stamps.append((key,row))
        if row is None:return ("absent",stamps)
        if part!=path and not row[1]:raise ValueError("Non-directory ancestor")
        if part==path and not row[2]:raise ValueError("Non-regular referenced chart")
    return ("present",stamps)


def native_scope_audit(c):
    """Cover both native replay-index and desktop library filename readers.

    Cache-invalid rows remain unresolved. They do not invalidate the whole
    proof when their display filename can itself be tracked (or is empty).
    Paths under Songs are covered by the complete metadata tree; exact named
    references outside Songs are included separately on the local volume.
    """
    from .charts import build_index,resolve_path
    root=Path(c["root"]).resolve(strict=True)
    songs=root/"Songs"
    counts=Counter();blockers=Counter();examples={};references={}

    def block(reason,raw):
        blockers[reason]+=1
        # Do not store private absolute paths in shareable diagnostics.
        if len(examples.get(reason,[]))<4:
            examples.setdefault(reason,[]).append({"filename":Path(str(raw or "")).name[:160]})

    def add_path(raw,*,invalid=False,already_resolved=False):
        if raw is None or raw=="":
            if invalid:
                counts["empty_unresolvable_rows"]+=1
            else:block("empty_native_path",raw)
            return
        try:
            path=Path(raw) if already_resolved else resolve_path(root,raw)
        except (OSError,ValueError,TypeError):
            block("invalid_path",raw);return
        issue=native_path_issue(path,root)
        if issue:
            block(issue,raw);return
        # Deduplicate repeated chart difficulties and the second reader.
        references.setdefault(str(path),path)

    for entries in build_index(root,root/"Cache/cache.db").values():
        for entry in entries:
            counts["index_rows"]+=1
            if entry.index_error:
                counts["unresolved_index_rows"]+=1
                # build_index deliberately keeps a display version of the raw
                # path on invalid rows; use the same path resolver as the UI.
                add_path(entry.path,invalid=True)
            else:
                add_path(entry.path,already_resolved=True)
    # Match desktop_api.cache_metadata's join, mode filter and replacement
    # decoding. Read only its filename column; avoid importing the desktop
    # presentation module into the calculation namespace.
    cache=(root/"Cache/cache.db").resolve(strict=True)
    with closing(sqlite3.connect(cache.as_uri()+"?mode=ro",uri=True)) as db:
        db.text_factory=lambda raw:raw.decode("utf-8",errors="replace")
        for (filename,) in db.execute("""SELECT st.STEPFILENAME FROM steps st
            JOIN songs s ON s.ID=st.SONGID WHERE st.STEPSTYPE='dance-single'"""):
            counts["library_rows"]+=1
            # A blank filename is deterministically rejected by resolve_path.
            add_path(filename,invalid=True)

    precise=[];memo={}
    for key,path in sorted(references.items()):
        # Path equality case-folds on Windows, including directories that
        # may individually opt into case sensitivity. Exact prefix matching
        # prevents a different case-sensitive sibling from escaping the tree.
        if len(path.parts)>len(songs.parts) and path.parts[:len(songs.parts)]==songs.parts:
            counts["songs_paths"]+=1
            continue
        try:
            state,stamps=exact_reference(path,memo)
        except (OSError,ValueError,RuntimeError):
            block("unverified_external_reference",path);continue
        counts["explicit_local_"+state]+=1
        precise.append((str(path),state,stamps))
    return {"complete":not blockers,"counts":dict(counts),"blockers":dict(blockers),
            "examples":examples,"fingerprint":digest(precise)}


def native_scope_complete(c):
    return native_scope_audit(c)["complete"]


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
