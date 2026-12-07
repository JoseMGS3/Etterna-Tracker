import {useEffect,useState} from "react";
import {getRecommendations,skills} from "./api";
import type {Chart,RecommendationOptions,RecommendationPage} from "./api";
import {ChartArt} from "./chart-art";
import {msdColor,RateBadge} from "./presentation";
const danPools:Record<string,string>={rc:"Regular",ln:"LN",speed:"Speed",stamina:"Stamina",jack:"Jack",tech:"Tech",hybrid_rc:"Hybrid RC (primary)",hybrid_ln:"Hybrid LN (primary)"};
const pct=(v:number|null|undefined)=>v==null?"—":(v*100).toFixed(2)+"%";
const num=(v:number|null|undefined)=>v==null?"—":v.toFixed(2);
const signed=(v:number)=> (v>=0?"+":"")+v.toFixed(2);
const defaults:RecommendationOptions={tab:"training",mode:"native",pool:"Overall",level:"progressive",rate:100,played:"all",pb_mode:"same",query:"",limit:20,offset:0};
export function RecommendedPage({onOpen,revision}:{onOpen:(chart:Chart)=>void;revision:number}){
 const [filters,setFilters]=useState(defaults),[page,setPage]=useState<RecommendationPage|null>(null),[error,setError]=useState(""),[refresh,setRefresh]=useState(0);
 function patch(p:Partial<RecommendationOptions>){setFilters(old=>({...old,...p,offset:0}))}
 function mode(m:"native"|"dan"){patch({mode:m,pool:m==="native"?"Overall":"rc"})}
 function tab(t:"training"|"pb"){patch({tab:t,...(t==="pb"&&filters.pool.startsWith("hybrid")?{pool:"rc"}:{})})}
 useEffect(()=>{let active=true;setPage(null);setError("");const timer=window.setTimeout(()=>{getRecommendations(filters).then(p=>{if(active)setPage(p)},e=>{if(active)setError(String(e))})},150);return()=>{active=false;clearTimeout(timer)}},[filters,revision,refresh]);
 const metric=filters.mode==="native"?"MSD":"Raw Dan";
 const accuracy=filters.mode==="native"?"Wife J4":filters.pool==="ln"||filters.pool==="hybrid_ln"?"ScoreV2":"ScoreV1";
 return <><h1>recommended</h1>
 <div className="tabs" role="tablist" aria-label="Recommendation category"><button role="tab" aria-selected={filters.tab==="training"} className={filters.tab==="training"?"active":""} onClick={()=>tab("training")}>Skill Training</button><button role="tab" aria-selected={filters.tab==="pb"} className={filters.tab==="pb"?"active":""} onClick={()=>tab("pb")}>Improve PB</button></div>
 <section className="panel recommendation-controls"><p>{filters.tab==="training"?"Train a skill at a difficulty relative to your recent best maps.":"Find supported opportunities to beat a personal best or try a slightly higher rate."}</p>
 <div className="controls"><select aria-label="Rating system" value={filters.mode} onChange={e=>mode(e.target.value as "native"|"dan")}><option value="native">Native · MSD</option><option value="dan">Dan</option></select>
 <select aria-label="Training skill or Dan family" value={filters.pool} onChange={e=>patch({pool:e.target.value})}>{(filters.mode==="native"?skills:Object.keys(danPools).filter(s=>filters.tab!=="pb"||!s.startsWith("hybrid"))).map(s=><option key={s} value={s}>{danPools[s]??s}</option>)}</select>
 <select aria-label="Target rate" value={filters.rate} onChange={e=>patch({rate:Number(e.target.value)})}>{Array.from({length:27},(_,i)=>70+i*5).map(r=><option key={r} value={r}>{(r/100).toFixed(2)}x</option>)}</select>
 {filters.tab==="training"?<><select aria-label="Training intensity" value={filters.level} onChange={e=>patch({level:e.target.value as RecommendationOptions["level"]})}><option value="comfortable">Comfortable</option><option value="progressive">Progressive</option><option value="challenge">Challenge</option></select><select aria-label="Linked chart filter" value={filters.played} onChange={e=>patch({played:e.target.value as RecommendationOptions["played"]})}><option value="all">All charts</option><option value="unplayed">No linked ChartKey</option><option value="played">Linked ChartKey</option></select></>:<select aria-label="PB goal" value={filters.pb_mode} onChange={e=>patch({pb_mode:e.target.value as RecommendationOptions["pb_mode"]})}><option value="same">Improve accuracy</option><option value="faster">Higher rate</option></select>}
 <button onClick={()=>setRefresh(x=>x+1)}>↻ Refresh</button></div>
 <div className="controls"><input aria-label="Search recommendations" placeholder="Search charts…" maxLength={300} value={filters.query} onChange={e=>patch({query:e.target.value})}/></div>
 {page&&<div className="rec-meta"><span>Personal anchor <b>{num(page.anchor)} {metric}</b></span><span>{page.anchor_maps} anchor maps · {page.pool_maps} observed maps</span><span>{page.capped?"Top "+page.cap:page.total} recommendations</span></div>}
 <p className="muted foot">Local installed charts only. Estimated accuracy is a historical best-performance envelope, not a guaranteed target. Dan recommendations use analyzed rates. Refresh after Library Analysis.</p></section>
 {error?<p className="error">{error}</p>:!page?<p className="muted">Finding recommendations…</p>:page.reason?<section className="panel muted">{page.reason}</section>:null}
 <div className="score-list">{page?.items.map(item=>{const c=item.chart,est=item.estimate,pb=item.pb;return <button key={c.chart_id+":"+c.analysis_rate} className="score-row rec-row" onClick={()=>onOpen(c)}><ChartArt id={c.chart_id} size="small" className="chart-icon"/><div className="song-info"><b>{c.title} <RateBadge rate={c.analysis_rate??1}/></b><span>{[c.artist,c.charter,c.pack].filter(Boolean).join(" · ")}</span><small>{c.dominant??"Unknown skillset"}{c.analysis?" · "+c.analysis.category.toUpperCase():""}{c.analysis?.tiles.length?" · "+c.analysis.tiles.join(" / "):""}</small><small>{item.reason==="improve_accuracy"?"Improve existing PB":item.reason==="higher_rate"?"Try a higher rate":filters.level+" training"} · {c.known_chart_key?"Linked chart":"No linked ChartKey"}</small>{pb&&<small>PB {pct(pb.accuracy)} at {num(pb.rate)}x{pb.date_time?" · "+pb.date_time.slice(0,10):""}{pb.gain!=null?" · estimated +"+(pb.gain*100).toFixed(2)+" pp":""}</small>}</div><div className="rec-metrics"><strong style={{color:filters.mode==="native"?msdColor(c.msd):"var(--accent-light)"}}>{num(item.difficulty)} <small>{metric}</small></strong>{item.delta!=null&&<small>{signed(item.delta)} vs anchor</small>}{est?<><b>{pct(est.median)} <small>{accuracy}</small></b><small>{pct(est.q25)}–{pct(est.q75)} · {est.maps} maps</small></>:<small>No supported accuracy estimate</small>}</div></button>})}</div>
 {page&&page.total>0&&<div className="pagination"><button disabled={!filters.offset} onClick={()=>setFilters(o=>({...o,offset:Math.max(0,o.offset-o.limit)}))}>‹ Previous</button><span>{Math.floor(filters.offset/filters.limit)+1} / {Math.max(1,Math.ceil(page.total/filters.limit))}</span><button disabled={filters.offset+filters.limit>=page.total} onClick={()=>setFilters(o=>({...o,offset:o.offset+o.limit}))}>Next ›</button></div>}
 </>
}
