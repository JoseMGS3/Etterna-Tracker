"""Multichart candidate transport; preserve exact per-command cache keys."""
from collections import OrderedDict
from time import perf_counter
from . import native_mina_library as lib
from .native_mina_service import commands_for,MAX_COMMANDS,MAX_BATCH_BYTES
from .native_mina_perf import encode,validate
from .native_mina_export import digest
from .native_mina_audit import verify_info
from .native_mina_normalizer_audit import ordinal
from tracker.desktop_charts import local_simfile
from .native_mina_legacy_sm import recover_sm
from .native_mina_legacy_overlay import EVIDENCE
from . import native_mina_live_geometry as live_geometry
from .native_mina_timing_provider import prepare as native_prepare

# Bounded in-process cache of geometry only, not source verdicts. Every
# hit still requires strict current source bytes, identity and timing binding.
_GEOMETRY=OrderedDict()
MAX_GEOMETRY_ROWS=300000
MAX_GEOMETRY_CHARTS=128

def geometry_rows(root,item,v,source,proof,index,native,*,session=False):
    key=(str(root),str(source),v["variant_key"],proof,v.get("timing"),v.get("timing_binding"),
         v.get("source_evidence"),v["rows_sha256"],v["row_count"],v.get("engine_sha256"))
    hit=_GEOMETRY.get(key) if session else None
    if hit is not None:
        _GEOMETRY.move_to_end(key)
        return hit,True
    if native:
        n,evidence,verify=native_prepare(root,item[0],item[2],v["variant_key"])
        if evidence["source_digest"]!=proof:raise ValueError("Native source snapshot changed")
        verify()
    else:n={"rows":recover_sm(source,index)} if v.get("source_evidence")==EVIDENCE else lib.normalize(source,index,emulate_cache=True,use_lifts=False)
    rows=n["rows"]
    if digest(encode(rows))!=v["rows_sha256"] or len(rows)!=v["row_count"]:raise ValueError("SSR geometry differs from the analyzed MSD source")
    if session and len(rows)<=MAX_GEOMETRY_ROWS:
        while _GEOMETRY and (len(_GEOMETRY)>=MAX_GEOMETRY_CHARTS or sum(len(x) for x in _GEOMETRY.values())+len(rows)>MAX_GEOMETRY_ROWS):
            _GEOMETRY.popitem(last=False)
        _GEOMETRY[key]=rows
    return rows,False

def prepare_group(root,item,v,requests,*,session=False,metrics=None):
    # Diagnostic/direct callers normalize afresh. Only the desktop session
    # opts in after strict source and timing dependency verification.
    start=perf_counter()
    source=local_simfile(root,item[0])
    if source is None:raise ValueError("Stale native library source")
    tokens,proof,hashes=lib.source_snapshot(root,source,strict=True)
    native=v.get("source_evidence")==live_geometry.EVIDENCE
    if (v.get("inventory_identity")!=lib.identity(item) or tokens!=v.get("stat_digest")
        or proof!=v.get("source_digest") or (not native and (v.get("timing")!=lib.TIMING or v.get("comparison")!="exact_cache_match"))
        or (native and not live_geometry.valid_record(v,v.get("engine_sha256"),live_geometry.timing_binding(root)))):
        raise ValueError("Stale native library source")
    index=ordinal({"variant_key":v["variant_key"],"source_sha256":hashes[str(source)]})
    if metrics is not None:metrics["prepare_source_and_identity"]+=perf_counter()-start
    start=perf_counter()
    rows,hit=geometry_rows(root,item,v,source,proof,index,native,session=session)
    if metrics is not None:metrics["prepare_normalization"]+=perf_counter()-start
    start=perf_counter()
    specs=[{"command":"ssr","rate":chart["analysis_rate"],"goals":[target]} for chart,target in requests]
    try:commands=commands_for(rows,specs)
    except ValueError:
        # A group may exceed the transport budget even though each command
        # is legal. Preserve original per-command checks in that case.
        commands=[commands_for(rows,[spec])[0] for spec in specs]
    if digest(encode(commands[0]["rows"]))!=v["rows_sha256"] or len(rows)!=v["row_count"]:
        raise ValueError("SSR geometry differs from the analyzed MSD source")
    def check():
        if native and live_geometry.timing_binding(root)!=v.get("timing_binding"):raise ValueError("Native timing binding changed")
        if local_simfile(root,item[0])!=source or lib.source_snapshot(root,source,strict=True)[:2]!=(tokens,proof):
            raise ValueError("Source timing dependencies changed")
    if metrics is not None:metrics["prepare_commands_and_digest"]+=perf_counter()-start
    start=perf_counter()
    check()
    if metrics is not None:metrics["prepare_source_recheck"]+=perf_counter()-start
    check.geometry_session_hit=hit
    return commands,check

def chunks(commands):
    group=[];size=0;row_sizes={}
    for c in commands:
        # Canonical JSON object length is the length of its non-row fields,
        # plus the encoded row list and the eight bytes for comma/key/colon.
        # commands_for shares validated rows within one group.
        key=id(c["rows"])
        if key not in row_sizes:row_sizes[key]=len(encode(c["rows"]))
        n=len(encode({k:v for k,v in c.items() if k!="rows"}))+row_sizes[key]+8+1
        if group and (len(group)>=MAX_COMMANDS or size+n>MAX_BATCH_BYTES):
            yield group;group=[];size=0
        group.append(c);size+=n
    if group:yield group

def run_commands(service,commands):
    service._check()
    if not 1<=len(commands)<=MAX_COMMANDS:raise ValueError("Invalid multichart batch size")
    if service.backend is not None:
        info,*answers=service.backend.request(service.engine,[{"command":"info"}]+commands)
    else:
        info,*answers=service._transport(service.engine,[{"command":"info"}]+commands)
    verify_info(info)
    if len(answers)!=len(commands):raise ValueError("Incomplete native engine batch")
    for c,a in zip(commands,answers):validate(c,a)
    service._check()
    return answers
