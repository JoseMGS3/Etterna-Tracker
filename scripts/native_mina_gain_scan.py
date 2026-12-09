"""Incremental stat-digest index, with fresh source checks on every request."""
from pathlib import Path
import stat
from tracker.incremental_store import io_path
from . import native_mina_library as lib

_SESSION=None

class SourceScan:
    def __init__(self,root,session):
        global _SESSION
        self.root=Path(root);self.session=session
        self.previous=_SESSION[1] if session and _SESSION and _SESSION[0]==self.root else {}
        self.current={};self.osu_folders={};self.hits=0;self.checks=0

    def token(self,path):
        self.checks+=1
        if path.suffix.lower() not in (".sm",".ssc"):
            # An osu timing dependency snapshot includes all sibling simfiles.
            if path.parent not in self.osu_folders:
                self.osu_folders[path.parent]=lib.source_snapshot(self.root,path,strict=False)[0]
            return self.osu_folders[path.parent]
        s=io_path(path).lstat()
        if not stat.S_ISREG(s.st_mode) or getattr(s,"st_file_attributes",0)&0x400 or s.st_size>lib.MAX_BYTES:
            raise NotImplementedError("Unsupported source size or link")
        token=(s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_dev,s.st_ino)
        prior=self.previous.get(path)
        if prior and prior[0]==token:
            value=prior[1];self.hits+=1
        else:value=lib.digest(lib.encode({str(path):token}))
        self.current[path]=(token,value)
        return value

    def finish(self):
        global _SESSION
        if self.session:_SESSION=(self.root,self.current)
