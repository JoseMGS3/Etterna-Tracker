"""Immutable profile input for a single desktop update.

Only the XML (possibly gzip) is copied. Replays, charts, native cache and
reference dependencies remain subject to the existing validation gates.
"""
import hashlib
import os
from pathlib import Path
from .incremental_store import stat_token,file_hash,io_path

class SnapshotChanged(ValueError):
    """Native profile was not stable enough to capture."""

def capture(profile,destination):
    source=Path(profile).resolve(strict=True);destination=Path(destination)
    if source==destination.resolve():raise ValueError("Snapshot must be separate from native profile")
    before=stat_token(source)
    digest=hashlib.sha256()
    try:
        with io_path(source).open("rb") as src,destination.open("xb") as dst:
            for chunk in iter(lambda:src.read(1024*1024),b""):
                digest.update(chunk);dst.write(chunk)
            dst.flush();os.fsync(dst.fileno())
        sha=digest.hexdigest()
        if stat_token(source)!=before or file_hash(source)!=sha or stat_token(source)!=before:
            raise SnapshotChanged("Native profile changed during snapshot capture")
        if file_hash(destination)!=sha:raise ValueError("Snapshot copy verification failed")
    except BaseException:
        # The caller owns the temporary directory and removes it on exit.
        raise
    return sha,(str(source),before[0],before[1],before[2])
