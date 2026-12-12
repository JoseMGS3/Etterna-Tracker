import {useEffect,useMemo,useRef,useState} from "react";
import type {JudgmentDetail,JudgmentEvent} from "./api";
import {section,nearest} from "./plot-range";
import {laneMatches,manipMean} from "./score-hand";
import type {LaneScope,ManipSample} from "./score-hand";
import {HandFilter} from "./hand-filter";
const mfRow=(s:ManipSample)=>s[0];
import {perfStart,perfEnd} from "./ui-perf";
import {observeRaster,rasterRect} from "./plot-raster";
const rowKey=(e:JudgmentEvent)=>e[0];
const labels=["Marvelous","Perfect","Great","Good","Boo","Miss","Hold drop","Mine"];
const colors=["#a3e0e9","#f3d064","#9bdd67","#659ce3","#b3a0d3","#e65f76","#f59f64","#bd83e5"];
const fmt=(n:number|null|undefined,d=2)=>n==null?"—":n.toFixed(d);
const W=760,H=190,L=37,R=12,T=12,B=24,plotW=W-L-R,plotH=H-T-B;
const xof=(row:number,max:number)=>L+plotW*row/max;
const yof=(offset:number)=>T+plotH*(1+Math.max(-180,Math.min(180,offset))/180)/2;
export function NativeJudgmentPlot({data}:{data:JudgmentDetail}){
 const events=data.events;
 const max=events.length?Math.max(1,events[events.length-1][0]):1;
 const [range,setRange]=useState<[number,number]>([0,max]);
 const [drag,setDrag]=useState<[number,number]|null>(null);
 const anchor=useRef<number|null>(null);
 const canvas=useRef<HTMLCanvasElement>(null);
 const [lane,setLane]=useState<LaneScope>("all");
 const [hover,setHover]=useState<JudgmentEvent|null>(null);
 const [shift,setShift]=useState(0);
 useEffect(()=>setShift(0),[data]);
 const sensitivity=data.wife3_j4?.sensitivity;
 const shifted=sensitivity?.points.find(p=>p.shift_ms===shift);
 const selected=drag?[Math.min(...drag),Math.max(...drag)] as [number,number]:range;
 const visible=useMemo(()=>events.filter(e=>laneMatches(e[2],lane)),[events,lane]);
 const stats=useMemo(()=>{
  const rows=section(visible,selected[0],selected[1],rowKey);const counts=Array(8).fill(0) as number[];
  let points=0,sum=0,squares=0,hits=0;
  for(const e of rows){counts[e[3]]++;points+=e[4];if(e[1]!=null&&e[3]<5){sum+=e[1];squares+=e[1]*e[1];hits++}}
  const taps=counts.slice(0,6).reduce((a,b)=>a+b,0);const mean=hits?sum/hits:null;
  return {counts,taps,mean,sd:mean==null?null:Math.sqrt(Math.max(0,squares/hits-mean*mean)),accuracy:taps&&data.native?.wife_version===3?100*points/(2*taps):null};
 },[visible,selected[0],selected[1],data.native?.wife_version]);
 const mf=useMemo(()=>manipMean(section(data.manip?.samples??[],selected[0],selected[1],mfRow),lane),[data.manip,selected[0],selected[1],lane]);
 useEffect(()=>{
  const c=canvas.current;if(!c)return;
  return observeRaster(c,(ctx,width,height)=>{
   const started=perfStart();ctx.globalAlpha=.8;
   for(const e of visible){ctx.fillStyle=colors[e[3]];const x=xof(e[0],max);const y=e[3]===5?T+plotH:e[3]===6?T+plotH-5:e[3]===7?T+5:yof(e[1]??0);
    const m=rasterRect(x-1.25,y-1.25,2.5,W,H,width,height);
    ctx.fillRect(m.x,m.y,m.width,m.height);
   }
   ctx.globalAlpha=1;perfEnd("Native plot draw",started,{events:visible.length,width,height});
  });
 },[visible,max]);
 if(!events.length)return <p className="muted foot">{data.reason??"No native replay recorded."}</p>;
 function rowAt(e:React.PointerEvent<SVGSVGElement>){const rect=e.currentTarget.getBoundingClientRect();return Math.round(Math.max(0,Math.min(max,((e.clientX-rect.left)/rect.width*W-L)/plotW*max)))}
 return <section className="judgment-plot">
 <div className="judgment-plot-head"><h3>Native offset plot · J4</h3><HandFilter label="Native hand and lane filter" value={lane} onChange={v=>{setLane(v);setHover(null)}}/><button onClick={()=>{setRange([0,max]);setDrag(null);setLane("all");setHover(null)}}>Reset</button></div>
 <small>Drag to select a section. X: chart beats (48 rows/beat), Y: recorded offset in ms. Misses and hold drops appear at the bottom; mines at the top.</small>
 <div className="judgment-plot-graph">
 <canvas ref={canvas} width={W} height={H}/>
 <svg viewBox={ "0 0 "+W+" "+H } aria-label="Select replay beat range" onPointerDown={e=>{if(e.button!==0)return;const row=rowAt(e);anchor.current=row;setDrag([row,row]);e.currentTarget.setPointerCapture(e.pointerId)}} onPointerMove={e=>{const row=rowAt(e);if(anchor.current!=null){setDrag([anchor.current,row]);return}const closest=nearest(visible,row,rowKey);setHover(closest&&Math.abs(closest[0]-row)<=max*.018?closest:null)}} onPointerUp={e=>{if(anchor.current!=null){const row=rowAt(e);setRange(anchor.current===row?[0,max]:[Math.min(row,anchor.current),Math.max(row,anchor.current)])}anchor.current=null;setDrag(null)}} onPointerCancel={()=>{anchor.current=null;setDrag(null)}} onPointerLeave={()=>setHover(null)}>
 {[-180,-135,-90,-45,-22.5,0,22.5,45,90,135,180].map(v=><g key={v}><line x1={L} x2={W-R} y1={yof(v)} y2={yof(v)} stroke={v===0?"var(--plot-zero)":"var(--plot-grid)"} strokeOpacity={v===0?.8:.35}/>{[-180,-90,0,90,180].includes(v)&&<text x={L-4} y={yof(v)+3} textAnchor="end">{v}</text>}</g>)}
 {[0,.25,.5,.75,1].map(f=><text key={f} x={xof(max*f,max)} y={H-5} textAnchor={f===0?"start":f===1?"end":"middle"}>{(max*f/48).toFixed(0)}</text>)}
 <rect x={xof(selected[0],max)} y={T} width={Math.max(1,xof(selected[1],max)-xof(selected[0],max))} height={plotH} fill="var(--accent)" fillOpacity={selected[0]===0&&selected[1]===max?0:.14} stroke="var(--accent)" strokeOpacity={.7}/>
 </svg></div>
 <div className="judgment-range"><label>From beat <input type="number" min={0} max={selected[1]/48} step={1/48} value={Number((range[0]/48).toFixed(3))} onChange={e=>setRange([Math.max(0,Math.min(range[1],Math.round(Number(e.target.value)*48))),range[1]])}/></label><label>To beat <input type="number" min={range[0]/48} max={max/48} step={1/48} value={Number((range[1]/48).toFixed(3))} onChange={e=>setRange([range[0],Math.min(max,Math.max(range[0],Math.round(Number(e.target.value)*48)))])}/></label><small>{hover?"Beat "+fmt(hover[0]/48)+" · Lane "+(hover[2]+1)+" · "+labels[hover[3]]+(hover[1]==null?"":" · "+fmt(hover[1])+" ms"):"Beats "+fmt(selected[0]/48)+" – "+fmt(selected[1]/48)}</small></div>
 <div className="judgment-plot-counts">{labels.map((label,i)=><div key={label}><b style={{color:colors[i]}}>{stats.counts[i]}</b><small>{label}</small></div>)}</div>
 <div className="judgment-plot-counts">{[["Wife3 J4 (reconstructed)",stats.accuracy==null?"—":fmt(stats.accuracy)+"%"],["Judged notes",String(stats.taps)],["Mean offset",stats.mean==null?"—":fmt(stats.mean)+" ms"],["Offset SD",stats.sd==null?"—":fmt(stats.sd)+" ms"],["Manip Factor",mf.value==null?"N/A":fmt(mf.value)+"%"]].map(([k,v])=><div key={k}><b>{v}</b><small>{k}</small></div>)}</div>
 <small className="muted" title={data.manip?.reason??undefined}>{mf.value!=null?"MF · "+mf.count+" comparable note pairs · "+(data.manip?.source==="current_unique_chart"?"current chart timing":"published source timing")+". Full-replay interval baseline.":lane!=="all"&&lane!=="left"&&lane!=="right"?"MF compares two fingers; select Total, L or R.":"MF unavailable for this selection."} L = columns 1–2, R = columns 3–4. MF is diagnostic, not a percentage of manipulated notes.</small>
 {data.offset_summary&&<details><summary>{data.complete?"Matching":"Reconciled"} replay timing · full replay</summary><small>{data.complete?"Totals match saved judgments.":"Compatible totals: "+(data.evidence?.reconciliation??[]).join(", ")+". Original events unchanged."} Statistics exclude J4 misses and sentinel offsets; no physical latency inference.</small><div className="judgment-plot-counts">{[data.offset_summary.overall,...data.offset_summary.by_lane].map((v,i)=><div key={i}><b>{v?fmt(v.median_ms)+" ms":"—"}</b><small>{i===0?"All lanes":"Lane "+i} · median</small><small>{v?"SD "+fmt(v.sd_ms)+" ms · "+v.hits+" hits":"Unavailable"}</small></div>)}</div></details>}
 {data.evidence&&<small className="muted">Judgments: {data.evidence.judgments} · Offsets: {data.evidence.offsets} · Wife3 J4: {data.evidence.wife3}</small>}
 {data.execution?.state==="incomplete_execution_compatible"&&<p className="muted">Incomplete execution compatible with current chart: {data.execution.recorded_heads}/{data.execution.chart_heads} heads ({fmt((data.execution.coverage??0)*100,2)}%). Official accuracy unchanged. Missing terminal notes; historical cause not inferred.</p>}
 {data.wife3_j4&&<details><summary>Wife3 J4 sensitivity · full replay</summary><p>Saved {fmt(data.wife3_j4.saved_ssr_norm_percent*100,4)}% · reconstructed {fmt(data.wife3_j4.reconstructed_j4*100,4)}% · error {fmt(data.wife3_j4.error_pp,6)} pp.</p>{sensitivity&&shifted?<><label>Shift recorded offsets <input type="range" min={-20} max={20} step={.5} value={shift} onChange={e=>setShift(Number(e.target.value))}/> {fmt(shift,1)} ms</label><button onClick={()=>setShift(0)}>Reset shift</button><p>Simulated {fmt(shifted.accuracy*100,4)}% · {fmt(shifted.delta_pp,4)} pp change. Best sampled shift {fmt(sensitivity.best_grid.shift_ms,1)} ms ({fmt(sensitivity.best_grid.delta_pp,4)} pp){sensitivity.at_search_boundary?" · at search boundary":""}. Median-centering: {fmt(sensitivity.median_center.delta_pp,4)} pp. {sensitivity.best_refined&&<>Refined best: {fmt(sensitivity.best_refined.shift_ms,3)} ms ({fmt(sensitivity.best_refined.delta_pp,4)} pp).</>}</p><small>Approximate curve sensitivity only. Recorded misses, holds and mines stay fixed. Not an optimal physical calibration or an attainable score.</small></>:<small>{data.wife3_j4.sensitivity_unavailable??"Sensitivity withheld: reconstruction differs from saved normalized accuracy."}</small>}</details>}
 <small className="muted">{data.complete?"Recorded replay totals match saved J4 counts and penalties.":data.evidence?.judgments==="compatible_totals"?"Reconciled totals — plot shows original serialized events.":"Partial or discrepant replay — recorded events only. "+(data.reason??"")} Wife3 is reconstructed from the recorded offsets and local hold/mine penalties, not an official sectional score.</small>
 </section>
}
