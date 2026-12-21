"""Exact row-delta publication of a validated desktop read model."""
TABLES={"plays":("score_key",),"library":("chart_id",),
        "skill_scores":("skill","score_key"),"play_charts":("score_key",),"meta":("key",)}

def plan(db,table,rows):
    keys=TABLES[table]
    columns=tuple(r[1] for r in db.execute("PRAGMA table_info("+table+")"))
    positions=tuple(columns.index(k) for k in keys)
    def key(row):return tuple(row[i] for i in positions)
    previous={key(r):r for r in db.execute("SELECT * FROM "+table)}
    seen=set();added=[];changed=[];unchanged=0
    for row in rows:
        row=tuple(row)
        if len(row)!=len(columns):raise ValueError("Desktop row width differs: "+table)
        ident=key(row)
        if ident in seen:raise ValueError("Duplicate desktop row: "+table)
        seen.add(ident)
        old=previous.get(ident)
        if old is None:added.append(row)
        elif old!=row:changed.append(row)
        else:unchanged+=1
    return columns,keys,added,changed,[k for k in previous if k not in seen],unchanged

def publish(db,desired):
    """Caller owns an immediate transaction; never commit independently."""
    if not db.in_transaction:raise ValueError("Desktop publication requires a transaction")
    if set(desired)!=set(TABLES):raise ValueError("Incomplete desktop publication")
    deltas={name:plan(db,name,desired[name]) for name in TABLES}
    # Update parent rows first, then surviving children (including links
    # moving to new charts), then remove obsolete children before parents.
    for name in ("plays","library","skill_scores","play_charts","meta"):
        columns,keys,added,changed,removed,unchanged=deltas[name]
        if not (added or changed):continue
        fields=",".join(columns)
        updates=",".join(c+"=excluded."+c for c in columns if c not in keys)
        db.executemany("INSERT INTO "+name+"("+fields+") VALUES("+",".join("?" for _ in columns)+
                       ") ON CONFLICT("+",".join(keys)+") DO UPDATE SET "+updates,added+changed)
    for name in ("play_charts","skill_scores","plays","library","meta"):
        _,keys,_,_,removed,_=deltas[name]
        if removed:db.executemany("DELETE FROM "+name+" WHERE "+" AND ".join(k+"=?" for k in keys),removed)
    return {name:{"added":len(d[2]),"changed":len(d[3]),"removed":len(d[4]),"unchanged":d[5]} for name,d in deltas.items()}
