"""Opt-in, read-only external OSU candidates for absent native chart keys.

The manifest lists explicit ChartKey/path/SHA-256 triples. A match does
not establish historical identity. Candidates must pass the ordinary
discovered-source replay gates; never replace an existing native source
or silently choose among an incomplete candidate set.
"""
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re

from .charts import Chart, normalize
from .replay_discovery import KEY_POLICY, osu_key_candidates
from .replay_osu_clock import sections


def add_external_osu_candidates(report, manifest):
    data = json.loads(Path(manifest).read_text(encoding="utf-8-sig"))
    if data.get("schema") != "external-osu-sources-v1" or not isinstance(data.get("sources"),list):
        raise ValueError("invalid external source manifest")
    by_key = defaultdict(list)
    for play in report["scores"]:
        by_key[play["chart_key"]].append(play)
    candidates = report["replay_candidates"]
    grouped = defaultdict(list)
    for entry in data["sources"]:
        key, sha, path = entry["chart_key"], entry["sha256"], Path(entry["path"])
        if (not re.fullmatch(r"X[0-9a-f]{40}",key)
                or not re.fullmatch(r"[0-9a-f]{64}",sha)
                or not path.is_absolute() or path.suffix.lower() != ".osu"):
            raise ValueError("invalid external source identity")
        grouped[key].append((path,sha))
    audit = {"policy":"external_osu_manifest_v1","keys_requested":len(grouped),
             "accepted":{},"skipped":{},"errors":{}}
    for key, entries in sorted(grouped.items()):
        plays = by_key.get(key,[])
        if (not plays or key in report["charts"] or key in candidates
                or any(p["chart_status"]!="missing_chart" for p in plays)):
            audit["skipped"][key]="not an absent native key or already has candidates"
            continue
        prepared, errors = [], []
        for path, sha in entries:
            try:
                path = path.resolve()
                raw = path.read_bytes()
                if hashlib.sha256(raw).hexdigest()!=sha:
                    raise ValueError("external file SHA-256 differs")
                txt = raw.decode("utf-8-sig")
                modes = osu_key_candidates(txt)
                if key not in modes:
                    raise ValueError("external native ChartKey differs")
                metadata = dict(line.split(":",1) for line in sections(txt).get("Metadata",[]) if ":" in line)
                c = normalize(Chart(key,str(path),"","","beginner",1,
                              metadata.get("Title","").strip(),metadata.get("Artist","").strip(),"dance-single"))
                if c["file_sha256"]!=sha:
                    raise ValueError("external source changed during normalization")
                c.update(key_source=KEY_POLICY,key_independently_verified=True,
                         discovery_lift_modes=modes[key],
                         discovery_pack=plays[0].get("pack"),
                         external_source_policy="external_osu_manifest_v1")
                prepared.append(c)
            except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,NotImplementedError) as exc:
                errors.append({"path":str(path),"reason":str(exc)})
        if errors:
            audit["errors"][key]=errors
            continue
        unique = {}
        for c in prepared:
            unique.setdefault((c["file_sha256"],c["chart_index"]),c)
        candidates[key]=list(unique.values())
        audit["accepted"][key]=[{"path":c["path"],"sha256":c["file_sha256"]}
                                for c in candidates[key]]
        for play in plays:
            play["chart_status"]="external_key_candidate"
    return audit
