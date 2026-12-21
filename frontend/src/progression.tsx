import {useEffect,useMemo,useRef,useState} from "react";
import type {PointerEvent} from "react";
import {getProgression,getContributions,skills} from "./api";
import {ChartArt} from "./chart-art";
import type {HistoryPoint,Play,Progression,Contributions} from "./api";
import {DanBadge,msdColor,RateBadge} from "./presentation";
const danAxes=["rice","ln","jack","tech","speed","stamina"];
const names:Record<string,string>={rice:"Regular",ln:"LN",jack:"Jack",tech:"Tech",speed:"Speed",stamina:"Stamina"};
const palette=["var(--accent)","#89b6df","#ec6a9c","#83cf6b","#5ab2f2","#ad6b5d","#c59a5c","#b06bc0"];
const fmt=(v:number|null|undefined)=>v==null?"—":v.toFixed(2);
const day=(s:string)=>Date.parse(s+"T00:00:00Z")/86400000;
const label=(s:string)=>names[s]??s;
export function ProgressionPage({revision,onOpen}:{revision:number;onOpen:(p:Play)=>void}){
 const [data,setData]=useState<Progression|null>(null),[error,setError]=useState(""),[mode,setMode]=useState<"dan"|"native">("dan"),[range,setRange]=useState(0),[selected,setSelected]=useState<string[]>(["rice","ln"]),[hover,setHover]=useState<number|null>(null),[fixed,setFixed]=useState<number|null>(null),[interval,setInterval]=useState<[number,number]|null>(null),[preview,setPreview]=useState<[number,number]|null>(null),[rankAxis,setRankAxis]=useState("rice"),[contributions,setContributions]=useState<Contributions|null>(null),[contributionError,setContributionError]=useState("");
 const drag=useRef<{pointer:number;start:number;x:number;moved:boolean}|null>(null);
 function clearSelection(){drag.current=null;setHover(null);setFixed(null);setInterval(null);setPreview(null);setContributionError("")}
 // A committed point/range must not trap hover after the user dismisses it.
 // Keep the selection while using its related controls or opening a score.
 useEffect(()=>{
  if(fixed==null&&interval==null)return;
  function dismiss(){if(drag.current)return;setFixed(null);setInterval(null);setHover(null);setPreview(null)}
  function outside(e:MouseEvent){
   if(!(e.target instanceof Element)||e.button!==0)return;
   if(e.target.closest(".progress-chart, .progress-slider, .progress-selection-tools, .progress-legend, .progress-changes button, .progress-changes select, .progress-changes option, .modal-shade, [role='dialog']"))return;
   dismiss();
  }
  function escape(e:KeyboardEvent){
   if(e.key==="Escape"&&!document.querySelector(".modal-shade"))dismiss();
  }
  // Click rather than pointerdown: allow score-row actions to complete.
  document.addEventListener("click",outside);
  document.addEventListener("keydown",escape);
  return()=>{document.removeEventListener("click",outside);document.removeEventListener("keydown",escape)};
 },[fixed,interval]);
 useEffect(()=>{let active=true;setError("");clearSelection();getProgression().then(d=>{if(active)setData(d)},e=>{if(active)setError(String(e))});return()=>{active=false}},[revision]);
 const all=data?.[mode].points??[];
 const axes=mode==="dan"?danAxes:[...skills];
 const points=useMemo(()=>{if(!all.length||!range)return all;const cut=day(all[all.length-1].date)-range;const idx=all.findIndex(p=>day(p.date)>=cut);return all.slice(Math.max(0,idx-1))},[all,range]);
 const bounds=preview??interval;
 const ix=bounds?.[1]??fixed??hover??points.length-1,point=points[Math.max(0,Math.min(ix,points.length-1))];
 const startPoint=bounds?points[bounds[0]]:null;
 const rankMetric=selected.includes(rankAxis)?rankAxis:selected[0];
 const rankEnd=points[interval?.[1]??fixed??points.length-1]?.date;
 const rankStart=points[interval?.[0]??fixed??points.length-1]?.date;
 useEffect(()=>{
  if(!rankStart||!rankEnd)return;
  let active=true;setContributions(null);setContributionError("");
  // Only committed selections trigger requests, never hover/drag preview.
  const timer=window.setTimeout(()=>getContributions(mode,rankMetric,rankStart,rankEnd).then(x=>{if(active)setContributions(x)},e=>{if(active)setContributionError(String(e))}),180);
  return()=>{active=false;window.clearTimeout(timer)};
 },[mode,rankMetric,rankStart,rankEnd,revision]);
 const ranked=contributions?.mode===mode&&contributions.axis===rankMetric&&contributions.start===rankStart&&contributions.end===rankEnd?contributions:null;
 const values=points.flatMap(p=>selected.map(k=>p.ratings[k])).filter((v):v is number=>v!=null&&Number.isFinite(v));
 const min=values.length?Math.max(0,Math.floor(Math.min(...values)-.3)):0,max=values.length?Math.max(min+1,Math.ceil(Math.max(...values)+.3)):1;
 const left=47,right=790,top=14,bottom=230,first=points.length?day(points[0].date):0,last=points.length?day(points[points.length-1].date):first;
 const X=(p:HistoryPoint)=>left+(right-left)*(last===first?.5:(day(p.date)-first)/(last-first)),Y=(v:number)=>bottom-(bottom-top)*(v-min)/(max-min);
 const color=(k:string)=>palette[axes.indexOf(k)%palette.length];
 function changeMode(m:"dan"|"native"){setMode(m);setSelected(m==="dan"?["rice","ln"]:["Overall"]);setRankAxis(m==="dan"?"rice":"Overall");clearSelection()}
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
  setPreview(null);setHover(null);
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
  setHover(null);setPreview(null);
  if(j===other){setInterval(null);setFixed(j)}else{setInterval([Math.min(j,other),Math.max(j,other)]);setFixed(null)}
 }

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
 {startPoint&&point&&<g pointerEvents="none"><rect x={X(startPoint)} y={top} width={Math.max(1,X(point)-X(startPoint))} height={bottom-top} fill="var(--accent)" opacity={.15}/><line x1={X(startPoint)} x2={X(startPoint)} y1={top} y2={bottom} stroke="var(--accent)" strokeWidth="1.5"/></g>}
 {selected.map(k=><path key={k} d={line(k)} fill="none" stroke={color(k)} strokeWidth={2.3} strokeLinejoin="round" vectorEffect="non-scaling-stroke"/>)}
 {point&&(hover!=null||fixed!=null||bounds!=null)&&<><line x1={X(point)} x2={X(point)} y1={top} y2={bottom} stroke="#ffffff50" strokeDasharray="4 3"/>{selected.map(k=>point.ratings[k]==null?null:<circle key={k} cx={X(point)} cy={Y(point.ratings[k]!)} r={4} fill={color(k)} stroke="var(--b4)" strokeWidth={1.5}/>)}</>}
 </svg><input aria-label="Historical date" className="progress-slider" type="range" min={0} max={Math.max(0,points.length-1)} value={points.indexOf(point)} onChange={e=>{clearSelection();setFixed(Number(e.target.value))}}/>
 <div className="progress-selection-tools"><small>Click a date or drag to compare two dates. Click outside or press Esc to release the selection.</small><label>From <input type="date" aria-label="Selection start" min={points[0].date} max={points[points.length-1].date} value={startPoint?.date??point?.date??""} onChange={e=>chooseDate(e.target.value,false)}/></label><label>To <input type="date" aria-label="Selection end" min={points[0].date} max={points[points.length-1].date} value={point?.date??""} onChange={e=>chooseDate(e.target.value,true)}/></label><button disabled={fixed==null&&interval==null&&!preview} onClick={clearSelection}>Clear selection</button></div></>}
 {point&&<div className="progress-readout"><div><b>{startPoint&&startPoint.date!==point.date?startPoint.date+" → "+point.date:point.date}</b><small>{startPoint?"End-of-day comparison":fixed!=null?"Selected date":"End of recorded day"}</small></div>{selected.map(k=>{const v=point.ratings[k],old=(startPoint??changed)?.ratings[k];return <div key={k}><small>{label(k)}</small><b style={{color:color(k)}}>{startPoint?fmt(old)+" → ":""}{fmt(v)}</b>{point.labels?.[k]&&<small>{point.labels[k]}</small>}{v!=null&&old!=null&&(startPoint||v!==old)&&<small className={v>old?"progress-gain":v<old?"progress-loss":""}>{v>old?"+":""}{(v-old).toFixed(2)}{startPoint?" in period":""}</small>}</div>})}</div>}
 <p className="muted foot">{mode==="dan"?("End-of-day reconstruction from validated ordinary clears. Verified course floors are shown in current cards only, not applied to past dates. "+data.dan.undated+" undated side clears excluded. "+(data.dan.terminal_matches_current?"Terminal calculated rating matches publication.":"Terminal comparison unavailable or differs.")):("Estimated end-of-day native-style SSR aggregation; not recorded historical profile snapshots. SSR version "+(data.native.calc_version??"unknown")+" inferred from latest eligible score; reference formula 527. "+data.native.undated+" undated records excluded. "+(data.native.terminal_matches_current?"Terminal values agree within 0.015.":"Terminal values may differ from saved profile ratings."))}</p>
 </section>
 {rankEnd&&<section className="panel progress-changes"><div className="progress-toolbar"><h2>Top 10 {mode==="dan"?"Dan":"MSD"} contributions</h2><select aria-label="Contribution metric" value={rankMetric} onChange={e=>setRankAxis(e.target.value)}>{selected.map(k=><option key={k} value={k}>{label(k)}</option>)}</select></div>
 <p className="muted foot">{rankStart===rankEnd?rankEnd:rankStart+" → "+rankEnd} · {label(rankMetric)} · Positive marginal rating gains, not individual score ratings. {rankStart===rankEnd?"Selected day.":"After start day close through end day."} {mode==="native"?"Estimated from reconstructed native rating.":""}</p>
 {contributionError?<p className="error">{contributionError}</p>:!ranked?<p className="muted">Calculating contributions…</p>:<>
 {ranked.items.length===0?<p className="muted">No measurable positive rating gains in this selection.</p>:ranked.items.map((r,i)=><button key={r.score_key+":"+i} disabled={!r.play} className="progress-top-row" onClick={()=>{if(r.play)onOpen(r.play)}}><span className="progress-rank">#{i+1}</span><ChartArt id={r.play?.art_id??r.play?.library_id} size="small" className="chart-icon"/><span className="song-info"><b>{r.play?.title??"Score"}</b><small>{r.date_time.slice(0,10)}{r.play&&<> · <RateBadge rate={r.play.rate}/></>}{r.play?.wife!=null&&<> · {fmt(r.play.wife*100)}% Wife J4</>}</small><small>{fmt(r.before)} → {fmt(r.after)}</small></span><span className="progress-top-gain"><strong>+{fmt(r.gain)}</strong><small>{label(rankMetric)} {mode==="dan"?"Dan":"rating"}</small><small className="progress-score-values">MSD {fmt(r.play?.msd)} · SSR {fmt(r.play?.ssrs.Overall)}</small></span><span aria-hidden="true">›</span></button>)}
 <p className="muted foot">{ranked.positive_count} positive changes · {ranked.negative_count} decreases{ranked.unrated_transitions?" · "+ranked.unrated_transitions+" unrated/rated transitions excluded":""}. Same-time scores use deterministic order; contributions are order-dependent and need not sum to the net change.</p></>}
 </section>}
 </>;
}
