import React,{useEffect,useState} from "react";
import {getHistory,getJudgments,getScoreChartDifficulty,skills} from "./api";
import {perfStart,afterFrame} from "./ui-perf";
import {NativeJudgmentPlot} from "./judgment-plot";
import {DanJudgmentPlot} from "./dan-judgment-plot";
import type {Chart,Page,Play,Skill,Side,Tab,JudgmentDetail,ScoreChartDifficulty} from "./api";
import {msdColor,RateBadge} from "./presentation";
import {DanCreditRail} from "./dan-credit-rail";
import {ChartArt} from "./chart-art";
import {debugLog,playerUnratedReason} from "./debug-log";
import {useDebugEnabled} from "./debug-console";
function danCreditReason(reason:string|undefined){
 if(!reason)return "No validated credit for this side";
 if(reason==="below_bar")return "Below the minimum Dan credit accuracy";
 if(reason==="low_od"||reason==="reference OD below side floor")return "OD below the eligible Dan range";
 if(reason.includes("secondary")&&reason.includes("rate"))return "Secondary credit is not defined at this rate";
 if(reason.includes("LN section analysis")||reason.includes("LN section or Rice difficulty"))return "Verified secondary LN section analysis unavailable";
 if(reason.includes("hold share"))return "Hold share below the secondary LN requirement";
 if(reason.includes("note share"))return "LN section too small for secondary credit";
 if(reason.includes("0.5 Dan"))return "LN section difficulty is less than 0.5 Dan above RC";
 if(reason.includes("tile"))return "Validated RC skill classification unavailable";
 if(reason.includes("Hybrid")||reason.includes("hybrid"))return "Required Mixed side evidence unavailable";
 return "Replay or chart evidence does not qualify";
}
function mixedEvidence(play:Play|null|undefined){
 const audit=play?.dan_audit as {rejections?:Record<string,string>}|null;
 return Boolean(play?.category==="hybrid"||play?.mixed_evidence||Object.values(audit?.rejections??{}).some(r=>typeof r==="string"&&/hybrid|hold share below 35 percent|verified LN section analysis unavailable|LN section note share below 30 percent|LN sections less than 0.5 Dan above Rice|secondary LN credit requires 1.0x|secondary Rice credit not defined|LN section analysis failed|LN section or Rice difficulty unavailable|secondary Rice half unresolved/i.test(r)));
}
function MixedDanCredit({play,difficulty,loading,onAnalyze}:{play:Play;difficulty:ScoreChartDifficulty|null;loading:boolean;onAnalyze:()=>void}){
 const audit=play.dan_audit as {rejections?:Record<string,string>}|null;
 const rejected=audit?.rejections??{};
 if(!mixedEvidence(play))return null;
 return <section className="panel"><h3>Mixed chart · Difficulty and credit</h3>{(["rc","ln"] as const).map(side=>{
 const credit=play[side],half=difficulty?.[side],basis=play.dan_detail?.[side]?.raw;
 return <div key={side}><b>{side==="rc"?"RC (Regular)":"LN"}</b> · Chart Dan {half?((half.display_name??half.label??"")+" ("+fmt(half.raw_dan)+")"):"—"} · Credited Dan {fmt(credit)}
 {basis!=null&&<small className="muted"> · Credit difficulty basis {fmt(basis)}</small>}
 <p className="muted foot">{credit!=null?(play.selected_sides.includes(side)?"Selected clear for this chart family":"Eligible clear; not the selected clear for this side"):danCreditReason(rejected[side]??rejected.score)}</p></div>;
 })}
 <button type="button" onClick={onAnalyze} disabled={loading||!play.variant_key}>{loading?"Calculating…":difficulty?.complete?"Recheck chart difficulty":"Calculate chart difficulty"}</button>
 <p className="muted foot">{!play.variant_key?"Exact chart identity unavailable.":difficulty?.complete?(difficulty.od_source==="published_simulation_od"?"Calculated at the published score OD and rate.":"Calculated using the current chart reference OD; no historical simulation inferred.")+" Player credit unchanged.":difficulty?.reason??"Calculate both chart difficulties without changing score credit."}</p>
 </section>;
}
const fmt=(x:number|null|undefined,d=2)=>x==null?"—":x.toFixed(d);
const acc=(x:number|null|undefined)=>x==null?"—":fmt(x*100)+"%";
const count=(x:number|null|undefined)=>x==null?"—":x.toLocaleString("en-US");
const positive=(x:number|null|undefined)=>x!=null&&x>0?x:null;
export type DetailContext={tab:Tab;skill:Skill;side:Side};
export type DetailTab="score"|"map"|"scores";
function Bars({values,selected}:{values?:Record<Skill,number|null>|null;selected?:Skill}){
 const rows=skills.slice(1).map(s=>({s,v:positive(values?.[s])})).sort((a,b)=>(b.v??-1)-(a.v??-1));
 const max=Math.max(1,...rows.map(r=>r.v??0));
 return <div className="detail-bars">{rows.map(r=><div key={r.s} className={r.s===selected?"chosen":""}><span>{r.s}</span><span className="skill-track"><span style={{width:((r.v??0)/max*100)+"%",background:r.s===selected?"var(--accent-light)":"var(--accent)"}}/></span><b>{fmt(r.v)}</b></div>)}</div>
}
function DebugKey({label,value}:{label:string;value:string|null|undefined}){
 const [message,setMessage]=useState("");
 if(!value)return <div>{label}: —</div>;
 async function copy(){try{await navigator.clipboard.writeText(value!);setMessage("Copied")}catch{setMessage("Select the key and press Ctrl+C")}}
 return <label><span>{label}</span><input aria-label={label} readOnly value={value} onFocus={e=>e.target.select()} style={{width:"100%"}}/><button type="button" onClick={()=>void copy()}>Copy {label}</button>{message&&<span role="status"> {message}</span>}</label>
}
function Stat({label,value}:{label:string;value:string}){return <div className="detail-stat"><strong>{value}</strong><small>{label}</small></div>}
function History({id,onSelect}:{id?:string|null;onSelect:(p:Play)=>void}){
 const [page,setPage]=useState<Page|null>(null),[sort,setSort]=useState("date"),[offset,setOffset]=useState(0),[error,setError]=useState("");
 useEffect(()=>{if(!id)return;let active=true;setPage(null);setError("");getHistory(id,sort,offset).then(x=>{if(active)setPage(x)},e=>{if(active)setError(String(e))});return()=>{active=false}},[id,sort,offset]);
 if(!id)return <p className="muted">Chart identity unavailable or ambiguous; history is not merged.</p>;
 return <><div className="controls"><select aria-label="History sort" value={sort} onChange={e=>{setSort(e.target.value);setOffset(0)}}>{["date","wife","ssr","dan","msd"].map(s=><option key={s}>{s}</option>)}</select></div>{error?<p className="error">{error}</p>:!page?<p>Loading…</p>:<><p className="muted">{page.total} verified linked plays</p>{page.items.map(p=><button className="history-row" key={p.score_key} onClick={()=>onSelect(p)}><span>{p.date_time??"—"}</span><RateBadge rate={p.rate}/><b>{acc(p.wife)}</b><span>SSR {fmt(p.ssr)}</span></button>)}<div className="pagination"><button disabled={!offset} onClick={()=>setOffset(x=>Math.max(0,x-20))}>Previous</button><button disabled={offset+20>=page.total} onClick={()=>setOffset(x=>x+20)}>Next</button></div></>}</>
}
export function ChartDetail({play,chart,context,player,onClose,onBack,onSelect,error,initialTab}:{play?:Play|null;chart?:Chart|null;context:DetailContext;player?:string;onClose:()=>void;onBack:()=>void;onSelect:(p:Play)=>void;error?:string;initialTab?:DetailTab}){
 const debug=useDebugEnabled();
 const [tab,setTab]=useState<DetailTab>(initialTab??(play?"score":"map"));
 const [plotMode,setPlotMode]=useState<"native"|"dan">("native");
 useEffect(()=>setPlotMode("native"),[play?.score_key]);
 useEffect(()=>{if(play)debugLog("Judgment view",{score_key:play.score_key,chart_key:play.chart_key,view:tab,plot_mode:plotMode,side:context.side,published_status:play.status})},[play?.score_key,tab,plotMode,context.side]);
 const [judgmentData,setJudgmentData]=useState<JudgmentDetail|null>(null),[judgmentError,setJudgmentError]=useState("");
 const [chartDifficulty,setChartDifficulty]=useState<ScoreChartDifficulty|null>(null),[difficultyLoading,setDifficultyLoading]=useState(false);
 const difficultySequence=React.useRef(0);
 useEffect(()=>{difficultySequence.current++;setChartDifficulty(null);setDifficultyLoading(false);if(mixedEvidence(play)&&play?.variant_key)void analyzeChart();return()=>{difficultySequence.current++}},[play?.score_key]);
 async function analyzeChart(){
   if(!play?.variant_key)return;
   const seq=++difficultySequence.current;setDifficultyLoading(true);setChartDifficulty(null);
   try{const result=await getScoreChartDifficulty(play.score_key);if(seq===difficultySequence.current)setChartDifficulty(result)}
   catch(e){if(seq===difficultySequence.current)setChartDifficulty({complete:false,reason:String(e),production_rating_changed:false})}
   finally{if(seq===difficultySequence.current)setDifficultyLoading(false)}
 }

 useEffect(()=>{const started=perfStart();let cancelFrame=()=>{};let active=true;setJudgmentData(null);setJudgmentError("");if(play&&tab==="score")getJudgments(play.score_key).then(d=>{if(active){setJudgmentData(d);cancelFrame=afterFrame("Native judgments ready",started,{events:d.events.length})}},e=>{if(active)setJudgmentError(String(e))});return()=>{active=false;cancelFrame()}},[play?.score_key,tab]);
 useEffect(()=>{const key=(e:KeyboardEvent)=>{if(e.key==="Escape"){e.preventDefault();onBack()}};window.addEventListener("keydown",key);return()=>window.removeEventListener("keydown",key)},[onBack]);
 const source=play??chart;if(!source)return null;
 const id=play?.library_id??chart?.chart_id;
 const simulated=play&&(context.tab==="dan"?play.side_judgments?.[context.side]:play.judgments);
 const native=judgmentData?.native;
 const judged=native?.counts;
 const ssr=positive(play?.ssrs[context.skill]);
 const header=context.tab==="rated"&&play?ssr:context.tab==="dan"&&play?play[context.side]:source.msd;
 const metric=context.tab==="rated"&&play?context.skill+" SSR":context.tab==="dan"&&play?"Dan credit":"MSD";
 const labels=["Marvelous","Perfect","Great","Good","Boo","Miss"],colors=["#a3e0e9","#f3d064","#9bdd67","#659ce3","#9ea5b0","#e65f76"];
 return <div className="modal-shade" onClick={onClose}><section className="score-detail" role="dialog" aria-modal="true" aria-label="Chart and score details" onClick={e=>e.stopPropagation()}>
  <div className="detail-hero"><ChartArt id={play?.art_id??id} size="large"/><div className="hero-shade"/><div className="detail-hero-content"><div className="detail-tags"><button type="button" className="detail-back" aria-label="Go back to previous menu" title="Back (Esc)" onClick={onBack}>← Back</button><span>4K</span>{(play?.category??chart?.analysis?.category)&&<span>{(play?.category??chart?.analysis?.category)?.toUpperCase()}</span>}<button aria-label="Close details" onClick={onClose}>×</button></div><div className="hero-title"><div><h2>{source.title}</h2><small>{source.artist??"Unknown artist"}{source.charter?" · mapped by "+source.charter:""}</small><div className="hero-meta"><span>MSD {fmt(source.msd)}</span><span>{source.dominant??"—"}</span>{(play||chart?.analysis_rate!=null)&&<RateBadge rate={play?.rate??chart?.analysis_rate??1}/>}</div></div><div className="hero-rating"><strong style={{color:msdColor(header)}}>{fmt(header)}</strong><small>{metric}</small></div></div></div></div>
  <div className="detail-tabs" role="tablist">{(["score","map","scores"] as const).filter(t=>t!=="score"||play).map(t=><button role="tab" aria-selected={tab===t} className={tab===t?"active":""} key={t} onClick={()=>setTab(t)}>{t==="map"?"Chart info":t}</button>)}</div>
  <div className="detail-content">
   {error&&<p className="error">{error}</p>}
   {tab==="score"&&play&&<div className={"score-detail-grid "+((context.tab==="rated"||context.tab==="dan")?"has-side":"")}><div className="score-summary">
    <div className="detail-score-head"><span className="detail-grade">{play.wife_grade??"—"}</span><div className="detail-accuracy"><strong>{acc(play.wife)}</strong><small>{player??"Local player"} · Wife J4 · {play.date_time??"Unknown date"}</small></div><div className="detail-ratio"><strong>{judged?.[0]!=null&&judged[1]?fmt(judged[0]/judged[1])+":1":"—"}</strong><small>Marvelous:Perfect</small></div></div>
    <div className="detail-judgments">{labels.map((l,i)=><div key={l}><strong style={{color:colors[i]}}>{count(judged?.[i])}</strong><small>{l}</small></div>)}</div><small className="muted">{judged?"Original Etterna judgments · saved judge":"Original judgments "+(judgmentError||judgmentData?"unavailable":"loading…")}</small>
    {native&&<div className="detail-bottom"><Stat label="Original Wife" value={acc(native.wife)}/><Stat label="Judge scale" value={fmt(native.judge_scale)}/><Stat label="Held" value={count(native.held)}/><Stat label="Hold drops" value={count(native.let_go)}/><Stat label="Missed holds" value={count(native.hold_missed)}/><Stat label="Mine hits" value={count(native.mines)}/></div>}
    {simulated&&<details className="dan-judgment-details"><summary>Dan simulation judgments (not native)</summary><div className="detail-judgments">{["MAX","300","200","100","50","Miss"].map((l,i)=><div key={l}><strong style={{color:colors[i]}}>{count(simulated[i+1])}</strong><small>{l}</small></div>)}</div><small>These judgments use the Dan simulation rules and may differ from Etterna.</small></details>}
    {judgmentError&&<p className="error foot">{judgmentError}</p>}
    <div className="detail-bottom"><Stat label="Max combo" value={play.max_combo==null?"—":count(play.max_combo)+"x"}/><div className="detail-stat"><div><RateBadge rate={play.rate}/></div><small>Rate</small></div><Stat label="Dan accuracy V1" value={play.accuracy_v1==null?"—":fmt(play.accuracy_v1)+"%"}/><Stat label="Dan accuracy V2" value={play.accuracy_v2==null?"—":fmt(play.accuracy_v2)+"%"}/></div>
    <MixedDanCredit play={play} difficulty={chartDifficulty} loading={difficultyLoading} onAnalyze={()=>void analyzeChart()}/><p className="muted foot">{play.modifiers||"No recorded modifiers"}{debug&&<> · {play.status.replaceAll("_"," ")}</>}</p>{play.unrated_reasons?.length?<p className="muted foot">{debug?play.unrated_reasons.join(" · "):playerUnratedReason(play.unrated_reasons)}</p>:null}
   </div>{context.tab==="rated"&&<div className="detail-side"><div className="skill-detail-head"><div><small>SKILL RATING</small><div>{context.skill}</div></div><strong style={{color:msdColor(ssr)}}>{fmt(ssr)}</strong></div><Bars values={play.ssrs} selected={context.skill}/></div>}{context.tab==="dan"&&<div className="detail-side"><DanCreditRail key={play.score_key+":"+context.side} play={play} side={context.side}/></div>}
   <div className="score-replay-panel">
    <div className="tabs judgment-mode"><button className={plotMode==="native"?"active":""} onClick={()=>setPlotMode("native")}>Etterna Native</button><button className={plotMode==="dan"?"active":""} onClick={()=>setPlotMode("dan")}>Dan Simulation</button></div>
    {plotMode==="native"?(judgmentData&&<NativeJudgmentPlot key={play.score_key} data={judgmentData}/>):<DanJudgmentPlot key={play.score_key} play={play} initialSide={context.side}/>}
   </div></div>}
   {tab==="map"&&<><div className="detail-bottom"><Stat label="Pack" value={source.pack??"—"}/><Stat label="Difficulty" value={source.difficulty??"—"}/><Stat label={play?"MSD at played rate":"MSD at "+(chart?.analysis_rate??1).toFixed(2)+"x"} value={fmt(source.msd)}/><Stat label="Notes" value={count(play?.note_count)}/><Stat label="Holds" value={count(play?.holds)}/><Stat label={play?"OD (simulation)":"Reference OD"} value={fmt(play?.od??chart?.analysis?.od)}/><Stat label="Played duration" value={play?.played_seconds==null?"—":fmt(play.played_seconds,1)+" s"}/><Stat label="Chart Dan (Regular)" value={fmt(mixedEvidence(play)?chartDifficulty?.rc?.raw_dan:play?.dan_detail?.rc?.raw??chart?.analysis?.rice?.raw_dan)}/><Stat label="Chart Dan (LN)" value={fmt(mixedEvidence(play)?chartDifficulty?.ln?.raw_dan:play?.dan_detail?.ln?.raw??chart?.analysis?.ln?.raw_dan)}/></div>{play&&mixedEvidence(play)&&<><button type="button" disabled={difficultyLoading||!play.variant_key} onClick={()=>void analyzeChart()}>{difficultyLoading?"Calculating…":"Calculate chart difficulty"}</button><p className="muted foot">{chartDifficulty?.reason??"Chart difficulty is independent of score credit."}</p></>}{!play&&chart?.analysis&&<><div className="detail-bottom"><Stat label="Category" value={chart.analysis.category}/><Stat label="Rice tiles" value={chart.analysis.tiles.join(" / ")||"—"}/><Stat label="Candidate sides" value={chart.analysis.candidate_sides.join(" / ")||"—"}/><Stat label="OD source" value={chart.analysis.od_source}/></div><p className="muted foot">Chart difficulty only, not player credit. Native MSD is displayed above. {chart.analysis.tile_reason&&"Tile evidence unavailable: "+chart.analysis.tile_reason}</p></>}<h3>Chart skillsets · {chart?.msd_engine==="native527"&&!play?"MinaCalc 527 candidate MSD":"MSD"}</h3>{!play&&chart?.msd_engine==="native527"&&<p className="muted foot">Experimental · {chart.msd_timing??"no current result"} · {chart.msd_comparison?.replaceAll("_"," ")}. {chart.msd_max_abs_error!=null?"Maximum grid difference vs stored cache: "+chart.msd_max_abs_error.toFixed(6)+".":""} {chart.msd_reason&&" Last failed attempt: "+chart.msd_reason+"."} No production rating change.</p>}<Bars values={source.msds}/></>}
   {debug&&<details className="developer-details" open><summary>Developer information</summary><DebugKey label="ChartKey" value={source.chart_key}/>{play&&<><DebugKey label="ScoreKey" value={play.score_key}/><DebugKey label="VariantKey" value={play.variant_key}/><div>LibraryID: {play.library_id??"—"}</div><div>Status: {play.status}</div><div>Reason: {play.reason??"—"}</div><div>Selected sides: {play.selected_sides.join(", ")||"—"}</div><div>Raw Dan: {fmt(play.raw_dan)}</div><details><summary>Dan audit</summary><pre>{JSON.stringify(play.dan_audit,null,2)}</pre></details></>}{chart&&<div>LibraryID: {chart.chart_id}</div>}</details>}
   {tab==="scores"&&<History key={id??"unknown"} id={id} onSelect={onSelect}/>}
  </div>
 </section></div>
}
