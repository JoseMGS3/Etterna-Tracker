import {useEffect,useMemo,useRef,useState} from "react";
import type {PointerEvent} from "react";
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
 const [data,setData]=useState<Progression|null>(null),[error,setError]=useState(""),[mode,setMode]=useState<"dan"|"native">("dan"),[range,setRange]=useState(0),[selected,setSelected]=useState<string[]>(["rice","ln"]),[hover,setHover]=useState<number|null>(null),[fixed,setFixed]=useState<number|null>(null),[interval,setInterval]=useState<[number,number]|null>(null),[preview,setPreview]=useState<[number,number]|null>(null),[showCount,setShowCount]=useState(30),[playError,setPlayError]=useState("");
 const drag=useRef<{pointer:number;start:number;x:number;moved:boolean}|null>(null);
 function clearSelection(){drag.current=null;setHover(null);setFixed(null);setInterval(null);setPreview(null);setShowCount(30);setPlayError("")}
 useEffect(()=>{let active=true;setError("");clearSelection();getProgression().then(d=>{if(active)setData(d)},e=>{if(active)setError(String(e))});return()=>{active=false}},[revision]);
 const all=data?.[mode].points??[];
 const axes=mode==="dan"?danAxes:[...skills];
 const points=useMemo(()=>{if(!all.length||!range)return all;const cut=day(all[all.length-1].date)-range;const idx=all.findIndex(p=>day(p.date)>=cut);return all.slice(Math.max(0,idx-1))},[all,range]);
 const bounds=preview??interval;
 const ix=bounds?.[1]??fixed??hover??points.length-1,point=points[Math.max(0,Math.min(ix,points.length-1))];
 const startPoint=bounds?points[bounds[0]]:null;
 const events=useMemo(()=>bounds?points.slice(bounds[0]+1,bounds[1]+1).flatMap(p=>p.changes.map(c=>({...c,date:p.date}))):point?.changes.map(c=>({...c,date:point.date}))??[],[points,bounds,point]);
 const values=points.flatMap(p=>selected.map(k=>p.ratings[k])).filter((v):v is number=>v!=null&&Number.isFinite(v));
 const min=values.length?Math.max(0,Math.floor(Math.min(...values)-.3)):0,max=values.length?Math.max(min+1,Math.ceil(Math.max(...values)+.3)):1;
 const left=47,right=790,top=14,bottom=230,first=points.length?day(points[0].date):0,last=points.length?day(points[points.length-1].date):first;
 const X=(p:HistoryPoint)=>left+(right-left)*(last===first?.5:(day(p.date)-first)/(last-first)),Y=(v:number)=>bottom-(bottom-top)*(v-min)/(max-min);
 const color=(k:string)=>palette[axes.indexOf(k)%palette.length];
 function changeMode(m:"dan"|"native"){setMode(m);setSelected(m==="dan"?["rice","ln"]:["Overall"]);clearSelection()}
 function toggle(k:string){setSelected(old=>old.includes(k)?old.length===1?old:old.filter(x=>x!==k):[...old,k])}
 function line(k:string){let d="",prev=false;for(const p of points){const v=p.ratings[k];if(v==null){prev=false;continue}d+=(prev?" L":" M")+X(p).toFixed(2)+" "+Y(v).toFixed(2);prev=true}return d}
 function nearest(x:number){if(!points.length)return null;const target=first+(Math.max(left,Math.min(right,x))-left)/(right-left)*(last-first);let low=0,high=points.length-1;while(low<high){const mid=(low+high)>>1;if(day(points[mid].date)<target)low=mid+1;else high=mid}return low>0&&Math.abs(day(points[low-1].date)-target)<=Math.abs(day(points[low].date)-target)?low-1:low}
 function pointerIndex(e:PointerEvent<SVGSVGElement>){
  const svg=e.currentTarget,b=svg.getBoundingClientRect(),matrix=svg.getScreenCTM();
  if(matrix){const p=svg.createSVGPoint();p.x=e.clientX;p.y=e.clientY;return nearest(p.matrixTransform(matrix.inverse()).x)}
  return b.width?nearest((e.clientX-b.left)/b.width*806):null;
 }
 function pointerDown(e:PointerEvent<SVGSVGElement>){
  if(e.button!==0||!e.isPrimary)return;
  const i=pointerIndex(e);if(i==null)return;
  e.currentTarget.setPointerCapture(e.pointerId);
  drag.current={pointer:e.pointerId,start:i,x:e.clientX,moved:false};
  setHover(null);setPreview(null);
 }
 function pointerMove(e:PointerEvent<SVGSVGElement>){
  const i=pointerIndex(e);if(i==null)return;
  const d=drag.current;
  if(d&&d.pointer===e.pointerId){
   if(Math.abs(e.clientX-d.x)>=5)d.moved=true;
   if(d.moved){setPreview([Math.min(d.start,i),Math.max(d.start,i)]);setHover(null)}
  }else if(!d&&fixed==null&&interval==null)setHover(i);
 }
 function pointerUp(e:PointerEvent<SVGSVGElement>){
  const d=drag.current;if(!d||d.pointer!==e.pointerId)return;
  const i=pointerIndex(e)??d.start;
  drag.current=null;
  if(e.currentTarget.hasPointerCapture(e.pointerId))e.currentTarget.releasePointerCapture(e.pointerId);
  setPreview(null);setHover(null);setShowCount(30);setPlayError("");
  if((d.moved||Math.abs(e.clientX-d.x)>=5)&&i!==d.start){setInterval([Math.min(d.start,i),Math.max(d.start,i)]);setFixed(null)}
  else{setInterval(null);setFixed(i)}
 }
 function cancelDrag(){drag.current=null;setPreview(null)}
 function chooseDate(value:string,end:boolean){
  const t=day(value);
  const i=points.findIndex(p=>day(p.date)>=t);
  const j=i<0?points.length-1:i;
  if(j<0||!Number.isFinite(t))return;
  const other=end?(interval?.[0]??fixed??j):(interval?.[1]??fixed??j);
  setHover(null);setPreview(null);setShowCount(30);
  if(j===other){setInterval(null);setFixed(j)}else{setInterval([Math.min(j,other),Math.max(j,other)]);setFixed(null)}
 }
 async function open(key:string){setPlayError("");try{onOpen(await getScore(key))}catch(e){setPlayError(String(e))}}
 if(error)return <section className="panel error">{error}</section>;
 if(!data)return <section className="panel">Loading progression…</section>;
 const current=mode==="dan"?data.dan.current:data.native.current;
 const changed=point&&points.indexOf(point)>0?points[points.indexOf(point)-1]:null;
 return <><h1>progression</h1><div className="tabs progression-tabs"><button className={mode==="dan"?"active":""} onClick={()=>changeMode("dan")}>Dan progression</button><button className={mode==="native"?"active":""} onClick={()=>changeMode("native")}>Profile rating (MSD)</button></div>
 <div className="progress-head">{(mode==="dan"?["rice","ln"]:["Overall",...selected.filter(k=>k!=="Overall")]).map(k=>{const d=mode==="dan"?data.dan.current[k]:null;const value=mode==="dan"?d?.final_raw:data.native.current[k];return <section key={k} className="panel progress-current"><small>{label(k)} · saved current</small><strong style={{color:mode==="native"?msdColor(value):color(k)}}>{fmt(value)}</strong>{d&&<DanBadge label={d.final_label} side={k==="ln"?"ln":"rc"}/>}<small>{mode==="dan"?"Calculated / verified floor":"Native profile rating"}</small></section>})}</div>
 <section className="panel progress-panel"><div className="progress-toolbar"><h2>{mode==="dan"?"Calculated Dan history":"Reconstructed profile rating"}</h2><div className="tabs">{[[30,"30D"],[90,"90D"],[365,"1Y"],[0,"All"]].map(([n,t])=><button key={n} className={range===n?"active":""} onClick={()=>{setRange(Number(n));clearSelection()}}>{t}</button>)}</div></div>
 <div className="progress-legend">{axes.map(k=><button key={k} aria-pressed={selected.includes(k)} className={selected.includes(k)?"active":""} onClick={()=>toggle(k)}><i style={{background:color(k)}}/>{label(k)}</button>)}</div>
 {!points.length||!values.length?<p className="muted">No dated rating evidence for this selection.</p>:<><svg className="progress-chart" viewBox="0 0 806 260" role="img" aria-label="Historical rating chart" onPointerDown={pointerDown} onPointerMove={pointerMove} onPointerUp={pointerUp} onPointerCancel={cancelDrag} onLostPointerCapture={cancelDrag} onPointerLeave={()=>{if(!drag.current)setHover(null)}}>
 {Array.from({length:5},(_,i)=>{const v=min+(max-min)*i/4;return <g key={i}><line x1={left} x2={right} y1={Y(v)} y2={Y(v)} stroke="#ffffff1c" strokeDasharray="3 4"/><text x={left-8} y={Y(v)+4} textAnchor="end">{v.toFixed(1)}</text></g>})}
 {Array.from({length:last===first?1:5},(_,i)=>{const t=first+(last-first)*i/4;return <text key={i} x={left+(right-left)*i/4} y={250} textAnchor={i===0?"start":i===4?"end":"middle"}>{new Date(t*86400000).toISOString().slice(0,10)}</text>})}
 {startPoint&&point&&<g pointerEvents="none"><rect x={X(startPoint)} y={top} width={Math.max(1,X(point)-X(startPoint))} height={bottom-top} fill="#e173a6" opacity={.15}/><line x1={X(startPoint)} x2={X(startPoint)} y1={top} y2={bottom} stroke="#e173a6" strokeWidth="1.5"/></g>}
 {selected.map(k=><path key={k} d={line(k)} fill="none" stroke={color(k)} strokeWidth={2.3} strokeLinejoin="round" vectorEffect="non-scaling-stroke"/>)}
 {point&&<><line x1={X(point)} x2={X(point)} y1={top} y2={bottom} stroke="#ffffff50" strokeDasharray="4 3"/>{selected.map(k=>point.ratings[k]==null?null:<circle key={k} cx={X(point)} cy={Y(point.ratings[k]!)} r={4} fill={color(k)} stroke="#28222e" strokeWidth={1.5}/>)}</>}
 </svg><input aria-label="Historical date" className="progress-slider" type="range" min={0} max={Math.max(0,points.length-1)} value={points.indexOf(point)} onChange={e=>{clearSelection();setFixed(Number(e.target.value))}}/>
 <div className="progress-selection-tools"><small>Click a date or drag across the chart to compare two dates.</small><label>From <input type="date" aria-label="Selection start" min={points[0].date} max={points[points.length-1].date} value={startPoint?.date??point?.date??""} onChange={e=>chooseDate(e.target.value,false)}/></label><label>To <input type="date" aria-label="Selection end" min={points[0].date} max={points[points.length-1].date} value={point?.date??""} onChange={e=>chooseDate(e.target.value,true)}/></label><button disabled={fixed==null&&interval==null&&!preview} onClick={clearSelection}>Clear selection</button></div></>}
 {point&&<div className="progress-readout"><div><b>{startPoint&&startPoint.date!==point.date?startPoint.date+" → "+point.date:point.date}</b><small>{startPoint?"End-of-day comparison":fixed!=null?"Selected date":"End of recorded day"}</small><small title={mode==="dan"?"Unique selected chart-family contributions across Regular and LN, before the rating window":"Native-style selected personal bests"}>{startPoint?startPoint.selected+" → ":""}{point.selected} {mode==="dan"?"eligible chart contributions":"selected PBs"}</small></div>{selected.map(k=>{const v=point.ratings[k],old=(startPoint??changed)?.ratings[k];return <div key={k}><small>{label(k)}</small><b style={{color:color(k)}}>{startPoint?fmt(old)+" → ":""}{fmt(v)}</b>{point.labels?.[k]&&<small>{point.labels[k]}</small>}{v!=null&&old!=null&&(startPoint||v!==old)&&<small className={v>old?"progress-gain":v<old?"progress-loss":""}>{v>old?"+":""}{(v-old).toFixed(2)}{startPoint?" in period":""}</small>}</div>})}</div>}
 <p className="muted foot">{mode==="dan"?("End-of-day reconstruction from validated ordinary clears. Verified course floors are shown in current cards only, not applied to past dates. "+data.dan.undated+" undated side clears excluded. "+(data.dan.terminal_matches_current?"Terminal calculated rating matches publication.":"Terminal comparison unavailable or differs.")):("Estimated end-of-day native-style SSR aggregation; not recorded historical profile snapshots. SSR version "+(data.native.calc_version??"unknown")+" inferred from latest eligible score; reference formula 527. "+data.native.undated+" undated records excluded. "+(data.native.terminal_matches_current?"Terminal values agree within 0.015.":"Terminal values may differ from saved profile ratings."))}</p>
 </section>
 {point&&<section className="panel progress-changes"><h2>{startPoint?startPoint.date+" → "+point.date:point.date} · {mode==="dan"?"New / improved Dan contributions":"New selected PBs"}</h2><p className="muted foot">{startPoint?"Changes after the start day's closing rating through the end day, inclusive. ":"Changes on the selected day. "}These are newly selected or replacement scores, not individually attributed rating gains or verified courses.</p>{playError&&<p className="error">{playError}</p>}{events.length===0?<p className="muted">No new selected scores in this selection.</p>:<><p className="muted foot">{events.length} selection changes</p>{events.slice(0,showCount).map((c,i)=><button key={c.date+":"+c.score_key+":"+i} className="progress-score-link" onClick={()=>void open(c.score_key)}><span>{c.side?c.side==="rc"?"Regular":"LN":"PB"}</span><span>{c.replaces_score_key?"Improved previous best":"New selected score"}</span>{startPoint&&<small>{c.date}</small>}<small>{c.score_key.slice(0,12)}…</small><span>›</span></button>)}{events.length>showCount&&<button onClick={()=>setShowCount(x=>x+30)}>Show more ({events.length-showCount})</button>}</>}</section>}
 </>;
}
