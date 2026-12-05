import React,{useEffect,useState} from "react";
import {getHistory,skills} from "./api";
import type {Chart,Page,Play,Skill,Side,Tab} from "./api";
import {DanBadge,msdColor} from "./presentation";
import {ChartArt} from "./chart-art";
const fmt=(x:number|null|undefined,d=2)=>x==null?"—":x.toFixed(d);
const acc=(x:number|null|undefined)=>x==null?"—":fmt(x*100)+"%";
const count=(x:number|null|undefined)=>x==null?"—":x.toLocaleString("en-US");
const positive=(x:number|null|undefined)=>x!=null&&x>0?x:null;
export type DetailContext={tab:Tab;skill:Skill;side:Side};
function Bars({values,selected}:{values?:Record<Skill,number|null>|null;selected?:Skill}){
 const rows=skills.slice(1).map(s=>({s,v:positive(values?.[s])})).sort((a,b)=>(b.v??-1)-(a.v??-1));
 const max=Math.max(1,...rows.map(r=>r.v??0));
 return <div className="detail-bars">{rows.map(r=><div key={r.s} className={r.s===selected?"chosen":""}><span>{r.s}</span><span className="skill-track"><span style={{width:((r.v??0)/max*100)+"%",background:r.s===selected?"var(--pink-light)":"var(--pink)"}}/></span><b>{fmt(r.v)}</b></div>)}</div>
}
function Stat({label,value}:{label:string;value:string}){return <div className="detail-stat"><strong>{value}</strong><small>{label}</small></div>}
function DanCredit({play,side}:{play:Play;side:Side}){
 const d=play.dan_detail?.[side],raw=d?.raw,credit=d?.credit;
 const center=Math.floor(raw??credit??1),lo=Math.max(0,Math.min(center-1,Math.floor(credit??center))),hi=Math.max(lo+3,Math.ceil(Math.max(raw??0,credit??0)+.01));
 const pos=(v:number)=>Math.max(0,Math.min(100,(v-lo)/(hi-lo)*100));
 return <div className="detail-side"><small>DAN CREDIT · {side==="rc"?"Regular":"LN"}</small><div className="credit-values"><div><small>Map</small><strong>{fmt(raw)}</strong><DanBadge label={d?.raw_label} side={side}/></div><span>→</span><div><small>Your play</small><strong className="credit-play">{fmt(credit)}</strong><DanBadge label={d?.credit_label} side={side}/></div></div>
 {raw!=null&&<div className="credit-ladder"><div className="credit-track">{Array.from({length:hi-lo+1},(_,i)=><span key={i} style={{left:pos(lo+i)+"%"}}>{lo+i}</span>)}<i className="map-mark" title={"Map "+fmt(raw)} style={{left:pos(raw)+"%"}}/>{credit!=null&&<i className="play-mark" title={"Your play "+fmt(credit)} style={{left:pos(credit)+"%"}}/>}</div></div>}
 {credit==null&&<p className="muted foot">No validated contribution.</p>}</div>
}
function History({id,onSelect}:{id?:string|null;onSelect:(p:Play)=>void}){
 const [page,setPage]=useState<Page|null>(null),[sort,setSort]=useState("date"),[offset,setOffset]=useState(0),[error,setError]=useState("");
 useEffect(()=>{if(!id)return;let active=true;setPage(null);setError("");getHistory(id,sort,offset).then(x=>{if(active)setPage(x)},e=>{if(active)setError(String(e))});return()=>{active=false}},[id,sort,offset]);
 if(!id)return <p className="muted">Chart identity unavailable or ambiguous; history is not merged.</p>;
 return <><div className="controls"><select aria-label="History sort" value={sort} onChange={e=>{setSort(e.target.value);setOffset(0)}}>{["date","wife","ssr","dan","msd"].map(s=><option key={s}>{s}</option>)}</select></div>{error?<p className="error">{error}</p>:!page?<p>Loading…</p>:<><p className="muted">{page.total} verified linked plays</p>{page.items.map(p=><button className="history-row" key={p.score_key} onClick={()=>onSelect(p)}><span>{p.date_time??"—"}</span><span>{fmt(p.rate)}x</span><b>{acc(p.wife)}</b><span>SSR {fmt(p.ssr)}</span></button>)}<div className="pagination"><button disabled={!offset} onClick={()=>setOffset(x=>Math.max(0,x-20))}>Previous</button><button disabled={offset+20>=page.total} onClick={()=>setOffset(x=>x+20)}>Next</button></div></>}</>
}
export function ChartDetail({play,chart,context,player,onClose,onSelect,error}:{play?:Play|null;chart?:Chart|null;context:DetailContext;player?:string;onClose:()=>void;onSelect:(p:Play)=>void;error?:string}){
 const [tab,setTab]=useState<"score"|"map"|"scores">(play?"score":"map");
 useEffect(()=>{const key=(e:KeyboardEvent)=>{if(e.key==="Escape")onClose()};window.addEventListener("keydown",key);return()=>window.removeEventListener("keydown",key)},[onClose]);
 const source=play??chart;if(!source)return null;
 const id=play?.library_id??chart?.chart_id;
 const judged=play&&(context.tab==="dan"?play.side_judgments?.[context.side]:play.judgments);
 const ssr=positive(play?.ssrs[context.skill]);
 const header=context.tab==="rated"&&play?ssr:context.tab==="dan"&&play?play[context.side]:source.msd;
 const metric=context.tab==="rated"&&play?context.skill+" SSR":context.tab==="dan"&&play?"Dan credit":"MSD";
 const labels=["MAX","300","200","100","50","Miss"],colors=["#a3e0e9","#f3d064","#9bdd67","#659ce3","#9ea5b0","#e65f76"];
 return <div className="modal-shade" onClick={onClose}><section className="score-detail" role="dialog" aria-modal="true" aria-label="Chart and score details" onClick={e=>e.stopPropagation()}>
  <div className="detail-hero"><ChartArt id={play?.art_id??id} size="large"/><div className="hero-shade"/><div className="detail-hero-content"><div className="detail-tags"><span>4K</span>{play?.category&&<span>{play.category.toUpperCase()}</span>}<button aria-label="Close details" onClick={onClose}>×</button></div><div className="hero-title"><div><h2>{source.title}</h2><small>{source.artist??"Unknown artist"}{source.charter?" · mapped by "+source.charter:""}</small><div className="hero-meta"><span>MSD {fmt(source.msd)}</span><span>{source.dominant??"—"}</span>{play&&<span>{fmt(play.rate)}x</span>}</div></div><div className="hero-rating"><strong style={{color:msdColor(header)}}>{fmt(header)}</strong><small>{metric}</small></div></div></div></div>
  <div className="detail-tabs" role="tablist">{(["score","map","scores"] as const).filter(t=>t!=="score"||play).map(t=><button role="tab" aria-selected={tab===t} className={tab===t?"active":""} key={t} onClick={()=>setTab(t)}>{t==="map"?"Map info":t}</button>)}</div>
  <div className="detail-content">
   {error&&<p className="error">{error}</p>}
   {tab==="score"&&play&&<div className={"score-detail-grid "+((context.tab==="rated"||context.tab==="dan")?"has-side":"")}><div className="score-summary">
    <div className="detail-score-head"><span className="detail-grade">{play.wife_grade??"—"}</span><div className="detail-accuracy"><strong>{acc(play.wife)}</strong><small>{player??"Local player"} · Wife J4 · {play.date_time??"Unknown date"}</small></div><div className="detail-ratio"><strong>{judged&&judged[2]?fmt(judged[1]/judged[2])+":1":"—"}</strong><small>MAX:300</small></div></div>
    <div className="detail-judgments">{labels.map((l,i)=><div key={l}><strong style={{color:colors[i]}}>{count(judged?.[i+1])}</strong><small>{l}</small></div>)}</div><small className="muted">{judged?"Validated simulation judgements":"Validated judgements unavailable"}</small>
    <div className="detail-bottom"><Stat label="Max combo" value={play.max_combo==null?"—":count(play.max_combo)+"x"}/><Stat label="Rate" value={fmt(play.rate)+"x"}/><Stat label="Accuracy V1" value={play.accuracy_v1==null?"—":fmt(play.accuracy_v1)+"%"}/><Stat label="Accuracy V2" value={play.accuracy_v2==null?"—":fmt(play.accuracy_v2)+"%"}/></div>
    <p className="muted foot">{play.modifiers||"No recorded modifiers"} · {play.status.replaceAll("_"," ")}</p>{play.unrated_reasons?.length?<p className="error foot">{play.unrated_reasons.join(" · ")}</p>:null}
   </div>{context.tab==="rated"&&<div className="detail-side"><div className="skill-detail-head"><div><small>SKILL RATING</small><div>{context.skill}</div></div><strong style={{color:msdColor(ssr)}}>{fmt(ssr)}</strong></div><Bars values={play.ssrs} selected={context.skill}/></div>}{context.tab==="dan"&&<DanCredit play={play} side={context.side}/>}</div>}
   {tab==="map"&&<><div className="detail-bottom"><Stat label="Pack" value={source.pack??"—"}/><Stat label="Difficulty" value={source.difficulty??"—"}/><Stat label={play?"MSD at played rate":"MSD at 1.00x"} value={fmt(source.msd)}/><Stat label="Notes" value={count(play?.note_count)}/><Stat label="Holds" value={count(play?.holds)}/><Stat label="OD (simulation)" value={fmt(play?.od)}/><Stat label="Played duration" value={play?.played_seconds==null?"—":fmt(play.played_seconds,1)+" s"}/><Stat label="Chart Dan (Regular)" value={fmt(play?.dan_detail?.rc?.raw)}/><Stat label="Chart Dan (LN)" value={fmt(play?.dan_detail?.ln?.raw)}/></div><h3>Chart skillsets · MSD</h3><Bars values={source.msds}/><p className="muted foot">ChartKey: {source.chart_key}</p></>}
   {tab==="scores"&&<History key={id??"unknown"} id={id} onSelect={p=>{setTab("score");onSelect(p)}}/>}
  </div>
 </section></div>
}
