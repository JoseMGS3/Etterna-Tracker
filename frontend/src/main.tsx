import React, {useEffect,useState} from "react";
import {createRoot} from "react-dom/client";
import {getProfile,getPlays,getScore,skills} from "./api";
import type {Profile,Play,Page,Tab,Sort,Skill,Side} from "./api";
import "./styles.css";

const tabs: Array<[Tab,string]>=[["tracked","Tracked"],["top","Top plays"],["rated","Rated plays"],["dan","Dan plays"],["unrated","Unrated"]];
const sorts: Record<Tab,Sort[]>={tracked:["date","msd","dan","wife"],top:["ssr","dan"],rated:["date","ssr"],dan:["date","dan"],unrated:["date"]};
const sortLabels:Record<Sort,string>={date:"Date",msd:"MSD",dan:"Contributed Dan",wife:"Wife accuracy",ssr:"SSR"};
const colors=["#8f6bd8","#6f87d8","#b06bc0","#ad6b5d","#c66f84","#c59a5c","#83a86f"];
const fmt=(n:number|null|undefined,d=2)=>n==null?"—":n.toFixed(d);
const acc=(n:number|null|undefined)=>n==null?"—":(n*100).toFixed(2)+"%";
const errorText=(e:unknown)=>e instanceof Error?e.message:String(e);
const count=(n:number)=>n.toLocaleString("en-US");

function RatingPanel({profile,selectSkill,selectSide}:{profile:Profile;selectSkill:(s:Skill)=>void;selectSide:(s:Side)=>void}) {
  const axes=skills.slice(1);
  const vals=axes.map(s=>profile.ratings[s]);
  const best=axes.reduce<Skill|null>((a,s)=>profile.ratings[s]!=null&&(a==null||profile.ratings[s]!>profile.ratings[a]!)?s:a,null);
  const max=Math.max(10,Math.ceil(Math.max(0,...vals.map(x=>x??0))/10)*10);
  const coords=(i:number,v:number)=>{const a=-Math.PI/2+i*2*Math.PI/7;return [100+66*v*Math.cos(a),94+66*v*Math.sin(a)]};
  const poly=(v:number[])=>v.map((x,i)=>coords(i,x).join(",")).join(" ");
  return <section className="panel insights"><h2><i/>Skill rating</h2>
    <div className="rating-head"><div><small>Overall rating</small><strong>{fmt(profile.ratings.Overall)}</strong></div><div><small>Best skillset</small><strong className="best">{best??"—"}</strong></div></div>
    <div className="dan-grid">{(["rc","ln"] as Side[]).map(side=>{const d=profile.final_ratings[side==="rc"?"rice":"ln"];return <button key={side} className="dan-card" onClick={()=>selectSide(side)} title="Open Dan plays"><small>{side==="rc"?"Regular Dan":"LN Dan"}</small><b>{d?.final_label??"—"}</b><span>{fmt(d?.final_raw)}</span></button>})}</div>
    <svg className="radar" viewBox="0 0 200 190" role="img" aria-label="Saved player skill ratings">
      {[.25,.5,.75,1].map(v=><polygon key={v} points={poly(axes.map(()=>v))} className="ring"/>)}
      {axes.map((s,i)=><line key={s} x1="100" y1="94" x2={coords(i,1)[0]} y2={coords(i,1)[1]} className="ring"/>)}
      {vals.every(x=>x!=null)&&<polygon points={poly(vals.map(x=>Math.max(0,x!)/max))} className="radar-value"/>}
      {axes.map((s,i)=>{const [x,y]=coords(i,1.24);return <text key={s} x={x} y={y} dominantBaseline="middle" textAnchor="middle" fill={colors[i]} fontSize="9">{["ST","JS","HS","STA","JSK","CJ","TECH"][i]}</text>})}
    </svg>
    {axes.map((s,i)=><button className="skill-row" key={s} onClick={()=>selectSkill(s)}><span className="dot" style={{background:colors[i]}}/><span>{s}</span><b style={{color:colors[i]}}>{fmt(profile.ratings[s])}</b></button>)}
    <p className="muted foot">Saved Etterna player ratings. Dan values from the last validated publication.</p>
  </section>
}

function ScoreRow({play,tab,skill,side,onOpen}:{play:Play;tab:Tab;skill:Skill;side:Side;onOpen:()=>void}) {
  const ssr=tab==="rated"?play.ssrs[skill]:play.ssr;
  const dan=tab==="dan"?play[side]:play.dan;
  return <button className="score-row" onClick={onOpen}><div className="chart-icon" aria-hidden="true">♪</div><div className="song-info"><b title={play.title}>{play.title}</b><span>{[play.artist,play.charter&&"by "+play.charter,play.difficulty].filter(Boolean).join(" · ")||play.pack||play.chart_key}</span><small>{play.date_time??"Unknown date"} · {fmt(play.rate)}x · {play.status.replaceAll("_"," ")}</small></div><div className="score-metrics"><strong>{acc(play.wife)}</strong><span>MSD {fmt(play.msd)} · SSR {fmt(ssr)}</span><span className="accent">Dan {fmt(dan)}</span></div></button>
}

function App(){
  const [profile,setProfile]=useState<Profile|null>(null),[profileError,setProfileError]=useState("");
  const [revision,setRevision]=useState(0);
  const [tab,setTab]=useState<Tab>("tracked"),[sort,setSort]=useState<Sort>("date"),[direction,setDirection]=useState<"asc"|"desc">("desc"),[skill,setSkill]=useState<Skill>("Overall"),[side,setSide]=useState<Side>("rc");
  const [query,setQuery]=useState(""),[offset,setOffset]=useState(0),[page,setPage]=useState<Page|null>(null),[loading,setLoading]=useState(true),[error,setError]=useState("");
  const [detail,setDetail]=useState<Play|null>(null),[detailError,setDetailError]=useState("");
  useEffect(()=>{let active=true;setProfileError("");getProfile().then(x=>{if(active)setProfile(x)},e=>{if(active)setProfileError(errorText(e))});return()=>{active=false}},[revision]);
  useEffect(()=>{let active=true;setLoading(true);setError("");setPage(null);const id=window.setTimeout(()=>{getPlays({tab,sort,direction,skill,side,query,limit:30,offset}).then(x=>{if(active)setPage(x)},e=>{if(active)setError(errorText(e))}).finally(()=>{if(active)setLoading(false)})},query?180:0);return()=>{active=false;clearTimeout(id)}},[tab,sort,direction,skill,side,query,offset,revision]);
  function changeTab(next:Tab){setTab(next);setSort(sorts[next][0]);setDirection("desc");setQuery("");setOffset(0)}
  function selectSkill(s:Skill){changeTab("rated");setSkill(s);setSort("ssr")}
  function selectSide(s:Side){changeTab("dan");setSide(s);setSort("dan")}
  async function openScore(p:Play){setDetailError("");setDetail(p);try{const next=await getScore(p.score_key);setDetail(old=>old?.score_key===p.score_key?next:old)}catch(e){setDetailError(errorText(e))}}
  return <><header className="nav"><div className="brand"><span className="logo">▥</span>Etterna-Tracker</div><span className="nav-active">my stats</span><span className="nav-future">charts · progression · clears</span><button onClick={()=>setRevision(x=>x+1)} title="Reload published local data">↻ Reload</button></header>
    <main><h1>my stats</h1>
    {profileError?<section className="panel error">{profileError}<p>Prepare the local profile first, then reload.</p></section>:!profile?<section className="panel">Loading local profile…</section>:<section className="profile"><div className="avatar">▥</div><div className="profile-name"><h2>{profile.name}</h2><small>Etterna · 4K · local profile</small></div><div className="header-stat"><b>{count(profile.plays)}</b><small>plays</small></div><div className="header-stat"><b>{count(profile.active_days)}</b><small>active days</small></div><div className="header-stat"><b>{count(profile.selected_scores)}</b><small>Dan clears</small></div></section>}
    <div className="layout"><section className="feed"><div className="tabs" role="tablist" aria-label="Plays">{tabs.map(([id,label])=><button key={id} role="tab" aria-selected={tab===id} className={tab===id?"active":""} onClick={()=>changeTab(id)}>{label}</button>)}</div>
    <div className="controls">
      {tab!=="top"&&<input aria-label="Search plays" value={query} maxLength={300} onChange={e=>{setQuery(e.target.value);setOffset(0)}} placeholder="Search map, charter or artist…"/>}
      {tab==="rated"&&<select aria-label="Skillset" value={skill} onChange={e=>{setSkill(e.target.value as Skill);setOffset(0)}}>{skills.map(s=><option key={s}>{s}</option>)}</select>}
      {tab==="dan"&&<select aria-label="Dan family" value={side} onChange={e=>{setSide(e.target.value as Side);setOffset(0)}}><option value="rc">Regular (Rice)</option><option value="ln">LN</option></select>}
      <select aria-label="Sort by" value={sort} onChange={e=>{setSort(e.target.value as Sort);setOffset(0)}}>{sorts[tab].map(s=><option key={s} value={s}>{sortLabels[s]}</option>)}</select>
      <button aria-label="Reverse sort order" onClick={()=>{setDirection(x=>x==="asc"?"desc":"asc");setOffset(0)}}>{direction==="desc"?"↓":"↑"}</button>
    </div>
    <div className="muted results" aria-live="polite">{loading?"Loading…":error?error:page?count(page.total)+" plays":""}</div>
    {!loading&&!error&&page?.items.length===0&&<section className="panel muted">No matching plays.</section>}
    <div className="score-list">{page?.items.map(play=><ScoreRow key={play.score_key} play={play} tab={tab} skill={skill} side={side} onOpen={()=>void openScore(play)}/>)}</div>
    {page&&<div className="pagination"><button disabled={offset===0} onClick={()=>setOffset(x=>Math.max(0,x-page.limit))}>‹ Previous</button><span>{Math.floor(offset/page.limit)+1} / {Math.max(1,Math.ceil(page.total/page.limit))}</span><button disabled={offset+page.limit>=page.total} onClick={()=>setOffset(x=>x+page.limit)}>Next ›</button></div>}
    </section><aside>{profile&&<RatingPanel profile={profile} selectSkill={selectSkill} selectSide={selectSide}/>}<section className="panel muted foot">More My Stats insight cards will be added in Phase 6F.</section></aside></div>
    <footer>Local data · Last published {profile?.published_at??"—"} · Freshness not revalidated · {profile?count(profile.metadata_coverage)+" plays with native MSD metadata":""}</footer></main>
    {detail&&<div className="modal-shade" onClick={()=>setDetail(null)}><section className="modal panel" role="dialog" aria-modal="true" aria-label="Play details" onClick={e=>e.stopPropagation()}><button className="close" onClick={()=>setDetail(null)}>Close ×</button><h2>{detail.title}</h2><p>{detail.artist??"Unknown artist"} · {detail.charter??"Unknown charter"}</p><p>{detail.status} · {detail.reason??""}</p><dl>{Object.entries({"Rate":fmt(detail.rate)+"x","MSD":fmt(detail.msd),"SSR":fmt(detail.ssr),"Wife":acc(detail.wife),"V1":fmt(detail.accuracy_v1)+"%","V2":fmt(detail.accuracy_v2)+"%","OD":fmt(detail.od),"Chart Dan":fmt(detail.raw_dan),"Regular contribution":fmt(detail.rc),"LN contribution":fmt(detail.ln),"Selected sides":detail.selected_sides.join(", ")||"None","ChartKey":detail.chart_key,"VariantKey":detail.variant_key??"Unavailable","Modifiers":detail.modifiers??"Unavailable"}).map(([k,v])=><React.Fragment key={k}><dt>{k}</dt><dd>{v}</dd></React.Fragment>)}</dl>{detailError&&<p className="error">{detailError}</p>}</section></div>}
  </>
}
createRoot(document.getElementById("root")!).render(<App/>);
