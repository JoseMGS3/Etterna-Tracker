"""Experimental request-local directory resolver; no persistent path verdicts."""
import os
import stat
from pathlib import Path
from tracker.desktop_charts import LibraryResolver
from tracker.charts import resolve_path

def directory_token(p):
    s=p.stat()
    if not stat.S_ISDIR(s.st_mode):raise ValueError("Not a directory")
    return s.st_dev,s.st_ino,s.st_mtime_ns,s.st_ctime_ns

class DirectoryResolver(LibraryResolver):
    def __init__(self,root):
        super().__init__(root)
        self.directories={}
        self.fast_paths=0
        self.fallback_paths=0

    def directory(self,parent):
        key=str(parent)
        if key in self.directories:return self.directories[key]
        canonical=parent.resolve(strict=True)
        if str(canonical)!=str(parent) or not canonical.is_relative_to(self.songs):return None
        before=directory_token(parent)
        with os.scandir(parent) as scan:
            entries={}
            for e in scan:
                # Keep exact spelling: Windows case-folding and short names
                # can change the identity string used by the library.
                entries[e.name]=e
        if directory_token(parent)!=before:raise ValueError("Directory changed during enumeration")
        self.directories[key]=(before,entries)
        return self.directories[key]

    def source(self,value):
        if value in self.paths:
            self.hits+=1
            return self.paths[value]
        try:
            p=resolve_path(self.root,value)
            if p.is_relative_to(self.songs) and ".." not in p.parts and p.name:
                if self.songs_safe is None:self.songs_safe=self.songs.resolve()==self.songs
                directory=self.directory(p.parent) if self.songs_safe else None
                entry=directory[1].get(p.name) if directory else None
                if entry is not None:
                    s=entry.stat(follow_symlinks=False)
                    if stat.S_ISREG(s.st_mode) and not getattr(s,"st_file_attributes",0)&0x400:
                        self.checks+=1;self.fast_paths+=1
                        self.paths[value]=p
                        return p
        except (OSError,ValueError,RuntimeError):
            pass
        self.fallback_paths+=1
        return super().source(value)

    def finish(self):
        # Never carry directory or DirEntry data into another request.
        # Fail closed if a directory or its ancestor changed during scan.
        for key,(token,_) in self.directories.items():
            parent=Path(key)
            if str(parent.resolve(strict=True))!=str(parent) or directory_token(parent)!=token:
                raise ValueError("Library directory changed during fast path scan")
        if self.songs.resolve()!=self.songs:raise ValueError("Songs root changed during fast path scan")
