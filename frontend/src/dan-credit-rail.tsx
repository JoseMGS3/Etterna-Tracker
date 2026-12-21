// Adapted from Mania Hub DanProgressRail.tsx (MIT), ed96e534.
// Tracker stores integer-start bands, unlike upstream's centered raw axis.
import {useState} from "react";
import type {PointerEvent} from "react";
import type {Play,Side} from "./api";
import {DanBadge} from "./presentation";
const greek=["Alpha","Beta","Gamma","Delta","Epsilon","Zeta","Eta","Theta","Iota","Kappa"];
const tierColors:Record<string,string>={"--":"#4db8ff","-":"#7ac8ea","+":"#ffab74","++":"#ef6f7f"};
const fmt=(x:number|null|undefined,d=2)=>x==null?"—":x.toFixed(d);
const top=(side:Side)=>side==="ln"?17:20;
function bandLabel(level:number,side:Side){
 const n=Math.max(1,Math.min(top(side),level));
 return side==="rc"&&n>10?greek[n-11]:n+({1:"st",2:"nd",3:"rd"}[n as 1|2|3]??"th");
}
function hoverLabel(value:number,side:Side){
 // Same millionth rounding and integer-start suffixes as player_dan.label.
 const scaled=Math.round(value*1e6),level=Math.max(1,Math.min(top(side),Math.floor(scaled/1e6))),delta=scaled-level*1e6;
 const suffix=delta<200000?"--":delta<400000?"-":delta<600000?"":delta<800000?"+":"++";
 return bandLabel(level,side)+(suffix?" "+suffix:"");
}
function windowFor(values:number[],side:Side){
 const first=1,last=top(side);
 const anchors=values.length?values:[first];
 const low=Math.min(...anchors),high=Math.max(...anchors);
 const lowBand=Math.max(first,Math.min(last,Math.floor(low)));
 const highBand=Math.max(first,Math.min(last,Math.floor(high)));
 let lo=Math.max(first,lowBand-1),hi=Math.min(last+1,highBand+2);
 while(hi-lo<3){if(hi<last+1)hi++;else if(lo>first)lo--;else break}
 const bands=Array.from({length:hi-lo},(_,i)=>lo+i);
 // The backend can emit a fractional value below Dan 1, or beyond the last
 // named regular course. Keep the real marker visible without fake courses.
 return {bands,lo:Math.min(lo,low),hi:Math.max(hi,high)};
}
export function DanCreditRail({play,side}:{play:Play;side:Side}){
 const [hover,setHover]=useState<number|null>(null);
 const d=play.dan_detail?.[side],chart=d?.raw??null,credit=d?.credit??null;
 const {bands,lo,hi}=windowFor([chart,credit].filter((v):v is number=>v!=null&&Number.isFinite(v)),side);
 const at=(v:number)=>Math.max(0,Math.min(100,100*(v-lo)/(hi-lo)));
 const landedBand=Math.max(1,Math.min(top(side),Math.floor(credit??chart??1)));
 const suffix=d?.credit_label?.trim().match(/[+-]+$/)?.[0]??"";
 const accent=tierColors[suffix]??"var(--accent)";
 const shift=chart!=null&&credit!=null?Math.round(credit*100)-Math.round(chart*100):0;
 function read(e:PointerEvent<HTMLDivElement>){
  const b=e.currentTarget.getBoundingClientRect();
  if(b.height>0)setHover(lo+Math.max(0,Math.min(1,1-(e.clientY-b.top)/b.height))*(hi-lo));
 }
 return <div className="dan-rail">
  <div className="dan-rail-title"><span>DAN CREDIT</span>{hover!=null&&<small>{hoverLabel(hover,side)} · {fmt(hover)}</small>}</div>
  <div className="dan-rail-comparison">
   <div><small><i className="rail-map-key"/>Chart</small><strong>{fmt(chart)}</strong><span>{d?.raw_label??"—"}</span></div>
   <span className="rail-arrow" aria-hidden="true">→</span>
   <div><small><i className="rail-play-key" style={{background:credit!=null?accent:"currentColor"}}/>Your play</small><strong style={{color:credit!=null?accent:undefined}}>{fmt(credit)}</strong><span>{d?.credit_label??"No dan credit"}</span></div>
   {shift!==0&&<small className="rail-shift">{shift>0?"+":"−"}{(Math.abs(shift)/100).toFixed(2)} for accuracy</small>}
  </div>
  {chart==null&&credit==null?<p className="muted foot">No validated Dan evidence.</p>:<div className="dan-rail-frame">
   <div className="dan-rail-plot" style={{height:Math.max(156,bands.length*40,(hi-lo)*40)}} onPointerMove={read} onPointerLeave={()=>setHover(null)}>
    <div className="rail-labels">{bands.map(level=><div className={"rail-band "+(level===landedBand?"landed":"")} key={level} style={{bottom:at(level+.5)+"%"}} title={bandLabel(level,side)+": "+fmt(level,1)+"–"+fmt(level+1,1)}><DanBadge label={bandLabel(level,side)} side={side}/><span><b>{bandLabel(level,side)}</b><small>{fmt(level,1)}–{fmt(level+1,1)}</small></span></div>)}</div>
    <div className="rail-axis">
     <i className="rail-spine"/>
     {bands.slice(1).map(level=><i key={level} className="rail-tick" style={{bottom:at(level)+"%"}}/>)}
     {chart!=null&&credit!=null&&<>
      <i className="rail-connector" style={{bottom:at(Math.min(chart,credit))+"%",height:Math.abs(at(credit)-at(chart))+"%",background:accent}}/>
      <i className="rail-arm map" style={{bottom:at(chart)+"%",background:accent}}/>
      <i className="rail-arm play" style={{bottom:at(credit)+"%",background:accent}}/>
     </>}
     {hover!=null&&<i className="rail-hover" style={{bottom:at(hover)+"%"}}/>}
     {chart!=null&&<i className="rail-map-marker" title={"Chart: "+fmt(chart)} style={{bottom:at(chart)+"%"}}/>}
     {credit!=null&&<i className="rail-play-marker" title={"Your play: "+fmt(credit)} style={{bottom:at(credit)+"%",background:accent}}/>}
    </div>
   </div>
  </div>}
 </div>
}
