"""Read-only diagnostic access to Etterna 0.75.1 cache timing.

The game stores song timing at three and chart-local timing at six decimal places and reloads them.
The cache is not proof of current simfile contents, and this path is
deliberately distinct from standalone normalization. No writes.
"""
import sqlite3
from pathlib import Path

if __package__:
    from .native_mina_normalizer import Timing,pairs
else:
    from native_mina_normalizer import Timing,pairs

def cache_timing(root,source,key,resolver):
    dbpath=(Path(root)/"Cache"/"cache.db").resolve(strict=True)
    if not dbpath.is_relative_to(Path(root).resolve()):raise ValueError("Cache outside Etterna root")
    conn=sqlite3.connect(dbpath.as_uri()+"?mode=ro",uri=True)
    try:
        conn.execute("PRAGMA query_only=ON")
        versions=conn.execute("SELECT VERSION FROM dbinfo").fetchall()
        if versions!=[(248,)]:raise NotImplementedError("Unexpected Etterna cache schema")
        rows=conn.execute("""SELECT st.STEPFILENAME, st.TIMINGDATAID, so.OFFSET,
            so.BPMS,so.STOPS,so.DELAYS,so.WARPS,so.FAKES,
            td.OFFSET,td.BPMS,td.STOPS,td.DELAYS,td.WARPS,td.FAKES
            FROM steps st JOIN songs so ON so.ID=st.SONGID
            LEFT JOIN timingdatas td ON td.ID=st.TIMINGDATAID
            WHERE st.CHARTKEY=? AND st.STEPSTYPE='dance-single'""",(key,)).fetchall()
    finally:conn.close()
    found=[r for r in rows if resolver.source(r[0])==source]
    if len(found)!=1:raise ValueError("Cache chart identity missing or ambiguous")
    r=found[0];values=r[8:14] if r[1] is not None else r[2:8]
    if values[0] is None or not values[1]:raise ValueError("Cache timing missing")
    offset,bpms,stops,delays,warps,fakes=values
    return Timing(pairs(bpms),float(offset),pairs(stops),pairs(delays),pairs(warps),pairs(fakes))
