"""Separate persistent index and job snapshots; never writes Etterna files.

Existing StateCache/DanStateCache remain valid computational caches.
Only a completed inventory scan removes absent entries. A scan interrupted
by cancellation retains useful work without marking unseen files absent.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time

APP_ID=0x45545452
VERSION=1

def encode(v):
    return json.dumps(v,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False)

def digest(v):
    return hashlib.sha256(encode(v).encode()).hexdigest()

def io_path(p):
    """Use Win32 extended-length absolute paths for filesystem operations."""
    p=Path(p)
    if os.name!="nt":return p
    value=os.path.abspath(str(p))
    if value.startswith(("\\\\?\\","\\\\.\\")):return Path(value)
    if value.startswith("\\\\"):return Path("\\\\?\\UNC\\"+value[2:])
    return Path("\\\\?\\"+value)

def plain_path(p):
    """Keep ordinary paths for persisted identities and containment checks."""
    value=str(p)
    if os.name=="nt":
        if value.casefold().startswith("\\\\?\\unc\\"):value="\\\\"+value[8:]
        elif value.startswith("\\\\?\\"):value=value[4:]
    return Path(value)

def canonical_path(p,*,strict=True):
    return plain_path(io_path(p).resolve(strict=strict))

def stat_token(p):
    s=io_path(p).stat()
    return (s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_dev,s.st_ino)

def file_hash(p):
    before=stat_token(p)
    h=hashlib.sha256()
    with io_path(p).open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    if stat_token(p)!=before:raise ValueError("file changed while hashing")
    return h.hexdigest()

class Store:
    def __init__(self,path):self.path=Path(path)
    def __enter__(self):
        self.db=sqlite3.connect(self.path,timeout=60)
        try:
            app=self.db.execute("PRAGMA application_id").fetchone()[0]
            ver=self.db.execute("PRAGMA user_version").fetchone()[0]
            tables={r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if (app,ver)!=(APP_ID,VERSION):
                if app or ver or tables:raise ValueError("not a supported incremental Tracker database")
                with self.db:
                    self.db.executescript("""
                    CREATE TABLE files(path TEXT PRIMARY KEY,token TEXT NOT NULL,sha TEXT NOT NULL,namespace TEXT NOT NULL,payload TEXT NOT NULL);
                    CREATE INDEX files_sha ON files(sha);
                    CREATE TABLE roots(root TEXT NOT NULL,path TEXT NOT NULL REFERENCES files(path) ON DELETE CASCADE,PRIMARY KEY(root,path));
                    CREATE TABLE chart_keys(chart_key TEXT NOT NULL,path TEXT NOT NULL REFERENCES files(path) ON DELETE CASCADE,PRIMARY KEY(chart_key,path));
                    CREATE TABLE snapshots(profile TEXT NOT NULL,score_key TEXT NOT NULL,signature TEXT NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(profile,score_key));
                    CREATE TABLE jobs(id INTEGER PRIMARY KEY,kind TEXT NOT NULL,status TEXT NOT NULL,started REAL NOT NULL,finished REAL,details TEXT);
                    CREATE TABLE artifacts(kind TEXT NOT NULL,key TEXT NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(kind,key));
                    """)
                    self.db.execute(f"PRAGMA application_id={APP_ID}")
                    self.db.execute(f"PRAGMA user_version={VERSION}")
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.execute("PRAGMA busy_timeout=60000")
            mode=self.db.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            if mode.lower()!="wal":raise ValueError("incremental index requires local SQLite WAL")
            return self
        except BaseException:self.db.close();raise
    def __exit__(self,*exc):self.db.close()
    def file(self,p,token,namespace):
        row=self.db.execute("SELECT sha,payload FROM files WHERE path=? AND token=? AND namespace=?",(str(p),encode(token),namespace)).fetchone()
        return (row[0],json.loads(row[1])) if row else None
    def put_file(self,p,token,sha,namespace,payload,keys):
        self.db.execute("INSERT INTO files VALUES(?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET token=excluded.token,sha=excluded.sha,namespace=excluded.namespace,payload=excluded.payload",
                        (str(p),encode(token),sha,namespace,encode(payload)))
        self.db.execute("DELETE FROM chart_keys WHERE path=?",(str(p),))
        self.db.executemany("INSERT INTO chart_keys VALUES(?,?)",[(k,str(p)) for k in sorted(set(keys))])
    def mark(self,root,p):
        self.db.execute("INSERT OR IGNORE INTO roots VALUES(?,?)",(str(root),str(p)))
    def finish_root(self,root,seen):
        existing={r[0] for r in self.db.execute("SELECT path FROM roots WHERE root=?",(str(root),))}
        self.db.executemany("DELETE FROM roots WHERE root=? AND path=?",[(str(root),p) for p in existing-seen])
        self.db.execute("DELETE FROM files WHERE NOT EXISTS(SELECT 1 FROM roots WHERE roots.path=files.path)")
    def lookup(self,key):
        return [Path(r[0]) for r in self.db.execute("SELECT path FROM chart_keys WHERE chart_key=? ORDER BY path",(key,))]
    def previous(self,profile):
        return {k:(s,json.loads(p)) for k,s,p in self.db.execute("SELECT score_key,signature,payload FROM snapshots WHERE profile=?",(profile,))}
    def replace_snapshot(self,profile,rows,*,view=None):
        # Atomic publication; no mixed old/new active profile after cancellation.
        with self.db:
            self.db.execute("DELETE FROM snapshots WHERE profile=?",(profile,))
            self.db.executemany("INSERT INTO snapshots VALUES(?,?,?,?)",[(profile,k,s,encode(p)) for k,(s,p) in rows.items()])
            if view is not None:
                self.db.execute("INSERT OR REPLACE INTO artifacts VALUES(?,?,?)",("profile_view",profile,encode(view)))
    def get(self,kind,key):
        row=self.db.execute("SELECT payload FROM artifacts WHERE kind=? AND key=?",(kind,key)).fetchone()
        return json.loads(row[0]) if row else None
    def put(self,kind,key,payload):
        with self.db:self.db.execute("INSERT OR REPLACE INTO artifacts VALUES(?,?,?)",(kind,key,encode(payload)))
    @contextmanager
    def job(self,kind):
        with self.db:
            cur=self.db.execute("INSERT INTO jobs(kind,status,started) VALUES(?,?,?)",(kind,"running",time.time()))
            job=cur.lastrowid
        try:yield job
        except BaseException as exc:
            with self.db:self.db.execute("UPDATE jobs SET status=?,finished=?,details=? WHERE id=?",
                ("cancelled" if isinstance(exc,KeyboardInterrupt) else "failed",time.time(),str(exc),job))
            raise
        else:
            with self.db:self.db.execute("UPDATE jobs SET status='completed',finished=? WHERE id=?",(time.time(),job))


def changes(old,new):
    return {"added":sorted(new.keys()-old.keys()),"removed":sorted(old.keys()-new.keys()),
            "changed":sorted(k for k in old.keys()&new.keys() if old[k][0]!=new[k][0]),
            "unchanged":sorted(k for k in old.keys()&new.keys() if old[k][0]==new[k][0])}
