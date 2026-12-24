import {useEffect,useMemo,useRef,useState} from "react";
import {getDanJudgments} from "./api";
import type {DanJudgmentDetail,DanEvent,Play,Side} from "./api";
import {useDebugEnabled} from "./debug-console";
import {section,nearest} from "./plot-range";
import {laneMatches} from "./score-hand";
import type {LaneScope} from "./score-hand";
import {HandFilter} from "./hand-filter";
import {perfStart,perfEnd,afterFrame} from "./ui-perf";
import {observeRaster} from "./plot-raster";
const timeKey=(e:DanEvent)=>e.note_time;
const names=["MAX","300","200","100","50","Miss"],colors=["#a3e0e9","#f3d064","#9bdd67","#659ce3","#b3a0d3","#e65f76"];
const f=(x:number|null|undefined,d=2)=>x==null?"—":x.toFixed(d);
import {W,H,L,R,T,B,plotH,timeBounds,xAt,yAt,marker,timeAt,rasterMarker,hasSelection,finishSelection} from "./dan-plot-geometry";
export function DanJudgmentPlot({play,initialSide}:{play:Play;initialSide:Side}){
 const sides=(["rc","ln"] as const).filter(s=>(play.display_simulations?.[s]?.counts??play.side_judgments?.[s])?.length);
 const [side,setSide]=useState<Side>(sides.includes(initialSide)?initialSide:sides[0]??"rc");
 const [data,setData]=useState<DanJudgmentDetail|null>(null),[error,setError]=useState("");
 useEffect(()=>{const started=perfStart();let cancelFrame=()=>{};let active=true;setData(null);setError("");if(sides.includes(side))getDanJudgments(play.score_key,side).then(d=>{if(active){setData(d);cancelFrame=afterFrame("Dan judgments ready",started,{side,events:d.events?.length??0})}},e=>{if(active)setError(String(e))});return()=>{active=false;cancelFrame()}},[play.score_key,side]);
 const display=play.display_simulations?.[side],counts=display?.counts??play.side_judgments?.[side];
 const credit=side==="rc"?play.rc:play.ln;
 const status=play.status==="simulated_ambiguous_variant"?"Source variant unresolved":display?.scope==="diagnostic"?"Diagnostic simulation":display?.scope==="simulation_only"?"Simulation only · Not eligible for side credit":credit==null?"Verified simulation · No Dan credit":"Verified simulation";
 const unavailable=({pending:"Pending replay validation",diagnostic_pending:"Diagnostic reconstruction pending",failed:"Failed play",invalid:"Invalid for Dan",unavailable_chart:"Chart unavailable",simulated_ambiguous_variant:"Source variant unresolved"} as Record<string,string>)[play.status]??"Simulation unavailable";
 const reasons=play.simulation_reasons?.length?play.simulation_reasons:play.unrated_reasons?.length?play.unrated_reasons:[play.reason??play.status];
 return <section className="judgment-plot"><div className="judgment-plot-head"><h3>Dan simulation{sides.length>0&&" · "+(side==="rc"?"ScoreV1":"ScoreV2")}</h3>{sides.length>1&&<select aria-label="Dan side" value={side} onChange={e=>setSide(e.target.value as Side)}>{sides.map(s=><option key={s} value={s}>{s==="rc"?"ScoreV1 (Regular)":"ScoreV2 (LN / Hybrid)"}</option>)}</select>}</div>
 {!sides.length?<div className="muted"><p>{unavailable}</p>{play.display_simulations===undefined&&<p className="foot">This score belongs to an older publication. Use Reload to refresh the simulation display.</p>}{reasons.map((reason,i)=><p key={i} className="foot">{reason}</p>)}</div>:<><p className="foot">{status}{display&&" · OD "+f(display.od)}{play.geometry_transform==="mirror_4k_v1"&&" · Mirror verified"}</p>{(display?.scope!=="verified"||credit==null)&&play.simulation_reasons?.map((reason,i)=><p className="muted foot" key={i}>{reason}</p>)}{counts&&<div className="foot">{names.map((name,i)=><span key={name} style={{marginRight:12,color:colors[i]}}>{name}: {counts[i+1]}</span>)}</div>}{error?<p className="muted">Dan plot could not be reconstructed: {error}</p>:!data?<p className="muted">Reconstructing published judgments…</p>:!data.complete?<p className="muted">{"Dan plot could not be reconstructed: "+(data.reason??"Unknown reason")}</p>:<Trace key={side} data={data}/>}</>}</section>
}
function Trace({data}:{data:DanJudgmentDetail}){
 const debug=useDebugEnabled();
 const events=data.events??[],[lo,hi]=useMemo(()=>timeBounds(events),[events]);
 const [range,setRange]=useState<[number,number]>([lo,hi]),[drag,setDrag]=useState<[number,number]|null>(null),[lane,setLane]=useState<LaneScope>("all"),[onlyMiss,setOnlyMiss]=useState(false),[focus,setFocus]=useState<DanEvent|null>(null);
 const anchor=useRef<{time:number;x:number;pointer:number}|null>(null),canvas=useRef<HTMLCanvasElement>(null);
 const clearSelection=()=>{anchor.current=null;setRange([lo,hi]);setDrag(null);setFocus(null)};
 const selectionActive=drag!==null||hasSelection(range,lo,hi);
 const selected=drag?[Math.min(...drag),Math.max(...drag)]:range;
 const visible=useMemo(()=>events.filter(e=>laneMatches(e.lane,lane)),[events,lane]);
 const shown=useMemo(()=>onlyMiss?visible.filter(e=>e.judgment===6):visible,[visible,onlyMiss]);
 const stats=useMemo(()=>{
  const scoped=section(visible,selected[0],selected[1],timeKey),counts=Array(6).fill(0) as number[],misses:DanEvent[]=[];
  for(const e of scoped){counts[e.judgment-1]++;if(e.judgment===6&&misses.length<100)misses.push(e)}
  return {counts,misses,total:scoped.length};
 },[visible,selected[0],selected[1]]);
 const {counts,misses,total}=stats,acc=(weights:number[],den:number)=>total?counts.reduce((s,c,i)=>s+c*weights[i],0)/den/total*100:null;
 const x=(ms:number)=>xAt(ms,lo,hi);
 const y=yAt;
 useEffect(()=>{
  const c=canvas.current;if(!c)return;
  return observeRaster(c,(ctx,width,height)=>{
   const started=perfStart();
   for(const e of shown){
    ctx.fillStyle=colors[e.judgment-1];
    const m=rasterMarker(marker(e.note_time,e.offset,e.judgment===6,lo,hi),width,height);
    ctx.fillRect(m.x,m.y,m.width,m.height);
   }
   perfEnd("Dan plot draw",started,{events:shown.length,width,height});
  });
 },[shown,lo,hi]);
 const at=(e:React.PointerEvent<SVGSVGElement>)=>{const r=e.currentTarget.getBoundingClientRect();return timeAt((e.clientX-r.left)/r.width*W,lo,hi)};
 const describe=(e:DanEvent)=>e.timeout?"Held past release timeout → Miss":e.held_at_timeout?"Held at release timeout":e.body_break!=null?"Hold body break":e.kind.replaceAll("-"," ");
 return <><small>OD {f(data.od,1)} · {f(data.rate)}x · song clock in seconds (1x). Drag to inspect a section. Click again, press Esc or use Clear selection to restore the full chart. Counts matched to published Dan simulation.</small>
 <div className="judgment-plot-head"><HandFilter label="Dan hand and lane filter" value={lane} onChange={v=>{setLane(v);setFocus(null)}}/><label><input type="checkbox" checked={onlyMiss} onChange={e=>setOnlyMiss(e.target.checked)}/> Highlight misses only</label><button type="button" disabled={!selectionActive} onClick={clearSelection}>Clear selection</button><button type="button" onClick={()=>{clearSelection();setLane("all");setOnlyMiss(false)}}>Reset</button></div>
 <div className="judgment-plot-graph" style={{aspectRatio:W+"/"+H}}><canvas ref={canvas} width={W} height={H}/><svg viewBox={"0 0 "+W+" "+H} preserveAspectRatio="none" tabIndex={0} aria-label="Select Dan simulation time range; Escape clears selection"
 onKeyDown={e=>{if(e.key==="Escape"){e.preventDefault();clearSelection()}}}
 onPointerDown={e=>{if(e.button!==0||anchor.current!==null)return;e.currentTarget.focus();const p=at(e);anchor.current={time:p,x:e.clientX,pointer:e.pointerId};setDrag([p,p]);e.currentTarget.setPointerCapture(e.pointerId)}}
 onPointerMove={e=>{const a=anchor.current;if(a?.pointer===e.pointerId)setDrag([a.time,at(e)])}}
 onPointerUp={e=>{const a=anchor.current;if(a?.pointer!==e.pointerId)return;const p=at(e),result=finishSelection(a.time,p,range,lo,hi,Math.abs(e.clientX-a.x)<4);
 anchor.current=null;setDrag(null);setRange(result.range);setFocus(result.action==="focus"?nearest(shown,p,timeKey):null)}}
 onPointerCancel={e=>{if(anchor.current?.pointer===e.pointerId){anchor.current=null;setDrag(null)}}}
 onLostPointerCapture={e=>{if(anchor.current?.pointer===e.pointerId){anchor.current=null;setDrag(null)}}}>
 {[-180,-90,0,90,180].map(v=><g key={v}><line x1={L} x2={W-R} y1={y(v)} y2={y(v)} stroke="var(--plot-grid)"/><text x={L-5} y={y(v)+3} textAnchor="end">{v}</text></g>)}
 {[0,.25,.5,.75,1].map(v=><text key={v} x={x(lo+(hi-lo)*v)} y={H-5} textAnchor={v===0?"start":v===1?"end":"middle"}>{f((lo+(hi-lo)*v)/1000,1)}s</text>)}
 {hasSelection(selected,lo,hi)&&<rect x={x(selected[0])} y={T} width={Math.max(1,x(selected[1])-x(selected[0]))} height={plotH} fill="var(--accent)" fillOpacity={.12} stroke="var(--accent)" strokeOpacity=".6"/>}
 {focus&&<line x1={x(focus.note_time)} x2={x(focus.note_time)} y1={T} y2={H-B} stroke="var(--accent-light)" strokeWidth="2"/>}</svg></div>
 <small>{selectionActive?"Selected section":"Full chart"} · {f(selected[0]/1000,3)} – {f(selected[1]/1000,3)} s · {total} judgments</small>
 <div className="detail-judgments">{names.map((n,i)=><div key={n}><strong style={{color:colors[i]}}>{counts[i]}</strong><small>{n}</small></div>)}</div>
 <div className="judgment-plot-counts">{[["Accuracy V1",acc([300,300,200,100,50,0],300)],["Accuracy V2",acc([305,300,200,100,50,0],305)]].map(([n,v])=><div key={String(n)}><b>{typeof v==="number"?f(v,4)+"%":"—"}</b><small>{n}</small></div>)}</div>
 {focus&&<div className="dan-trace-focus"><b style={{color:colors[focus.judgment-1]}}>{names[focus.judgment-1]} · {describe(focus)}</b><small>{f(focus.note_time/1000,3)}s · Lane {focus.lane+1} · Note {focus.index+1}</small><small>Head: {focus.head_offset==null?"—":f(focus.head_offset)+" ms"} · Scored tail: {focus.tail_offset==null?"—":f(focus.tail_offset)+" ms"} · Recorded release: {focus.release_evidence==="matched"&&focus.recorded_release_offset!=null?f(focus.recorded_release_offset)+" ms":focus.tail_time==null?"—":"Not verified"}</small>{focus.tail_time!=null&&focus.release_evidence!=="matched"&&<small className="muted">{focus.release_evidence==="before_head"?"Simulator release timestamp precedes the possible head window.":focus.release_evidence==="unmatched"?"No matching key-up in this lane at the reported timestamp.":"No verified release timestamp available."} Scored offsets and judgments are unchanged.{debug&&focus.release_time!=null?" Raw simulator timestamp: "+f(focus.release_time)+" ms.":""}</small>}</div>}
 <details open={counts[5]>0}><summary>Misses in selected section ({counts[5]})</summary>{misses.map(e=><button key={e.index+":"+e.kind} className="dan-trace-miss" onClick={()=>setFocus(e)}><span>{f(e.note_time/1000,3)}s · Lane {e.lane+1}</span><small>{describe(e)}</small></button>)}{counts[5]>100&&<small>First 100 displayed; narrow selection for more.</small>}</details>
 <small className="muted">{debug?"Diagnostic reconstruction from the currently available exact source variant and InputData; no rating writes. ":""}Section accuracy is calculated from the same judgment weights, not a new Dan rating.</small></>
}
