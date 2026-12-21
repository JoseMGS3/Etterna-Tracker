"""Controlled Etterna Lua export and three-way native SSR comparison.

Only install/restore edit a theme overlay; prepare and compare are read-only
with respect to Etterna. Close the game before install/restore.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import uuid

if __package__:
    from .native_mina_audit import (ROOT, DEFAULT_ENGINE, SKILLS, SCHEMA, desktop_cases,
                                    compare, numbers, request, verify_info)
else:
    from native_mina_audit import (ROOT, DEFAULT_ENGINE, SKILLS, SCHEMA, desktop_cases,
                                   compare, numbers, request, verify_info)

def digest(data):
    return hashlib.sha256(data).hexdigest()

def f32(x):
    return struct.unpack("<f",struct.pack("<f",x))[0]

def serialize_native(raw):
    """Match SerializeNoteData: float32 subtraction from first judgable
    nonempty row, retain row identity, no re-rounding to integer ms."""
    if not raw:raise ValueError("No native rows")
    origin=f32(raw[0][2])
    last=-1;out=[]
    for row,mask,seconds in raw:
        if type(row) is not int or row<=last or type(mask) is not int or not 0<=mask<=15 or not math.isfinite(seconds):
            raise ValueError("Invalid native row")
        last=row
        if mask:out.append([mask,f32(f32(seconds)-origin)])
    if not out or any(t<0 for _,t in out) or any(b[1]<a[1] for a,b in zip(out,out[1:])):
        raise ValueError("Invalid native timing")
    return out

def load_manifest(folder):
    return json.loads((folder/"manifest.json").read_text(encoding="utf-8"))

def write_new(path,data):
    with path.open("xb") as h:h.write(data)

def lua_string(s):
    # Decimal byte escapes avoid Lua/JSON escaping incompatibilities.
    return '"'+''.join("\\%03d"%b for b in str(s).encode("utf-8"))+'"'

def prepare(db,previous,folder):
    sys.path.insert(0,str(ROOT))
    from tracker.desktop_api import readonly
    old=json.loads(previous.read_text(encoding="utf-8"))
    if old.get("kind")!="published_integer_ms_diagnostic":raise ValueError("Expected original diagnostic")
    prior={r["id"]:r for r in old["rows"]}
    cases,skips=desktop_cases(db,len(prior))
    if set(prior)!={c["id"] for c in cases}:
        raise ValueError("Published profile sample changed; rerun the original diagnostic")
    for c in cases:
        p=prior[c["id"]]
        if (p["rate"],p["goal"],p["expected"])!=(c["rate"],c["goal"],c["expected_ssr"]):
            raise ValueError("Profile score changed; rerun original diagnostic")
    with readonly(db,check=True) as con:
        profile=json.loads(con.execute("SELECT value FROM meta WHERE key='profile'").fetchone()[0])
    root=Path(profile["native_root"]).resolve(strict=True)
    token=uuid.uuid4().hex
    destination="Save/native-mina-"+token+".tsv"
    manifest={"schema":"mina527-export-v1","token":token,"root":str(root),"destination":destination,
              "cases":cases,"previous_sha256":digest(previous.read_bytes()),"skips":skips}
    rows=",\n".join("{id="+lua_string(c["id"])+",key="+lua_string(c["chart_key"])+
                    ",rate="+repr(c["rate"])+",goal="+repr(c["goal"])+"}" for c in cases)
    template=(ROOT/"scripts/native_mina_export.lua").read_text(encoding="utf-8")
    actor=template.replace("__CASES__","{\n"+rows+"\n}").replace("__DESTINATION__",lua_string(destination)).replace("__TOKEN__",lua_string(token))
    folder.mkdir(parents=True,exist_ok=False)
    write_new(folder/"manifest.json",json.dumps(manifest,ensure_ascii=True,allow_nan=False).encode())
    write_new(folder/"actor.lua",actor.encode())
    print("Prepared",len(cases),"cases; Etterna root:",root)

def expanded_cases(cases,rates,goals):
    """Keep each real score; add independent native GetSSRs requests."""
    out=[]
    for c in cases:
        out.append(c)
        for rate in rates:
            for goal in goals:
                if (rate,goal)==(c["rate"],c["goal"]):continue
                suffix=digest(f'{rate:.17g}:{goal:.17g}'.encode())[:16]
                out.append(dict(c,id=c["id"]+"-"+suffix,rate=rate,goal=goal,expected_ssr=None))
    if len({c["id"] for c in out})!=len(out):raise ValueError("Duplicate expanded case ID")
    return out


def prepare_expanded(db,folder,limit,rates,goals,formats=None):
    sys.path.insert(0,str(ROOT))
    from tracker.desktop_api import readonly
    cases,skips=desktop_cases(db,limit,formats=formats)
    if not cases:raise ValueError("No eligible native charts")
    with readonly(db,check=True) as con:
        profile=json.loads(con.execute("SELECT value FROM meta WHERE key='profile'").fetchone()[0])
    root=Path(profile["native_root"]).resolve(strict=True)
    token=uuid.uuid4().hex
    destination="Save/native-mina-"+token+".tsv"
    requests=expanded_cases(cases,rates,goals)
    manifest={"schema":"mina527-export-v1","token":token,"root":str(root),
              "destination":destination,"cases":requests,"skips":skips,
              "sample":{"unique_charts":len(cases),"requested_limit":limit,"rates":rates,"goals":goals,"formats":formats}}
    rows=",\n".join("{id="+lua_string(c["id"])+",key="+lua_string(c["chart_key"])+
                    ",rate="+repr(c["rate"])+",goal="+repr(c["goal"])+"}" for c in requests)
    template=(ROOT/"scripts/native_mina_export.lua").read_text(encoding="utf-8")
    actor=template.replace("__CASES__","{\n"+rows+"\n}").replace("__DESTINATION__",lua_string(destination)).replace("__TOKEN__",lua_string(token))
    folder.mkdir(parents=True,exist_ok=False)
    write_new(folder/"manifest.json",json.dumps(manifest,ensure_ascii=True,allow_nan=False).encode())
    write_new(folder/"actor.lua",actor.encode())
    print("Prepared",len(cases),"unique charts,",len(requests),"native requests; Etterna root:",root)


def prepare_targeted(previous_folder,folder,features,limit):
    """Select unique charts from a verified existing manifest; fresh export
    token for a separate live preference/configuration. No preference writes.
    """
    sys.path.insert(0,str(ROOT))
    from tracker.desktop_charts import LibraryResolver
    if __package__:
        from .native_mina_normalizer import source_features
    else:
        from native_mina_normalizer import source_features
    previous=load_manifest(previous_folder)
    root=Path(previous["root"]).resolve(strict=True);resolver=LibraryResolver(root)
    cases=[];seen=set();counts={f:0 for f in features};skips=0
    for c in previous["cases"]:
        if c["chart_key"] in seen:continue
        seen.add(c["chart_key"])
        try:
            path=resolver.source(c["source"])
            if path is None or digest(path.read_bytes())!=c["source_sha256"]:raise ValueError("Source changed")
            found=set(source_features(path))
        except (OSError,ValueError,KeyError,TypeError,IndexError,ArithmeticError):
            skips+=1;continue
        matches=[f for f in features if f in found and counts[f]<limit]
        if not matches:continue
        # Historical SSR cannot be assumed valid under another preference.
        cases.append(dict(c,expected_ssr=None,source_features=sorted(found)))
        for f in matches:counts[f]+=1
    if not cases:raise ValueError("No matching features in existing sample: "+str(counts))
    token=uuid.uuid4().hex;destination="Save/native-mina-"+token+".tsv"
    manifest={"schema":"mina527-export-v1","token":token,"root":str(root),
              "destination":destination,"cases":cases,
              "targeted":{"requested_features":features,"selected_per_feature":counts,
                          "limit_per_feature":limit,"source_skips":skips,"parent_token":previous["token"]}}
    rows=",\n".join("{id="+lua_string(c["id"])+",key="+lua_string(c["chart_key"])+
                    ",rate="+repr(c["rate"])+",goal="+repr(c["goal"])+"}" for c in cases)
    template=(ROOT/"scripts/native_mina_export.lua").read_text(encoding="utf-8")
    actor=template.replace("__CASES__","{\n"+rows+"\n}").replace("__DESTINATION__",lua_string(destination)).replace("__TOKEN__",lua_string(token))
    folder.mkdir(parents=True,exist_ok=False)
    write_new(folder/"manifest.json",json.dumps(manifest,ensure_ascii=True,allow_nan=False).encode())
    write_new(folder/"actor.lua",actor.encode())
    print("Prepared",len(cases),"targeted charts:",counts)


def overlay_path(root,theme,*,rating_only=False):
    if not theme or Path(theme).name!=theme or theme in (".",".."):raise ValueError("Specify the exact active theme folder name")
    root=Path(root).resolve(strict=True)
    base=root/"Themes"/theme/"BGAnimations"
    # Rebirth loads the active profile when leaving the title menu.
    name="ScreenSelectMusic decorations" if rating_only else "ScreenTitleMenu overlay"
    choices=[base/(name+".lua"),base/name/"default.lua"]
    found=[p.resolve(strict=True) for p in choices if p.is_file()]
    if len(found)!=1 or not found[0].is_relative_to(root/"Themes"):
        raise ValueError("Could not identify one local "+name+" for this theme")
    return found[0]

def install(folder,theme):
    m=load_manifest(folder);root=Path(m["root"]).resolve(strict=True)
    rating_only=m.get("rating_only") is True
    path=overlay_path(root,theme,rating_only=rating_only)
    original=path.read_bytes()
    actor=(folder/"actor.lua").read_bytes()
    # Wrap original Lua return value, preserving its varargs and original
    # location for relative LoadActor calls. Nothing is overwritten blindly.
    modified=b"local original = (function(...)\n"+original+b"\nend)(...)\nlocal diagnostic = (function()\n"+actor+b"\nend)()\nreturn Def.ActorFrame {original, diagnostic}\n"
    if original.startswith(b"\xef\xbb\xbf"):raise ValueError("Overlay has BOM; use a UTF-8 overlay without BOM")
    state={"path":str(path),"before":digest(original),"after":digest(modified)}
    write_new(folder/"overlay.backup",original)
    write_new(folder/"install.json",json.dumps(state).encode())
    if path.read_bytes()!=original:raise ValueError("Theme changed during installation")
    tmp=path.with_name(path.name+".mina527.tmp")
    write_new(tmp,modified)
    os.replace(tmp,path)
    print("Installed diagnostic in",path)
    print("Open Etterna and select your profile, then stay in song selection; export:" if rating_only else "Open Etterna to the title menu; export:",root/m["destination"])

def restore(folder):
    state=json.loads((folder/"install.json").read_text(encoding="utf-8"))
    path=Path(state["path"]);original=(folder/"overlay.backup").read_bytes()
    if digest(original)!=state["before"]:raise ValueError("Backup integrity failure")
    current=digest(path.read_bytes())
    if current==state["before"]:
        print("Already restored");return
    if current!=state["after"]:raise ValueError("Overlay changed externally; refusing to overwrite. Backup is overlay.backup")
    tmp=path.with_name(path.name+".mina527.tmp")
    write_new(tmp,original);os.replace(tmp,path)
    print("Restored exact original overlay:",path)

def decode_hex(s):
    return bytes.fromhex(s).decode("utf-8",errors="strict")

def parse_export(text,token,*,metadata=None):
    lines=text.splitlines()
    if len(lines)<2 or lines[0]!="MINA527\t"+token:raise ValueError("Wrong export token")
    result={};current=None;preferences_seen=False;rating_seen=False;snapshot=None;score_rows=[];score_keys=set()
    for line in lines[1:-1]:
        p=line.split("\t")
        if p[0]=="P" and len(p)==3 and current is None and not result and not preferences_seen:
            if p[1]!="LiftsOnOsuHolds" or p[2] not in ("0","1"):raise ValueError("Invalid native preference record")
            preferences_seen=True
            if metadata is not None:metadata["osu_lifts"]=p[2]=="1"
        elif p[0]=="A" and len(p)==10 and current is None and not result and not rating_seen:
            rating_seen=True
            if metadata is not None:
                metadata["profile_guid"]=decode_hex(p[1])
                metadata["live_ratings"]=numbers(dict(zip(SKILLS,map(float,p[2:]))))
        elif p[0]=="B" and len(p)==3 and current is None and not result and snapshot is None:
            if p[1]=="ok":
                count=int(p[2])
                if not 1<=count<=200000:raise ValueError("Invalid score snapshot count")
                snapshot={"status":"ok","count":count}
            elif p[1]=="unavailable":snapshot={"status":"unavailable","reason":decode_hex(p[2])}
            else:raise ValueError("Invalid score snapshot status")
        elif p[0]=="Q" and len(p)==18 and current is None and not result and snapshot and snapshot["status"]=="ok":
            score_key=decode_hex(p[1]);chart_key=decode_hex(p[2]);rate=float(p[3]);goal=float(p[4]);version=int(p[5])
            if not score_key or not chart_key or score_key in score_keys or len(score_rows)>=snapshot["count"] or any(x not in ("0","1") for x in p[6:10]) or not math.isfinite(rate) or rate<=0 or not math.isfinite(goal):
                raise ValueError("Invalid live score record")
            score_keys.add(score_key)
            score_rows.append({"score_key":score_key,"chart_key":chart_key,"rate":rate,"goal":goal,"calc_version":version,
                "valid":p[6]=="1","no_cc":p[7]=="1","failed":p[8]=="1","pb":p[9]=="1",
                "values":numbers(dict(zip(SKILLS,map(float,p[10:]))))})
        elif p[0]=="C" and len(p)==4 and current is None:
            if p[1] in result:raise ValueError("Duplicate case")
            current={"id":p[1],"key":p[2],"filename":decode_hex(p[3]),"raw":[]}
        elif p[0]=="G" and len(p)==2 and current is not None and not current["raw"]:
            earlier=result.get(p[1],{})
            if not earlier.get("raw") or (earlier.get("key"),earlier.get("filename"))!=(current["key"],current["filename"]):
                raise ValueError("Invalid shared native geometry reference")
            current["raw"]=earlier["raw"]
            current["shared_geometry"]=True
        elif p[0]=="R" and len(p)==4 and current is not None and not current.get("shared_geometry"):
            current["raw"].append((int(p[1]),int(p[2]),float(p[3])))
        elif p[0]=="M" and len(p)==9 and current is not None and "live_msd" not in current:
            current["live_msd"]=numbers(dict(zip(SKILLS,map(float,p[1:]))))
        elif p[0]=="S" and len(p)==9 and current is not None:
            current["live_ssr"]=numbers(dict(zip(SKILLS,map(float,p[1:]))))
            result[current["id"]]=current;current=None
        elif p[0]=="E" and len(p)==3 and current is None:
            if p[1] in result:raise ValueError("Duplicate case")
            result[p[1]]={"error":decode_hex(p[2])}
        else:raise ValueError("Invalid export record")
    if snapshot and snapshot["status"]=="ok" and len(score_rows)!=snapshot["count"]:raise ValueError("Incomplete live score snapshot")
    if metadata is not None and snapshot is not None:
        metadata["score_snapshot"]=snapshot
        metadata["score_rows"]=score_rows
    if current is not None or lines[-1]!="END\t"+str(len(result)):raise ValueError("Incomplete export")
    return result

def evaluate(folder,engine,output,tolerance):
    sys.path.insert(0,str(ROOT))
    from tracker.desktop_charts import LibraryResolver
    m=load_manifest(folder);root=Path(m["root"]);resolver=LibraryResolver(root)
    if m.get("sample") or m.get("targeted"):raise ValueError("Expanded or targeted manifest: use native_mina_normalizer_audit.py")
    exported=parse_export((root/m["destination"]).read_text(encoding="utf-8"),m["token"])
    if set(exported)!={c["id"] for c in m["cases"]}:raise ValueError("Export case inventory differs")
    if output.exists():raise FileExistsError(output)
    results=[]
    for c in m["cases"]:
        e=exported[c["id"]];base={"id":c["id"],"chart_key":c["chart_key"],"rate":c["rate"],"goal":c["goal"]}
        try:
            if "error" in e:raise ValueError(e["error"])
            source=resolver.source(c["source"])
            if source is None or resolver.source(e["filename"])!=source or digest(source.read_bytes())!=c["source_sha256"] or e["key"]!=c["chart_key"]:
                raise ValueError("Native filename/key/source hash mismatch")
            native=serialize_native(e["raw"])
            cmd={"command":"ssr","rate":c["rate"],"goals":[c["goal"]]}
            info,b,d=request(engine,[{"command":"info"},dict(cmd,rows=native),dict(cmd,rows=c["rows"])])
            verify_info(info)
            for response in (b,d):
                if response.get("schema")!=SCHEMA or response.get("calc_version")!=527 or response.get("mode")!="ssr" or len(response.get("rows",[]))!=1:
                    raise ValueError("Unexpected engine output: "+str(response.get("error","")))
            live=e["live_ssr"];n=b["rows"][0]["values"];rounded=d["rows"][0]["values"]
            results.append(dict(base,native_rows=len(native),rounded_rows=len(c["rows"]),
                live_vs_native=compare(live,n,tolerance),
                native_vs_rounded=compare(n,rounded,tolerance),
                live_vs_rounded=compare(live,rounded,tolerance),
                stored_vs_live=compare(c["expected_ssr"],live,tolerance),
                stored_vs_native=compare(c["expected_ssr"],n,tolerance)))
        except (OSError,ValueError,KeyError,TypeError,ArithmeticError,subprocess.SubprocessError) as exc:
            results.append(dict(base,error=str(exc)))
    valid=[r for r in results if "error" not in r]
    summary={}
    for k in ("live_vs_native","native_vs_rounded","live_vs_rounded","stored_vs_live","stored_vs_native"):
        summary[k]={"matches":sum(r[k]["within_tolerance"] for r in valid),"comparable":len(valid),
                    "max_abs_error":max((r[k]["max_abs_error"] for r in valid),default=None)}
    report={"kind":"etterna_native_three_way","token":m["token"],"engine_sha256":digest(engine.read_bytes()),
            "attempted":len(results),"comparable":len(valid),"tolerance":tolerance,"comparisons":summary,"rows":results,
            "passed":len(valid)==len(results)>0 and summary["live_vs_native"]["matches"]==len(results),
            "native_parity_proven":False}
    output.parent.mkdir(parents=True,exist_ok=True)
    write_new(output,json.dumps(report,indent=2,allow_nan=False).encode())
    print(json.dumps({k:v for k,v in report.items() if k!="rows"},indent=2))
    return 0 if report["passed"] else 1

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    a=sub.add_parser("prepare");a.add_argument("--desktop-db",type=Path,required=True);a.add_argument("--previous-report",type=Path,required=True);a.add_argument("--folder",type=Path,required=True)
    a=sub.add_parser("prepare-expanded");a.add_argument("--desktop-db",type=Path,required=True);a.add_argument("--folder",type=Path,required=True);a.add_argument("--limit",type=int,default=500);a.add_argument("--rates",type=float,nargs="+",default=[.9,1.,1.1]);a.add_argument("--goals",type=float,nargs="+",default=[.93,.965]);a.add_argument("--formats",choices=["sm","ssc","osu"],nargs="+")
    a=sub.add_parser("prepare-targeted");a.add_argument("--previous-folder",type=Path,required=True);a.add_argument("--folder",type=Path,required=True);a.add_argument("--features",nargs="+",choices=["sm_negative_bpm","sm_fast_bpm","sm_negative_stop","osu_holds","osu_overlapping_holds","osu_touching_holds"],required=True);a.add_argument("--limit-per-feature",type=int,default=30)
    a=sub.add_parser("install");a.add_argument("--folder",type=Path,required=True);a.add_argument("--theme",required=True)
    a=sub.add_parser("restore");a.add_argument("--folder",type=Path,required=True)
    a=sub.add_parser("compare");a.add_argument("--folder",type=Path,required=True);a.add_argument("--output",type=Path,required=True);a.add_argument("--engine",type=Path,default=DEFAULT_ENGINE);a.add_argument("--tolerance",type=float,default=.01)
    a=p.parse_args()
    if a.command=="prepare":prepare(a.desktop_db,a.previous_report,a.folder)
    elif a.command=="prepare-expanded":
        if not 1<=a.limit<=500 or len(a.rates)*len(a.goals)>12 or len(set(a.rates))!=len(a.rates) or len(set(a.goals))!=len(a.goals) or any(not math.isfinite(x) or not .7<=x<=2 for x in a.rates) or any(not math.isfinite(x) or not 0<x<=1 for x in a.goals):
            p.error("Invalid expanded sample limits")
        prepare_expanded(a.desktop_db,a.folder,a.limit,a.rates,a.goals,a.formats)
    elif a.command=="prepare-targeted":
        if not 1<=a.limit_per_feature<=100 or len(set(a.features))!=len(a.features):p.error("Invalid targeted limits")
        prepare_targeted(a.previous_folder,a.folder,a.features,a.limit_per_feature)
    elif a.command=="install":install(a.folder,a.theme)
    elif a.command=="restore":restore(a.folder)
    else:
        if not math.isfinite(a.tolerance) or not 0<a.tolerance<=1:p.error("Invalid tolerance")
        return evaluate(a.folder,a.engine.resolve(strict=True),a.output,a.tolerance)
    return 0

if __name__=="__main__":raise SystemExit(main())
