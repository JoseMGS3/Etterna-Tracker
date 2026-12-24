"""4K Hybrid side assignment, pinned to Mania Hub player clear policy.

Reference: ed96e5341fa5d73d13dbccbb2556c1aedee14a68
algorithms/player/dan-clears.ts: danClearTargetFor, danMinOdFor, collectDanClears
algorithms/player/skill-ratings.ts: hybridRiceCreditFor, hybridLnCreditFor
algorithms/classification/chart-analysis.ts: hybridLnSectionsCredit

Etterna uses the already frozen reference OD and exact played rate.
No ranked-osu OD exemption is inferred. All outputs are non-accrediting.
"""
import math

from .dan import supported_half
from .theoretical_credit import UPSTREAM_REVISION, theoretical_credit_4k

POLICY="hybrid_4k_side_evidence_v1"


def finite(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)


def target(half,side,role):
    if not supported_half(half) or half["family"]!=("rice" if side=="rc" else "ln"):
        return None
    return {"side":side,"role":role,"raw_dan":max(.5,half["raw_dan"]),
            "source_raw_dan":half["raw_dan"],"label":half.get("display_name") or half.get("label"),
            "difficulty_source":"chart_half"}


def ln_window_audit(notes):
    """Reproduce the pinned 4K section cut for explanation, never rate a cut."""
    from collections import defaultdict
    if not notes or any(not finite(h) or (t is not None and
            (not finite(t) or t<=h)) for _,h,t in notes):
        return None
    first=min(h for _,h,_ in notes)
    windows=defaultdict(lambda:[0,0])
    for _,head,tail in notes:
        counts=windows[math.floor((head-first)/10000)]
        counts[0]+=1
        counts[1]+=tail is not None
    kept=sum(n for n,holds in windows.values() if n>=8 and holds/n>=.45)
    return {"total_notes":len(notes),"kept_notes":kept,
            "note_share":math.floor(kept/len(notes)*10000+.5)/10000}


def hybrid_targets(verdict,row):
    base=verdict["rate_verdicts"]["1"]
    info=base.get("tile_base") or {}
    parsed=info.get("classification") or {}
    rate=row.get("rate")
    od=verdict["reference_od"]
    if (row.get("category")!="hybrid" or row.get("hybrid") is not True
            or base.get("upstream_revision")!=UPSTREAM_REVISION
            or row.get("upstream_revision")!=UPSTREAM_REVISION
            or base.get("rate")!=1 or base.get("od")!=od or row.get("od")!=od
            or info.get("policy")!="upstream_lean_base_v1" or parsed.get("keyCount")!=4
            or not finite(rate) or rate<=0 or not finite(od)):
        raise ValueError("unverified Hybrid side analysis")
    if rate==1:
        # Upstream chartIsLn: with effective ratio, both raw hold share
        # and effective ratio must clear their thresholds.
        hold=parsed.get("lnRatio")
        effective=parsed.get("lnEffectiveRatio")
        if not finite(hold) or not 0<=hold<=1:
            raise ValueError("Hybrid hold ratio unavailable")
        reads_ln=hold>=.45 and (not finite(effective) or effective>=.4)
        primary="ln" if reads_ln else "rc"
    else:
        family=(row.get("primary") or {}).get("family")
        if family not in ("rice","ln"):
            raise ValueError("played-rate Hybrid primary unavailable")
        primary="ln" if family=="ln" else "rc"
    source=row.get("rice" if primary=="rc" else "ln")
    targets=[]
    rejected={}
    main=target(source,primary,"primary")
    if main is not None:
        targets.append(main)
    else:
        rejected[primary]="primary chart half unresolved"
    secondary="rc" if primary=="ln" else "ln"
    if base.get("hybrid") is not True:
        rejected[secondary]="base chart is not a verified Hybrid"
    elif primary=="ln":
        if rate not in (1.,1.5,.75):
            rejected["rc"]="secondary Rice credit not defined at this rate"
        elif rate!=1 and (row.get("primary") or {}).get("family")!="ln":
            rejected["rc"]="played-rate LN-primary Hybrid not verified"
        else:
            rice=target(row.get("rice"),"rc","secondary")
            if rice is None:
                rejected["rc"]="secondary Rice half unresolved"
            else:
                targets.append(rice)
    elif rate!=1:
        rejected["ln"]="secondary LN credit requires 1.0x"
    else:
        section=parsed.get("lnSections")
        if not finite(parsed.get("lnRatio")) or parsed["lnRatio"]<.35:
            rejected["ln"]="hold share below 35 percent"
        elif info.get("ln_sections_error"):
            rejected["ln"]="LN section analysis failed: "+str(info["ln_sections_error"])
        elif section is None:
            cut=verdict.get("ln_window_audit")
            if (base.get("primary") or {}).get("family")!="rice":
                rejected["ln"]="LN section analysis skipped: upstream primary is not Rice"
            elif cut and cut["kept_notes"]<100:
                rejected["ln"]=f"LN section analysis: {cut['kept_notes']} notes retained, 100 required"
            elif cut and finite(cut.get("note_share")) and cut["note_share"]<.30:
                rejected["ln"]="LN section note share below 30 percent"
            elif cut:
                rejected["ln"]="LN section analysis: no upstream LN table rating"
            else:
                rejected["ln"]="verified LN section analysis unavailable"
        elif (not isinstance(section,dict) or not finite(section.get("version"))
                or section["version"]!=1 or not finite(section.get("noteShare"))
                or not 0<=section["noteShare"]<=1):
            rejected["ln"]="LN section analysis: invalid section evidence"
        elif section["noteShare"]<.30:
            rejected["ln"]="LN section note share below 30 percent"
        elif (not finite(section.get("rawDan")) or not isinstance(section.get("label"),str)
                or not section["label"].strip() or not source or not finite(source.get("raw_dan"))):
            rejected["ln"]="LN section or Rice difficulty unavailable"
        elif section["rawDan"]-source["raw_dan"]<.5:
            rejected["ln"]="LN sections less than 0.5 Dan above Rice"
        else:
            targets.append({"side":"ln","role":"secondary","raw_dan":section["rawDan"],
                "source_raw_dan":section["rawDan"],"label":section["label"],
                "difficulty_source":"ln_sections","section_note_share":section["noteShare"],
                "section_version":section["version"]})
    allowed=[]
    for t in targets:
        floor=7. if t["side"]=="ln" else 5.5
        if od<floor:
            rejected[t["side"]]="reference OD below side floor"
        else:
            allowed.append(dict(t,od_floor=floor))
    return primary,allowed,rejected


def evaluate_hybrid_sides(verdict,row,request,simulation,judge,*,exclusion_reason=None):
    """Judge each side independently; never use V1 conversion of V2 counts."""
    if ("partial_note_indices" in request or simulation.get("full_attempt") is False
            or request.get("chart_category")!="hybrid" or simulation.get("chart_category")!="hybrid"
            or simulation.get("status")!="simulated"):
        raise ValueError("verified full Hybrid simulation required")
    primary,targets,rejected=hybrid_targets(verdict,row)
    base=verdict["rate_verdicts"]["1"]
    out={"policy":POLICY,"upstream_revision":UPSTREAM_REVISION,"primary_side":primary,
         "rate":row["rate"],"reference_od":verdict["reference_od"],
         "od_policy":"frozen_etterna_reference_od_without_ranked_exemption",
         "sides":{},"unavailable_sides":rejected,"credit_eligible":False,"player_dan_credit":None}
    if verdict.get("ln_window_audit"):
        out["ln_window_audit"]=verdict["ln_window_audit"]
    for t in targets:
        side=t["side"]
        item=dict(t,credit_eligible=False,player_dan_credit=None)
        out["sides"][side]=item
        try:
            sim=simulation if side=="ln" else judge.judge(dict(request,chart_category="rice"))
            if (sim.get("accuracy_mode")!=("stable" if side=="rc" else "stable-scorev2")
                    or sim.get("player_dan_credit") is not None
                    or sim.get("full_attempt") is False
                    or sim.get("rate")!=row["rate"] or sim.get("od")!=verdict["reference_od"]):
                raise ValueError("Hybrid side simulation semantics differ")
            item["simulation"]=sim
            if side=="rc":
                try:
                    tile=judge.rice_tiles(base,row,hybrid_rice_side=True)
                    if t["role"]=="secondary":
                        tile=dict(tile,secondary_tiles=[v for v in tile["secondary_tiles"] if v!="speed"])
                    item["rice_tile_evidence"]=tile
                except (OSError,ValueError,TypeError,KeyError,AttributeError,ArithmeticError) as exc:
                    item["rice_tile_unavailable"]=str(exc)
            if exclusion_reason is not None:
                item["credit_formula"]=theoretical_credit_4k(chart_dan=t["raw_dan"],
                    side=side,simulation=sim,
                    primary_tile=item.get("rice_tile_evidence",{}).get("primary_tile"),
                    od_assigned=True,full_attempt=True,exclusion_reason=exclusion_reason)
        except (OSError,ValueError,TypeError,KeyError,AttributeError,ArithmeticError) as exc:
            item["unavailable"]=str(exc)
    return out
