import React,{useState} from "react";
import {skills} from "./api";
import type {Insights} from "./api";
const colors=["#8f6bd8","#6f87d8","#b06bc0","#ad6b5d","#c66f84","#c59a5c","#83a86f"];
const count=(n:number)=>n.toLocaleString("en-US");
const num=(n:number|null,d=1,suffix="")=>n==null?"—":n.toFixed(d)+suffix;
const span=(s:number|null)=>{if(s==null)return "—";const m=Math.round(s/60);return m>=60?Math.floor(m/60)+"h "+m%60+"m":m+"m"};
const hour=(n:number)=>String(n).padStart(2,"0")+":00";
const days=["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"];
function Card({name,accent,right,children}:{name:string;accent:string;right?:string;children:React.ReactNode}){
  return <section className="panel insights insight-card"><div className="insight-heading"><h2><i style={{background:accent}}/>{name}</h2>{right&&<small>{right}</small>}</div>{children}</section>
}
function Stat({name,value,sub,title}:{name:string;value:string;sub?:string;title?:string}){
  return <div className="insight-stat" title={title}><small>{name}</small><strong>{value}</strong>{sub&&<small>{sub}</small>}</div>
}
function Empty({children}:{children:React.ReactNode}){return <p className="muted foot insight-empty">{children}</p>}
function Rhythm({rhythm:r}:{rhythm:Insights["rhythm"]}){
  const [active,setActive]=useState<number|null>(null);
  const max=Math.max(1,...r.hours);
  return <Card name="When you play" accent="#57aeba" right="Local time">
    {r.sample===0?<Empty>No timed plays available.</Empty>:<>
      <div className="rhythm-bars" onMouseLeave={()=>setActive(null)}>
        {r.hours.map((n,i)=><button type="button" key={i} title={hour(i)+" · "+count(n)+" plays"} aria-label={hour(i)+": "+count(n)+" plays"} onMouseEnter={()=>setActive(i)} onFocus={()=>setActive(i)} onBlur={()=>setActive(null)} onClick={()=>setActive(i)}><span className={active===i?"highlight":""} style={{height:(n?Math.max(4,n/max*100):0)+"%"}}/></button>)}
      </div>
      <div className="rhythm-labels"><small>00</small><small>06</small><small>12</small><small>18</small><small>23</small></div>
      <div className="insight-summary" aria-live="polite">{active==null?<>{r.peak_hour!=null&&<>Most active around <b>{hour(r.peak_hour)}</b></>}{r.peak_weekday!=null&&<>, mostly on <b>{days[r.peak_weekday]}</b></>}.</>:<><b>{hour(active)}</b> · {count(r.hours[active])} plays ({num(100*r.hours[active]/r.sample,1,"%")})</>}</div>
    </>}
  </Card>
}
export function InsightCards({data,total}:{data:Insights;total:number}){
  const d=data.diet,m=data.mods,s=data.sessions,j=data.judgements;
  return <>
    <Card name="What you play" accent={colors[skills.indexOf(d.rows[0]?.skill??"Overall")-1]??"var(--accent)"} right={count(d.analyzed)+" analyzed"}>
      {d.rows.length?<><div className="diet-bars">{d.rows.map(x=><div className="diet-row" key={x.skill} title={count(x.plays)+" of "+count(d.analyzed)+" classified plays"}><span>{x.skill}</span><span className="skill-track"><span style={{width:(x.plays/d.rows[0].plays*100)+"%",background:colors[skills.indexOf(x.skill)-1]}}/></span><b>{num(x.pct,1,"%")}</b><small>{count(x.plays)}</small></div>)}</div><div className="insight-summary">{num(d.rows[0].pct,1,"%")} of your analyzed 4K plays are <b>{d.rows[0].skill}</b>.</div><small className="insight-coverage">{count(d.analyzed)} / {count(total)} classified · dominant native MSD</small></>:<Empty>No classified charts available.</Empty>}
    </Card>
    <Rhythm rhythm={data.rhythm}/>
    <Card name="Mods" accent="#d8a657">
      {m.rows.length?<div className="mods-grid">{m.rows.map(x=><div key={x.mod} title={count(x.plays)+" of "+count(m.sample)+" scores with modifier metadata"}><b>{x.mod}</b><strong>{num(x.pct,1,"%")}</strong></div>)}</div>:<Empty>{m.sample?"No supported gameplay modifiers recorded.":"No modifier metadata available."}</Empty>}
      <small className="insight-coverage" title="Only known non-visual modifiers. Scores may use multiple modifiers.">{count(m.sample)} / {count(total)} scores with modifier data</small>
    </Card>
    <Card name="Sessions" accent="#d8a657" right={count(s.total)+" total"}>
      <div className="insight-stats three"><Stat name="Avg duration" value={span(s.avg_seconds)}/><Stat name="Plays / session" value={num(s.avg_plays)}/><Stat name="Longest" value={span(s.longest?.seconds??null)} sub={s.longest?count(s.longest.plays)+" plays · "+s.longest.day:undefined}/></div>
      <small className="insight-coverage" title="Estimated elapsed span from recorded score timestamps and PlayedSeconds; not active playtime.">{s.gap_minutes}m inactivity · {count(s.duration_sessions)}/{count(s.total)} durations estimated</small>
    </Card>
    <Card name="Judgements" accent="var(--accent)" right={count(j.plays)+" analyzed"}>
      <div className="insight-stats two"><Stat name="MAX:300 ratio" value={num(j.max_ratio,2)} title="MAX divided by regular 300; undefined when no regular 300s"/><Stat name="Misses" value={num(j.miss_per_1k)} sub="per 1k notes" title="Per 1,000 judgment events; LN releases may be counted separately"/></div>
      <div className="insight-stats two accuracy-stats"><Stat name="Accuracy V1" value={num(j.accuracy_v1,2,"%")}/><Stat name="Accuracy V2" value={num(j.accuracy_v2,2,"%")}/></div>
      <small className="insight-coverage" title="One validated primary replay judgment vector per score; V1 and V2 weighting on the same vector. Diagnostic and incomplete replays excluded.">{count(j.plays)} / {count(total)} verified plays</small>
    </Card>
  </>
}
