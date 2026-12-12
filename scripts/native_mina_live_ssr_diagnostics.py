"""Diagnose previously blocked live SSR scenarios without admitting anything."""
import argparse
from collections import Counter,defaultdict
import json
from pathlib import Path
import struct
from tracker.desktop_runtime import exclusive,update_lock
from tracker.desktop_charts import LibraryResolver
from tracker.incremental_store import file_hash
from . import native_mina_live_geometry as live
from .native_mina_audit import SKILLS,numbers
from .native_mina_export import load_manifest,parse_export,digest,write_new
from .native_mina_service import NativeMinaService

def differences(actual,expected):
    actual=numbers(actual);expected=numbers(expected)
    def bits(v):return struct.unpack("<I",struct.pack("<f",v))[0]
    return {k:{"actual":actual[k],"expected":expected[k],"delta":actual[k]-expected[k],
               "float32_ulp_distance":abs(bits(actual[k])-bits(expected[k]))} for k in SKILLS}

class Observe:
    def __init__(self,service,cases,exported):
        self.service=service;self.cases=cases;self.exported=exported;self.scenarios=[];self.order_checks=[]
    def calculate_rows(self,rows,specs):
        result=self.service.calculate_rows(rows,specs)
        if all(s["command"]=="ssr" for s in specs):
            reverse=self.service.calculate_rows(rows,list(reversed(specs)))["results"][::-1]
            isolated=[self.service.calculate_rows(rows,[s])["results"][0] for s in specs]
            repeat=self.service.calculate_rows(rows,specs)["results"]
            for i,s in enumerate(specs):
                base=result["results"][i]["rows"][0]["values"]
                self.order_checks.append({"rate":s["rate"],"goal":s["goals"][0],**{name:differences(other[i]["rows"][0]["values"],base) for name,other in (("reverse",reverse),("isolated",isolated),("repeat",repeat))}})
            for c,a in zip(self.cases,result["results"]):
                row=a["rows"][0]
                self.scenarios.append({"rate":c["rate"],"goal":c["goal"],"effective_goal":row["effective_goal"],
                    "axes":differences(row["values"],self.exported[c["id"]]["live_ssr"])})
        return result

def audit(db,folder,admission):
    report=json.loads(admission.read_text(encoding="utf-8"))
    if report.get("kind")!="native527_live_geometry_v1":raise ValueError("Expected geometry admission report")
    blocked={r["chart_id"]:r["chart_key"] for r in report["rows"] if r.get("reason")=="Live SSR differs"}
    if not blocked:raise ValueError("No recorded live SSR discrepancies")
    with exclusive(update_lock(db)):
        config,root,engine,sha=live.lib.config_root(db)
        binding=live.timing_binding(root);rows=live.lib.legacy.inventory(root);keys=Counter(i[2] for i in rows.values())
        manifest=load_manifest(folder)
        if (manifest.get("schema")!="mina527-export-v1" or manifest.get("geometry_policy")!=live.EVIDENCE
            or Path(manifest["root"]).resolve(strict=True)!=root or manifest["engine_sha256"]!=sha
            or manifest["namespace"]!=live.lib.namespace(root,sha)):raise ValueError("Capture identity differs")
        destination=(root/manifest["destination"]).resolve(strict=True)
        if not destination.is_relative_to((root/"Save").resolve(strict=True)):raise ValueError("Capture outside Save")
        raw=destination.read_bytes();meta={}
        exported=parse_export(raw.decode("utf-8"),manifest["token"],metadata=meta)
        if meta.get("osu_lifts") is not False or set(exported)!={c["id"] for c in manifest["cases"]}:raise ValueError("Capture inventory differs")
        groups=defaultdict(list)
        for c in manifest["cases"]:
            if c["chart_id"] in blocked:groups[c["chart_id"]].append(c)
        if set(groups)!=set(blocked):raise ValueError("Blocked charts absent in capture")
        out=[];resolver=LibraryResolver(root)
        with NativeMinaService(db,dict(config,mina527_cache=False),engine=engine,timeout=30) as service:
            for cid,cases in groups.items():
                observer=Observe(service,cases,exported);entry={"chart_id":cid,"chart_key":blocked[cid]}
                try:
                    item=rows[cid]
                    if item[2]!=blocked[cid] or keys[item[2]]!=1:raise ValueError("Current identity differs")
                    live.verify_live_group(observer,root,item,cases,exported,resolver,sha,binding)
                    entry["status"]="now_exact"
                except (OSError,ValueError,KeyError,TypeError,ArithmeticError,IndexError,NotImplementedError) as exc:
                    entry.update(status="blocked",reason=str(exc))
                entry["scenarios"]=observer.scenarios
                entry["order_checks"]=observer.order_checks
                out.append(entry)
        if live.timing_binding(root)!=binding or file_hash(destination)!=digest(raw):raise ValueError("Capture or timing changed")
    return {"kind":"native527_live_ssr_diagnostics_v1","passed":all(len(x["scenarios"])==2 for x in out),
            "production_rating_changed":False,"admitted":0,"charts":len(out),"rows":out}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("db","folder","admission","output"):p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    try:report=audit(a.db,a.folder,a.admission)
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError,RuntimeError,NotImplementedError) as exc:
        report={"kind":"native527_live_ssr_diagnostics_v1","passed":False,"reason":str(exc),"admitted":0,"production_rating_changed":False}
    write_new(a.output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps(report,indent=2))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
