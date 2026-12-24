"""Verify the staged public Windows artifact and add its launch instructions."""
import argparse
import hashlib
import json
from pathlib import Path

README = """Etterna-Tracker — Windows x64 public candidate (R38)

1. Extract the entire archive into a writable folder.
2. Keep Etterna-Tracker.exe and the runtime folder together.
3. Double-click Etterna-Tracker.exe. On first launch choose your Etterna
   installation and local profile. Import your scores from the app.
4. Data and settings are stored in %LOCALAPPDATA%\\Etterna-Tracker\\data.
   The game files are not modified.

No developer Python, Node, Rust or Git installation is required.
Windows WebView2 Runtime is required. If it is missing, install the
Microsoft WebView2 Runtime before launching.

This is a test candidate, not a final release. Recommendations, personal
prediction models and experimental sessions are disabled. The experimental
native MinaCalc engine is not shipped. Dan badges use text fallback until
third-party artwork redistribution has been reviewed.

The executable is not code-signed. Windows may show a warning; do not
disable security protections. The build manifest and notices are in runtime.
"""

REQUIRED = {
    "python/python.exe", "node/node.exe", "engines/etterna-dan-engine.exe",
    "engines/etterna-ssr-engine.exe", "app/tracker/desktop_health.py",
    "app/tracker/desktop_setup.py", "app/tracker/desktop_api.py",
    "app/tracker/desktop_unchanged.py", "app/tracker/incremental_fast.py",
    "reference-mania-hub/reference-manifest.json",
    "notices/frontend-THIRD_PARTY_NOTICES.md",
}

def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):
            h.update(block)
    return h.hexdigest()

def verify(output):
    output=Path(output).resolve(strict=True)
    exe=output/"Etterna-Tracker.exe"
    runtime=output/"runtime"
    if set(p.name for p in output.iterdir())-{"Etterna-Tracker.exe","runtime","START-HERE.txt"}:
        raise ValueError("Unexpected top-level file in portable artifact")
    if not exe.is_file() or exe.stat().st_size==0 or not runtime.is_dir():
        raise ValueError("Missing desktop executable or runtime")
    if any(p.is_symlink() for p in output.rglob("*")):
        raise ValueError("Symlinks in distribution")
    manifest=json.loads((runtime/"bundle-manifest.json").read_text(encoding="utf-8"))
    if manifest.get("schema")!=1 or "native527_staging" in manifest:
        raise ValueError("Not a public runtime")
    files=manifest["files"]
    if not REQUIRED<=set(files):
        raise ValueError("Incomplete public runtime")
    actual={p.relative_to(runtime).as_posix():p for p in runtime.rglob("*") if p.is_file() and p!=runtime/"bundle-manifest.json"}
    if set(actual)!=set(files):
        raise ValueError("Runtime manifest file list differs")
    for name,p in actual.items():
        if (p.name.startswith(("native_mina_","etterna-native-engine")) or
            p.suffix.lower() in (".db",".sqlite",".sqlite3",".xml",".gz",".pyc") or
            p.name in ("desktop-settings.json","desktop-update.json","frozen.json")):
            raise ValueError("Unexpected experiment or local data file: "+name)
        if sha(p)!=files[name]:
            raise ValueError("Runtime checksum differs: "+name)
    if sha(exe)!=manifest.get("desktop_sha256"):
        raise ValueError("Executable checksum differs")
    return manifest

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    manifest=verify(args.output)
    (args.output/"START-HERE.txt").write_text(README,encoding="utf-8")
    print("Public artifact verified:",len(manifest["files"]),"runtime files")

if __name__=="__main__":main()
