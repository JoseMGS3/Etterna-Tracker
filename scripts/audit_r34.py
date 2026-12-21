"""Local source and dependency inventory. Reports names and line numbers only."""
import ast
from collections import Counter
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
PATTERNS={
    "local_path":r"(?i)(?:[a-z]:[\\/]+Users[\\/]|/home/[^/]+/|/Users/[^/]+/|Desktop[\\/]+a[\\/]+Etterna)",
    "legacy_setup":r"(?i)pruebasgpt|mh-audit-20|phase5j-validation-|LocalProfiles[\\/]+00000002|ManiaHub_Fase5J_Validacion",
    "review_feature":r"(?i)native_mina|r33_session|personal_model|recommend(?:ed|ations?)",
}
def inventory(names):
    source=set()
    skipped=[]
    deps=set()
    modules=set()
    issues=[]
    manifests=[]
    for name in sorted(set(names)):
        p=ROOT/name
        if not p.is_file() or p.is_symlink():
            skipped.append(name)
            continue
        if p.name in ("Cargo.toml","Cargo.lock","package.json","package-lock.json","pyproject.toml","requirements.txt",".gitmodules") or p.name.lower().startswith(("license","copying")):
            manifests.append(name)
        if p.suffix.lower() not in (".py",".rs",".js",".mjs",".ts",".tsx",".json",".toml",".ps1",".cmd",".bat",".yml",".yaml",".sh",".html",".txt",".md",".ini",".cfg",".lock"):
            continue
        if p.stat().st_size>8000000:
            skipped.append(name)
            continue
        try:
            content=p.read_text(encoding="utf-8-sig")
        except (UnicodeError,OSError):
            skipped.append(name)
            continue
        source.add(name)
        if name!="scripts/audit_r34.py":
            for tag,pattern in PATTERNS.items():
                lines=[i for i,line in enumerate(content.splitlines(),1) if re.search(pattern,line)]
                if lines:
                    issues.append(dict(path=name,category=tag,lines=lines))
        if p.suffix==".py":
            try: tree=ast.parse(content)
            except SyntaxError:
                skipped.append(name)
                continue
            for node in ast.walk(tree):
                if isinstance(node,ast.Import):
                    modules.update(a.name.split(".")[0] for a in node.names)
                if isinstance(node,ast.ImportFrom) and node.module and not node.level:
                    modules.add(node.module.split(".")[0])
        if p.name=="Cargo.toml":
            deps.update(re.findall(r'(?m)^([\w-]+)\s*=.*?rev\s*=\s*"([0-9a-f]{40})"',content))
    pkg=json.loads((ROOT/"frontend/package.json").read_text(encoding="utf-8"))
    external=[m for m in modules if m not in sys.stdlib_module_names and not (ROOT/m).exists() and not (ROOT/(m+".py")).exists()]
    return dict(inventory_files=len(set(names)),text_scanned=len(source),extensions=Counter(Path(x).suffix for x in source),
        skipped=skipped,dependency_files=manifests,python_imports_to_review=sorted(external),
        npm={k:pkg.get(k,{}) for k in ("dependencies","devDependencies")},rust_git_pins=sorted(deps),
        development_tools={k:bool(shutil.which(k)) for k in ("node","npm","cargo","git","rustc")},
        pillow=importlib.util.find_spec("PIL") is not None,
        development_assets={k:(ROOT/k).exists() for k in ("reference-mania-hub","dan-engine/target/release/etterna-dan-engine.exe","engine/target/release/etterna-ssr-engine.exe","scripts/desktop-dan-plot.mjs")},
        review=issues)

if __name__=="__main__":
    paths=subprocess.check_output(["git","ls-files","-z"],cwd=ROOT).decode("utf-8").split("\0")
    paths=[p for p in paths if p]+["scripts/audit_r34.py","tests/test_public_r34.py"]
    report=inventory(paths)
    out=ROOT/"auditoria-r34.json"
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print("Inventario local:",out,"| archivos:",report["inventory_files"],"| textos:",report["text_scanned"])
    print("Recursos pendientes:",[k for k,v in report["development_assets"].items() if not v])
