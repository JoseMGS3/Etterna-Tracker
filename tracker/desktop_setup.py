"""First-run discovery. Never modify Etterna or crawl an entire drive."""
from pathlib import Path
import gzip
import os
import xml.etree.ElementTree as ET


def roots(extra=""):
    home=Path.home()
    probes=[extra,os.environ.get("ETTERNA_ROOT","")]
    bases=[home,home/"Desktop",home/"Games",home/"Documents"]
    bases.extend(Path(os.environ[k]) for k in ("ProgramFiles","ProgramFiles(x86)","LOCALAPPDATA","OneDrive") if os.environ.get(k))
    if os.name=="nt":
        import ctypes
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            drive=Path(letter+":/")
            if ctypes.windll.kernel32.GetDriveTypeW(str(drive))==3:
                bases.extend([drive,drive/"Games"])
    for base in bases:
        probes.extend([base/"Etterna",base/"Etterna"/"Etterna"])
        try:
            probes.extend(sorted(base.glob("Etterna*"))[:32])
        except OSError:
            pass
    found=[]
    for raw in probes:
        if not raw:continue
        try:
            p=Path(raw).expanduser().resolve()
            if p.is_file() and p.name.lower()=="etterna.exe":
                p=p.parent.parent if p.parent.name.lower()=="program" else p.parent
            if (p/"Songs").is_dir() and (p/"Save/LocalProfiles").is_dir() and p not in found:
                found.append(p)
        except (RuntimeError,ValueError,OSError):
            continue
    return [str(p) for p in found]


def profiles(root):
    if not root:return []
    try:
        game=Path(root).expanduser().resolve()
        base=(game/"Save/LocalProfiles").resolve()
        if not base.is_relative_to(game) or not base.is_dir():return []
        from .profile import discover_profiles
        paths=set()
        for item in discover_profiles(game):
            try:
                path=item.resolve(strict=True)
                if path.is_relative_to(base) and path.name in ("Etterna.xml","Etterna.xml.gz"):
                    paths.add(path)
            except (OSError,RuntimeError):continue
        return sorted(map(str,paths))
    except (RuntimeError,OSError,ValueError):return []


def label(path):
    # Read only the header. A missing display name never excludes a profile.
    p=Path(path)
    try:
        with p.open("rb") as f:
            gz=f.read(2)==b"\x1f\x8b"
        parser=ET.XMLPullParser(events=("end",))
        with (gzip.open if gz else open)(p,"rb") as stream:
            for _ in range(32):
                part=stream.read(4096)
                if not part:break
                parser.feed(part)
                for _,node in parser.read_events():
                    if node.tag=="GeneralData":
                        return (node.findtext("DisplayName") or node.findtext("LastUsedHighScoreName") or "").strip()[:80]
    except (ET.ParseError,ValueError,OSError,EOFError,LookupError):pass
    return ""


def discover(raw):
    value=raw.strip().strip('"')
    choices=roots(value)
    selected=""
    try:
        if value:
            p=Path(value).expanduser().resolve()
            if p.is_file() and p.name.lower()=="etterna.exe":
                p=p.parent.parent if p.parent.name.lower()=="program" else p.parent
            if str(p) in choices:selected=str(p)
        elif len(choices)==1:selected=choices[0]
    except (RuntimeError,ValueError,OSError):pass
    paths=profiles(selected)
    return dict(roots=choices,root=selected,profiles=paths,names={p:label(p) for p in paths},
                cache=bool(selected and (Path(selected)/"Cache/cache.db").is_file()))


def prepare_storage(config,db):
    """Called under the existing inventory and state locks, after preflight."""
    from .incremental_store import Store
    from .dan import DanStateCache
    paths=[Path(p).resolve() for p in (config["index"],config["state"],db)]
    if len(set(paths))!=3 or any(p.is_relative_to(Path(config["root"]).resolve()) for p in paths):
        raise ValueError("Choose separate databases outside Etterna")
    for path in paths:path.parent.mkdir(parents=True,exist_ok=True)
    with Store(paths[0]),DanStateCache(paths[1]):
        pass
