"""Presentation helpers; never alter score eligibility or native files."""
from collections import Counter
from datetime import date
from pathlib import Path
import base64
import re
import struct

# Etterna pinned Grade.cpp; mid grades always enabled for this presentation.
GRADES=((.999935,"AAAAA"),(.9998,"AAAA:"),(.9997,"AAAA."),(.99955,"AAAA"),
        (.999,"AAA:"),(.998,"AAA."),(.997,"AAA"),(.99,"AA:"),(.965,"AA."),
        (.93,"AA"),(.9,"A:"),(.85,"A."),(.8,"A"),(.7,"B"),(.6,"C"),(-float("inf"),"D"))

def grade_for(wife,stored_grade):
    if str(stored_grade or "").casefold().endswith("failed"):return "F"
    if wife is None:return None
    f32=lambda x:struct.unpack("f",struct.pack("f",x))[0]
    return next(label for limit,label in GRADES if f32(wife)>=f32(limit))

def j4_accuracy(play):
    # Failed native scores deliberately have SSRNormPercent=0. No fabricated J4.
    if play.get("wife_version")!=3 or str(play.get("grade") or "").casefold().endswith("failed"):return None
    v=play.get("ssr_norm_percent")
    if v is not None and 0<v<=1:return v
    # A recorded Wife3 score played at exactly J4 needs no normalization.
    v=play.get("wife_score")
    return v if play.get("judge_scale")==1 and v is not None and 0<=v<=1 else None

def activity(rows):
    counts=Counter()
    for row in rows:
        try:counts[date.fromisoformat((row.get("date_time") or "")[:10])]+=1
        except ValueError:continue
    days=sorted(counts)
    peak=min(days,key=lambda d:(-counts[d],d)) if days else None
    best=run=0;prev=None;start=best_start=best_end=None
    for day in days:
        if prev is None or (day-prev).days!=1:start=day;run=0
        run+=1
        if run>best:best=run;best_start=start;best_end=day
        prev=day
    return {"active_days":len(days),"best_day":peak.isoformat() if peak else None,
            "best_day_plays":counts[peak] if peak else 0,"longest_streak":best,
            "streak_start":best_start.isoformat() if best_start else None,
            "streak_end":best_end.isoformat() if best_end else None}

def avatar_data(root,guid):
    # The native theme stores GUID -> avatar path in Save/<theme>_settings/assetsConfig.lua.
    # Read only simple serialized table entries, never evaluate Lua.
    root=Path(root).resolve()
    base=root/"Assets/Avatars"
    prefs=root/"Save/Preferences.ini"
    theme=None
    try:
        match=re.search(r"(?im)^Theme\s*=\s*([^\r\n]+)",prefs.read_text(encoding="utf-8-sig",errors="replace"))
        if match:theme=match.group(1).strip()
    except OSError:pass
    configs=sorted((root/"Save").glob("*_settings/assetsConfig.lua"))
    if theme:
        configs=[p for p in configs if p.parent.name.casefold()==(theme+"_settings").casefold()]
    paths=set()
    for config in configs:
        try:
            if not config.resolve().is_relative_to(root/"Save") or config.stat().st_size>1024*1024:continue
            s=config.read_text(encoding="utf-8-sig",errors="replace")
            block=re.search(r'\bavatar\s*=\s*\{([^{}]*)\}',s,re.S)
            if not block or not guid:continue
            key=re.escape(guid)
            match=re.search(r'(?:\[\s*["\x27]'+key+r'["\x27]\s*\]|(?<![\w])'+key+r')\s*=\s*"((?:\\.|[^"\\])*)"',block.group(1))
            if match:
                raw=match.group(1).replace("\\\\","\\").replace('\\"','"').replace("\\","/")
                paths.add(raw)
        except OSError:continue
    options=list(paths) if len(paths)==1 else []
    options.append("Assets/Avatars/_fallback.png")
    for raw in options:
        try:
            p=(root/raw.lstrip("/")).resolve(strict=True)
            if not p.is_relative_to(base.resolve()) or not 0<p.stat().st_size<=2*1024*1024:continue
            data=p.read_bytes()
            mime="image/png" if data.startswith(b"\x89PNG\r\n\x1a\n") else "image/jpeg" if data.startswith(b"\xff\xd8\xff") else None
            if mime:return "data:"+mime+";base64,"+base64.b64encode(data).decode("ascii")
        except OSError:continue
    return None

def rejection_details(r,audit):
    # Prefer concrete pipeline diagnostics to a generic status, retain distinctions.
    out=[]
    def add(value):
        if isinstance(value,str) and value and value not in out:out.append(value[:500])
    if r.get("native_validity_policy")=="explicit_false":add("Etterna marked this score invalid")
    if r.get("status")=="diagnostic_simulated":
        if r.get("diagnostic_dan1_floor"):add("Diagnostic Dan 1 floor; not eligible for credit")
        if r.get("diagnostic_source_recovery"):add("Diagnostic source recovery; not eligible for credit")
        if r.get("native_validity_policy")!="explicit_false":add("Diagnostic simulation only; full rating not validated")
    for k in ("reason","input_sequence_status","chart_status","partial_simulation_unavailable",
              "source_candidate_failure","diagnostic_source_failure","variant_trial_failure"):
        add(r.get(k))
    mods=r.get("invalid_modifiers")
    if mods:add("Incompatible modifiers: "+", ".join(map(str,mods)) if isinstance(mods,list) else "Incompatible modifiers: "+str(mods))
    for v in (audit.get("rejections") or {}).values():
        if v=="below_bar":add("Below the minimum Dan credit accuracy")
        elif v=="low_od":add("OD below the eligible Dan range")
        elif isinstance(v,str) and v.startswith("excluded_status:") and out:continue
        else:add(v)
    if not out:add(str(r.get("status") or "Unknown reason"))
    return out[:12]
