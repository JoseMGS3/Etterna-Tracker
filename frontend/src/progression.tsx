import {useEffect,useMemo,useState} from "react";
import {getProgression,getScore,skills} from "./api";
import type {HistoryPoint,Play,Progression} from "./api";
import {DanBadge,msdColor} from "./presentation";
const danAxes=["rice","ln","jack","tech","speed","stamina"];
const names:Record<string,string>={rice:"Regular",ln:"LN",jack:"Jack",tech:"Tech",speed:"Speed",stamina:"Stamina"};
const palette=["#e173a6","#89b6df","#ec6a9c","#83cf6b","#5ab2f2","#ad6b5d","#c59a5c","#b06bc0"];
const fmt=(v:number|null|undefined)=>v==null?"—":v.toFixed(2);
const day=(s:string)=>Date.parse(s+"T00:00:00Z")/86400000;
const label=(s:string)=>names[s]??s;
export function ProgressionPage({revision,onOpen}:{revision:number;onOpen:(p:Play)=>void}){
 const [data,setData]=useState<Progression|null>(null),[error,setError]=useState(""),[mode,setMode]=useState<"dan"|"native">("dan"),[range,setRange]=useState(0),[selected,setSelected]=useState<string[]>(["rice","ln"]),[hover,setHover]=useState<number|null>(null),[fixed,setFixed]=useState<number|null>(null),[playError,setPlayError]=useState("");
 useEffect(()=>{let active=true;setError("");getProgression().then(d=>{if(active)setData(d)},e=>{if(active)setError(String(e))});return()=>{active=false}},[revision]);
 const all=data?.[mode].points??[];
 const axes=mode==="dan"?danAxes:[...skills];
 const points=useMemo(()=>{if(!all.length||!range)return all;const cut=day(all[all.length-1].date)-range;const idx=all.findIndex(p=>day(p.date)>=cut);return all.slice(Math.max(0,idx-1))},[all,range]);
 const ix=hover??fixed??points.length-1,point=points[Math.max(0,Math.min(ix,points.length-1))];
 const values=points.flatMap(p=>selected.map(k=>p.ratings[k])).filter((v):v is number=>v!=null&&Number.isFinite(v));
 const min=values.length?Math.max(0,Math.floor(Math.min(...values)-.3)):0,max=values.length?Math.max(min+1,Math.ceil(Math.max(...values)+.3)):1;
 const left=47,right=790,top=14,bottom=230,first=points.length?day(points[0].date):0,last=points.length?day(points[points.length-1].date):first;
 const X=(p:HistoryPoint)=>left+(right-left)*(last===first?.5:(day(p.date)-first)/(last-first)),Y=(v:number)=>bottom-(bottom-top)*(v-min)/(max-min);
 const color=(k:string)=>palette[axes.indexOf(k)%palette.length];
 function changeMode(m:"dan"|"native"){setMode(m);setSelected(m==="dan"?["rice","ln"]:["Overall"]);setHover(null);setFixed(null)}
 function toggle(k:string){setSelected(old=>old.includes(k)?old.length===1?old:old.filter(x=>x!==k):[...old,k])}
 function line(k:string){let d="",prev=false;for(const p of points){const v=p.ratings[k];if(v==null){prev=false;continue}d+=(prev?" L":" M")+X(p).toFixed(2)+" "+Y(v).toFixed(2);prev=true}return d}
 function nearest(x:number){if(!points.length)return null;const target=first+(Math.max(left,Math.min(right,x))-left)/(right-left)*(last-first);let low=0,high=points.length-1;while(low<high){const mid=(low+high)>>1;if(day(points[mid].date)<target)low=mid+1;else high=mid}return low>0&&Math.abs(day(points[low-1].date)-target)<=Math.abs(day(points[low].date)-target)?low-1:low}
 async function open(key:string){setPlayError("");try{onOpen(await getScore(key))}catch(e){setPlayError(String(e))}}
 if(error)return <section className="panel error">{error}</section>;
 if(!data)return <section className="panel">Loading progression…</section>;
 const current=mode==="dan"?data.dan.current:data.native.current;
 const changed=point&&points.indexOf(point)>0?points[points.indexOf(point)-1]:null;
 return <><h1>progression</h1><div className="tabs progression-tabs"><button className={mode==="dan"?"active":""} onClick={()=>changeMode("dan")}>Dan progression</button><button className={mode==="native"?"active":""} onClick={()=>changeMode("native")}>Profile rating (MSD)</button></div>
 <div className="progress-head">{(mode==="dan"?["rice","ln"]:["Overall",...selected.filter(k=>k!=="Overall")]).map(k=>{const d=mode==="dan"?data.dan.current[k]:null;const value=mode==="dan"?d?.final_raw:data.native.current[k];return <section key={k} className="panel progress-current"><small>{label(k)} · saved current</small><strong style={{color:mode==="native"?msdColor(value):color(k)}}>{fmt(value)}</strong>{d&&<DanBadge label={d.final_label} side={k==="ln"?"ln":"rc"}/>}<small>{mode==="dan"?"Calculated / verified floor":"Native profile rating"}</small></section>})}</div>
 <section className="panel progress-panel"><div className="progress-toolbar"><h2>{mode==="dan"?"Calculated Dan history":"Reconstructed profile rating"}</h2><div className="tabs">{[[30,"30D"],[90,"90D"],[365,"1Y"],[0,"All"]].map(([n,t])=><button key={n} className={range===n?"active":""} onClick={()=>{setRange(Number(n));setHover(null);setFixed(null)}}>{t}</button>)}</div></div>
 <div className="progress-legend">{axes.map(k=><button key={k} aria-pressed={selected.includes(k)} className={selected.includes(k)?"active":""} onClick={()=>toggle(k)}><i style={{background:color(k)}}/>{label(k)}</button>)}</div>
 {!points.length||!values.length?<p className="muted">No dated rating evidence for this selection.</p>:<><svg className="progress-chart" viewBox="0 0 806 260" role="img" aria-label="Historical rating chart" onPointerMove={e=>{const b=e.currentTarget.getBoundingClientRect();setHover(nearest((e.clientX-b.left)/b.width*806))}} onPointerLeave={()=>setHover(null)} onClick={()=>setFixed(hover)}>
 {Array.from({length:5},(_,i)=>{const v=min+(max-min)*i/4;return <g key={i}><line x1={left} x2={right} y1={Y(v)} y2={Y(v)} stroke="#ffffff1c" strokeDasharray="3 4"/><text x={left-8} y={Y(v)+4} textAnchor="end">{v.toFixed(1)}</text></g>})}
 {Array.from({length:last===first?1:5},(_,i)=>{const t=first+(last-first)*i/4;return <text key={i} x={left+(right-left)*i/4} y={250} textAnchor={i===0?"start":i===4?"end":"middle"}>{new Date(t*86400000).toISOString().slice(0,10)}</text>})}
 {selected.map(k=><path key={k} d={line(k)} fill="none" stroke={color(k)} strokeWidth={2.3} strokeLinejoin="round" vectorEffect="non-scaling-stroke"/>)}
 {point&&<><line x1={X(point)} x2={X(point)} y1={top} y2={bottom} stroke="#ffffff50" strokeDasharray="4 3"/>{selected.map(k=>point.ratings[k]==null?null:<circle key={k} cx={X(point)} cy={Y(point.ratings[k]!)} r={4} fill={color(k)} stroke="#28222e" strokeWidth={1.5}/>)}</>}
 </svg><input aria-label="Historical date" className="progress-slider" type="range" min={0} max={Math.max(0,points.length-1)} value={points.indexOf(point)} onChange={e=>{setHover(null);setFixed(Number(e.target.value))}}/></>}
 {point&&<div className="progress-readout"><div><b>{point.date}</b><small>{point.selected} {mode==="dan"?"selected side clears":"selected PBs"}</small></div>{selected.map(k=>{const v=point.ratings[k],old=changed?.ratings[k];return <div key={k}><small>{label(k)}</small><b style={{color:color(k)}}>{fmt(v)}</b>{point.labels?.[k]&&<small>{point.labels[k]}</small>}{v!=null&&old!=null&&v!==old&&<small>{v>old?"+":""}{(v-old).toFixed(2)}</small>}</div>})}</div>}
 <p className="muted foot">{mode==="dan"?("End-of-day reconstruction from validated ordinary clears. Verified course floors are shown in current cards only, not applied to past dates. "+data.dan.undated+" undated side clears excluded. "+(data.dan.terminal_matches_current?"Terminal calculated rating matches publication.":"Terminal comparison unavailable or differs.")):("Estimated end-of-day native-style SSR aggregation; not recorded historical profile snapshots. SSR version "+(data.native.calc_version??"unknown")+" inferred from latest eligible score; reference formula 527. "+data.native.undated+" undated records excluded. "+(data.native.terminal_matches_current?"Terminal values agree within 0.015.":"Terminal values may differ from saved profile ratings."))}</p>
 </section>
 {point&&<section className="panel progress-changes"><h2>{point.date} · {mode==="dan"?"Selected clear changes":"New selected PBs"}</h2><p className="muted foot">These are selection changes, not individually attributed rating gains.</p>{playError&&<p className="error">{playError}</p>}{point.changes.length===0?<p className="muted">No new selected scores on this date.</p>:point.changes.map((c,i)=><button key={c.score_key+":"+i} className="progress-score-link" onClick={()=>void open(c.score_key)}><span>{c.side?c.side==="rc"?"Regular":"LN":"PB"}</span><span>{c.replaces_score_key?"Replaced previous best":"Selected score"}</span><small>{c.score_key.slice(0,12)}…</small><span>›</span></button>)}</section>}
 </>;
}
