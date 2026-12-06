import {useEffect,useState} from "react";
import {getCharts,skills} from "./api";
import {perfStart,afterFrame} from "./ui-perf";
import type {Chart,ChartPage,Skill} from "./api";
import {ChartArt} from "./chart-art";
import {msdColor} from "./presentation";
import {chartFilters,readFilters,writeFilters,CHART_KEY} from "./list-filters";
import type {ChartFilters} from "./list-filters";
export function ChartLibrary({onOpen,revision}:{onOpen:(c:Chart)=>void;revision:number}){
 const [filters,setFilters]=useState(()=>chartFilters(readFilters(CHART_KEY)));
 const {query,skill,played,sort,direction}=filters;
 const [offset,setOffset]=useState(0),[page,setPage]=useState<ChartPage|null>(null),[error,setError]=useState("");
 useEffect(()=>writeFilters(CHART_KEY,filters),[filters]);
 function updateFilter(patch:Partial<ChartFilters>){setFilters(old=>({...old,...patch}));setOffset(0)}
 useEffect(()=>{const started=perfStart();let cancelFrame=()=>{};let active=true;setPage(null);setError("");const timer=window.setTimeout(()=>getCharts({query,skill,played,sort,direction,limit:30,offset}).then(x=>{if(active){setPage(x);cancelFrame=afterFrame("Chart library ready",started,{items:x.items.length,offset})}},e=>{if(active)setError(String(e))}),query?180:0);return()=>{active=false;clearTimeout(timer);cancelFrame()}},[query,skill,played,sort,direction,offset,revision]);
 return <><h1>charts</h1><div className="controls"><input aria-label="Search charts" placeholder="Search title, artist, charter or pack…" maxLength={300} value={query} onChange={e=>{updateFilter({query:e.target.value})}}/><select aria-label="Dominant skillset" value={skill} onChange={e=>{updateFilter({skill:e.target.value as Skill})}}>{skills.map(s=><option key={s}>{s}</option>)}</select><select aria-label="Played filter" value={played} onChange={e=>{updateFilter({played:e.target.value})}}><option value="all">All charts</option><option value="played">Linked plays</option><option value="unplayed">No linked plays</option></select><select aria-label="Chart sort" value={sort} onChange={e=>{updateFilter({sort:e.target.value})}}><option value="msd">MSD</option><option value="title">Title</option><option value="plays">Plays</option></select><button onClick={()=>{updateFilter({direction:direction==="desc"?"asc":"desc"})}}>{direction==="desc"?"↓":"↑"}</button></div>
 <p className="muted results">{error||(!page?"Loading…":page.total.toLocaleString()+" cached 4K charts · MSD at 1.00x")}</p><div className="score-list">{page?.items.map(c=><button key={c.chart_id} className="score-row library-row" onClick={()=>onOpen(c)}><ChartArt id={c.chart_id} size="small" className="chart-icon"/><div className="song-info"><b>{c.title}</b><span>{[c.artist,c.charter,c.pack].filter(Boolean).join(" · ")}</span><small>{c.dominant??"Unknown skillset"} · {c.plays} linked plays</small></div><div className="primary-metric" style={{color:msdColor(c.msd)}}>{c.msd?.toFixed(2)??"—"}<small> MSD</small></div></button>)}</div>{page&&<div className="pagination"><button disabled={!offset} onClick={()=>setOffset(x=>Math.max(0,x-30))}>‹ Previous</button><span>{Math.floor(offset/30)+1} / {Math.max(1,Math.ceil(page.total/30))}</span><button disabled={offset+30>=page.total} onClick={()=>setOffset(x=>x+30)}>Next ›</button></div>}</>
}
