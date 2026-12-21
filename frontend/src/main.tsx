import {LocaleProvider,LanguagePicker,useLocale} from "./locale";
import React, {useEffect,useState} from "react";
import {createRoot} from "react-dom/client";
import {getProfile,getPlays,getScore,skills,runtimeStatus,updateProfile,setQueryPublication,invalidateQueries,nativeRatingShadow,nativeRatingVerified} from "./api";
import type {RuntimeStatus,NativeRatingShadow} from "./api";
import {FirstRun} from "./first-run";
import {SettingsPage,UpdateStrip} from "./settings";
import type {Profile,Play,Page,Tab,Sort,Skill,Side,Chart,SimulationStatus} from "./api";
import {ChartArt,ArtPreferences} from "./chart-art";
import {ChartDetail} from "./chart-detail";
import type {DetailContext,DetailTab} from "./chart-detail";
import {ChartLibrary} from "./chart-library";
import {RecommendedPage} from "./recommended";
import {Sessions} from "./sessions";
import {RegularRating} from "./regular-rating";
import {DebugBridge,useDebugEnabled} from "./debug-console";
import {debugLog,scoreDebug,playerUnratedReason} from "./debug-log";
import {perfStart,afterFrame} from "./ui-perf";
import {ProgressionPage} from "./progression";
import {ClearsPage} from "./clears";
import {DanBadge,msdColor,danColors,RateBadge} from "./presentation";
import {InsightCards} from "./insights";
import {sorts,playFilters,readFilters,writeFilters,PLAY_KEY} from "./list-filters";
import type {PlayFilters} from "./list-filters";
import "./styles.css";

const tabs: Array<[Tab,string]>=[["tracked","Tracked"],["top","Top plays"],["rated","Rated plays"],["dan","Dan plays"],["unrated","Unrated"]];
const simulationStatuses: [SimulationStatus,string][]=[["all","All simulation statuses"],["simulated","Simulated"],["diagnostic_simulated","Diagnostic simulated"],["pending","Pending"],["diagnostic_pending","Diagnostic pending"],["invalid","Invalid"],["failed","Failed"],["unavailable_chart","Chart unavailable"],["simulated_ambiguous_variant","Ambiguous source"]];
const sortLabels:Record<Sort,string>={date:"Date",msd:"MSD",dan:"Contributed Dan",wife:"Wife accuracy (J4)",ssr:"SSR"};
const colors=["#8f6bd8","#6f87d8","#b06bc0","#ad6b5d","#c66f84","#c59a5c","#83a86f"];
const fmt=(n:number|null|undefined,d=2)=>n==null?"—":n.toFixed(d);
const acc=(n:number|null|undefined)=>n==null?"—":(n*100).toFixed(2)+"%";
const errorText=(e:unknown)=>e instanceof Error?e.message:String(e);
const count=(n:number)=>n.toLocaleString("en-US");

function RatingPanel({profile,selectSkill,selectSide,experimental}:{experimental:boolean;profile:Profile;selectSkill:(s:Skill)=>void;selectSide:(s:Side)=>void}) {
  const [mode,setMode]=useState<"saved"|"native"|"verified">("saved"),[shadow,setShadow]=useState<NativeRatingShadow|null>(null),[checking,setChecking]=useState(false),[shadowError,setShadowError]=useState("");
  const identity=profile.profile_sha256;
  const checkSequence=React.useRef(0);
  useEffect(()=>{checkSequence.current++;setChecking(false);setShadow(null);setShadowError("");setMode("saved")},[identity,profile.published_at,experimental]);
  async function checkNative(next:"native"|"verified"){const seq=++checkSequence.current;setChecking(true);setShadow(null);setShadowError("");try{const result=await (next==="verified"?nativeRatingVerified():nativeRatingShadow());if(seq===checkSequence.current)setShadow(result)}catch(e){if(seq===checkSequence.current)setShadowError(String(e))}finally{if(seq===checkSequence.current)setChecking(false)}}
  const trusted=experimental&&mode!=="saved"&&Boolean(identity&&shadow?.passed&&shadow.baseline?.profile_sha256===identity&&(mode!=="verified"||shadow.verified_display&&shadow.live_pb_identity_proven));
  const shown=trusted&&shadow?.baseline?shadow.baseline.reconstructed:profile.ratings;
  const axes=skills.slice(1).map((s,i)=>({s,color:colors[i],value:shown[s]})).sort((a,b)=>(b.value??-1)-(a.value??-1));
  const best=axes[0]?.value!=null?axes[0].s:null;
  const max=Math.max(1,...axes.map(x=>x.value??0));
  return <section className="panel insights"><h2><i/>Skill rating</h2>{experimental&&<><label>Rating source <select aria-label="Rating source" value={mode} onChange={e=>{const next=e.target.value as "saved"|"native"|"verified";checkSequence.current++;setChecking(false);setShadowError("");setMode(next);setShadow(null);if(next!=="saved")void checkNative(next)}}><option value="saved">Saved Etterna (default)</option><option value="native">Native 527 reconstruction (preview)</option><option value="verified">Native 527 · live-verified publication</option></select></label>{mode!=="saved"&&<><button type="button" disabled={checking} onClick={()=>void checkNative(mode)}>{checking?"Validating…":"Revalidate native rating"}</button><p className="muted foot">{trusted?(mode==="verified"?"Live-verified reconstructed rating for this publication.":"Validated reconstructed rating for this publication."):"Showing saved rating until native reconstruction passes."} {shadowError||shadow?.reason||""}</p></>}</>}
    <div className="rating-head"><div><small>Overall rating</small><strong>{fmt(shown.Overall)}</strong></div><div><small>Best skillset</small><strong className="best">{best??"—"}</strong></div></div>
    <div className="dan-grid">{(["rc","ln"] as Side[]).map(side=>{const d=profile.final_ratings[side==="rc"?"rice":"ln"];return <button key={side} className="dan-card" onClick={()=>selectSide(side)} title={side==="rc"?"Open Regular Dan rating details":"Open LN Dan plays"}><small>{side==="rc"?"Regular Dan":"LN Dan"}</small><DanBadge label={d?.final_label} side={side}/><span>{fmt(d?.final_raw)}</span></button>})}</div>
    <div className="skill-bars">{axes.map(({s,color,value})=><button className="skill-bar-row" key={s} onClick={()=>selectSkill(s)} title={s+" — "+fmt(value)}><span>{s}</span><span className="skill-track"><span style={{width:(value==null?0:Math.max(0,Math.min(100,value/max*100)))+"%",background:color}}/></span><b>{fmt(value)}</b></button>)}</div>
    <p className="muted foot">{trusted?"Native 527 reconstructed rating preview; published rating unchanged.":"Saved Etterna player ratings."} Dan values from the last validated publication.</p>
  </section>
}

function ScoreRow({play,tab,skill,side,sort,onOpen}:{play:Play;tab:Tab;skill:Skill;side:Side;sort:Sort;onOpen:()=>void}) {
  const debug=useDebugEnabled();
  const ssr=tab==="rated"?play.ssrs[skill]:play.ssr;
  const danSide:Side=tab==="dan"?side:(play.ln!=null&&(play.rc==null||play.ln>play.rc)?"ln":"rc");
  const dan=play[danSide],label=play.dan_labels?.[danSide];
  const main=sort==="msd"||sort==="dan"||sort==="ssr"?sort:"wife";
  const wife=<span className="wife-value">{play.wife_grade&&<b className="grade">{play.wife_grade}</b>} {acc(play.wife)} <small>J4</small></span>;
  const metrics={wife,msd:<span style={{color:msdColor(play.msd)}}>MSD {fmt(play.msd)}</span>,ssr:<span style={{color:msdColor(ssr)}}>SSR {fmt(ssr)}</span>,dan:<span className="dan-value">{label&&<DanBadge label={label} side={danSide}/>} Dan {fmt(dan)}</span>};
  const tiles=side==="ln"?["ln"]:(play.dan_tiles??[]);
  return <button className="score-row" onClick={onOpen}>
    <ChartArt id={play.art_id??play.library_id} size="small" className="chart-icon"/>
    <div className="song-info"><b title={play.title}>{play.title}</b>
      <span>{[play.artist,play.charter&&"by "+play.charter,play.difficulty].filter(Boolean).join(" · ")||play.pack||(debug?play.chart_key:"Unknown chart")}</span>
      <small>{play.date_time??"Unknown date"} · <RateBadge rate={play.rate}/>{(debug||((tab==="tracked"||tab==="unrated")&&play.status!=="simulated"))&&<> · {simulationStatuses.find(([id])=>id===play.status)?.[1]??play.status.replaceAll("_"," ")}</>}</small>
      {tab==="dan"&&<div className="dan-tags">{tiles.length?tiles.map(t=><span key={t} style={{color:danColors[t]??"inherit"}}>{t.toUpperCase()}</span>):<span>Skillset unavailable</span>}</div>}
      {tab==="unrated"&&<div className="unrated-reason" title={debug?(play.unrated_reasons??[]).join(" · "):undefined}>{debug?(play.unrated_reasons?.length?play.unrated_reasons:[play.reason??play.status]).join(" · "):playerUnratedReason(play.unrated_reasons)}</div>}
    </div>
    <div className="score-metrics"><div className={"primary-metric metric-"+main}>{metrics[main]}</div>
      <div className="secondary-metrics">{(["wife","msd","ssr","dan"] as const).filter(k=>k!==main).map(k=><div key={k}>{metrics[k]}</div>)}</div>
    </div>
  </button>
}

function App(){
  const {t}=useLocale();
  const pollingBusy=React.useRef(true);
  const [profile,setProfile]=useState<Profile|null>(null),[profileError,setProfileError]=useState("");
  const [revision,setRevision]=useState(0);
  const [runtime,setRuntime]=useState<RuntimeStatus|null>(null),[runtimeError,setRuntimeError]=useState("");
  const publication=React.useRef<string|null>(null),pollSequence=React.useRef(0);
  async function pollRuntime(){
    const sequence=++pollSequence.current;
    try{
      const x=await runtimeStatus();if(sequence!==pollSequence.current)return;
      pollingBusy.current=x.busy;
      const stamp=x.published?JSON.stringify([x.published.published_at,x.published.profile_sha256,x.published.native_profile]):null;
      setQueryPublication(x.busy?null:stamp);
      if(publication.current!==stamp){publication.current=stamp;setRevision(n=>n+1)}
      setRuntime(old=>{
        const comparable=(v:RuntimeStatus|null)=>v?JSON.stringify({...v,monitor:v.monitor?{...v.monitor,checked_at:undefined}:undefined}):"";
        return comparable(old)===comparable(x)?old:x
      });setRuntimeError("")
    }catch(e){if(sequence===pollSequence.current){pollingBusy.current=true;invalidateQueries();setRuntimeError(errorText(e))}}
  }
  useEffect(()=>{let active=true;let timer:number|undefined;
    async function poll(){if(!active)return;await pollRuntime();if(active)timer=window.setTimeout(()=>void poll(),pollingBusy.current?2000:5000)}
    void poll();return()=>{active=false;window.clearTimeout(timer);pollSequence.current++}
  },[]);
  async function reload(){try{const result=await updateProfile();await pollRuntime();if(!result.accepted)setRuntimeError(result.reason??"Update unavailable")}catch(e){setRuntimeError(errorText(e))}}
  const [tab,setTab]=useState<Tab>("tracked"),[filters,setFilters]=useState(()=>playFilters(readFilters(PLAY_KEY)));
  const {sort,direction,skill,side,query}=filters[tab];
  const [simulationStatus,setSimulationStatus]=useState<SimulationStatus>("all");
  const statusFilter=tab==="tracked"||tab==="unrated"?simulationStatus:"all";
  const [offset,setOffset]=useState(0),[page,setPage]=useState<Page|null>(null),[loading,setLoading]=useState(true),[error,setError]=useState("");
  useEffect(()=>writeFilters(PLAY_KEY,filters),[filters]);
  function updateFilter(patch:Partial<PlayFilters>,target:Tab=tab){
    setFilters(old=>({...old,[target]:{...old[target],...patch}}));setOffset(0);
  }
  const [detail,setDetail]=useState<Play|null>(null),[detailError,setDetailError]=useState("");
  const [regularOpen,setRegularOpen]=useState(false);
  const [detailTab,setDetailTab]=useState<DetailTab|undefined>(undefined);
  const [detailHistory,setDetailHistory]=useState<{play:Play|null;chart:Chart|null}[]>([]);
  const detailRequest=React.useRef(0);
  const [screen,setScreen]=useState<"stats"|"charts"|"recommended"|"sessions"|"progression"|"clears"|"settings">("stats"),[chart,setChart]=useState<Chart|null>(null),[detailContext,setDetailContext]=useState<DetailContext>({tab:"tracked",skill:"Overall",side:"rc"});
  useEffect(()=>{if(!publication.current)return;let active=true;setProfileError("");getProfile().then(x=>{if(active){if(x.ui_revision!==7){setProfileError("Desktop data needs preparation. Use Settings and Reload.");setProfile(null)}else setProfile(x)}},e=>{if(active)setProfileError(errorText(e))});return()=>{active=false}},[revision]);
  useEffect(()=>{if(screen!=="stats"||!publication.current)return;const started=perfStart();let cancelFrame=()=>{};let active=true;setLoading(true);setError("");setPage(null);const id=window.setTimeout(()=>{getPlays({tab,sort,direction,skill,side,query,status:statusFilter,limit:30,offset}).then(x=>{if(active){setPage(x);cancelFrame=afterFrame("Score list ready",started,{tab,items:x.items.length,offset})}},e=>{if(active)setError(errorText(e))}).finally(()=>{if(active)setLoading(false)})},query?180:0);return()=>{active=false;clearTimeout(id);cancelFrame()}},[screen,tab,sort,direction,skill,side,query,statusFilter,offset,revision]);
  function changeTab(next:Tab){setTab(next);setOffset(0)}
  function selectSkill(s:Skill){changeTab("rated");updateFilter({skill:s,sort:"ssr"},"rated")}
  function browseSide(s:Side){changeTab("dan");updateFilter({side:s,sort:"dan"},"dan")}
  function selectSide(s:Side){if(s==="rc")setRegularOpen(true);else browseSide(s)}
  async function openScore(p:Play,context:DetailContext={tab,skill,side},fromHistory=false){
    const request=++detailRequest.current;
    if(!fromHistory)setDetailHistory([]);
    setDetailTab(undefined);setChart(null);setDetailContext(context);setDetailError("");setDetail(p);
    debugLog("Selected score",{context,score:scoreDebug(p)});
    try{const next=await getScore(p.score_key);if(request===detailRequest.current)setDetail(old=>old?.score_key===p.score_key?next:old)}
    catch(e){if(request===detailRequest.current)setDetailError(errorText(e))}
  }
  function openChart(c:Chart){debugLog("Selected chart",{chart_key:c.chart_key,chart_id:c.chart_id,title:c.title,difficulty:c.difficulty,dominant:c.dominant,msd:c.msd});++detailRequest.current;setDetailHistory([]);setDetailTab(undefined);setDetail(null);setDetailError("");setChart(c);setDetailContext({tab:"tracked",skill:"Overall",side:"rc"})}
  function closeDetails(){
    debugLog("Close details",{});++detailRequest.current;setDetail(null);setChart(null);setDetailError("");setDetailHistory([]);setDetailTab(undefined);setRegularOpen(false);
  }
  function backDetails(){
    debugLog("Back to previous menu",{});++detailRequest.current;setDetailError("");
    const previous=detailHistory[detailHistory.length-1];
    if(previous){setDetailHistory(old=>old.slice(0,-1));setDetail(previous.play);setChart(previous.chart);setDetailTab("scores")}
    else{setDetail(null);setChart(null);setDetailTab(undefined)}
  }
  function selectHistoryScore(p:Play){
    setDetailHistory(old=>[...old,{play:detail,chart}]);void openScore(p,detailContext,true)
  }
  useEffect(()=>{debugLog("Navigation",{screen,tab,sort,direction,skill,side})},[screen,tab,sort,direction,skill,side]);
  const artPrefs=React.useMemo(()=>({small:runtime?.preferences.thumbnails??true,large:runtime?.preferences.backgrounds??true,revision}),[runtime?.preferences.thumbnails,runtime?.preferences.backgrounds,revision]);
  if(runtime&&!runtime.published&&screen!=="settings"){
    return <FirstRun status={runtime} error={runtimeError} refresh={pollRuntime} settings={()=>setScreen("settings")}/>;
  }
  return <>{runtime?.experimental&&<DebugBridge/>}<header className="nav"><div className="brand"><span className="logo">▥</span>Etterna-Tracker</div><button className={screen==="stats"?"nav-active nav-link":"nav-link"} onClick={()=>setScreen("stats")}>{t("My stats","Mis estadísticas")}</button><button className={screen==="charts"?"nav-active nav-link":"nav-link"} onClick={()=>setScreen("charts")}>{t("Charts","Charts")}</button>{runtime?.experimental&&<><button className={screen==="recommended"?"nav-active nav-link":"nav-link"} onClick={()=>setScreen("recommended")}>{t("Recommended","Recomendaciones")}</button><button className={screen==="sessions"?"nav-active nav-link":"nav-link"} onClick={()=>setScreen("sessions")}>{t("Sessions","Sesiones")}</button></>}<button className={screen==="progression"?"nav-active nav-link":"nav-link"} onClick={()=>setScreen("progression")}>{t("Progression","Progresión")}</button><button className={screen==="clears"?"nav-active nav-link":"nav-link"} onClick={()=>setScreen("clears")}>{t("Clears","Clears")}</button><button className={screen==="settings"?"nav-active nav-link":"nav-link"} onClick={()=>setScreen("settings")} aria-label={t("Settings","Configuración")}>⚙</button><button disabled={runtime?.busy} onClick={()=>void reload()} title={t("Check and update local profile","Comprobar y actualizar el perfil local")}>{runtime?.busy?t("Updating…","Actualizando…"):t("↻ Reload","↻ Actualizar")}</button><LanguagePicker/></header>{runtime&&!runtime.published&&<button onClick={()=>setScreen("stats")}>{t("Back to setup","Volver a la configuración")}</button>}<UpdateStrip status={runtime} error={runtimeError}/>
    <ArtPreferences.Provider value={artPrefs}><main>{runtime?.experimental&&screen==="recommended"?<RecommendedPage onOpen={openChart} revision={revision}/>:runtime?.experimental&&screen==="sessions"?<Sessions/>:screen==="settings"?<SettingsPage status={runtime} onSaved={()=>void pollRuntime()}/>:screen==="clears"?<ClearsPage revision={revision} onOpen={p=>void openScore(p,{tab:"tracked",skill:"Overall",side:"rc"})}/>:screen==="progression"?<ProgressionPage revision={revision} onOpen={p=>void openScore(p,{tab:"tracked",skill:"Overall",side:"rc"})}/>:screen==="charts"?<ChartLibrary onOpen={openChart} revision={revision} experimental={runtime?.experimental===true}/>:<><h1>{t("My stats","Mis estadísticas")}</h1>
    {profileError?<section className="panel error">{profileError}<p>Configure your installation in Settings, then Reload.</p></section>:!profile?<section className="panel">Loading local profile…</section>:<section className="profile"><div className="avatar">{profile.avatar?<img src={profile.avatar} alt="Etterna profile avatar"/>:"▥"}</div><div className="profile-name"><h2>{profile.name}</h2><small>Etterna · 4K · local profile</small></div><div className="header-stat"><b>{count(profile.plays)}</b><small>plays</small></div><div className="header-stat"><b>{count(profile.active_days)}</b><small>active days</small></div><div className="header-stat"><b>{count(profile.selected_scores)}</b><small>Dan clears</small></div><div className="profile-footer"><div className="header-stat" title={profile.best_day??"No dated plays"}><b>{count(profile.best_day_plays??0)}</b><small>Best day · {profile.best_day??"—"}</small></div><div className="header-stat" title={[profile.streak_start,profile.streak_end].filter(Boolean).join(" – ")}><b>{count(profile.longest_streak??0)}d</b><small>Longest streak</small></div></div></section>}
    <div className="layout"><section className="feed"><div className="tabs" role="tablist" aria-label="Plays">{tabs.map(([id,label])=><button key={id} role="tab" aria-selected={tab===id} className={tab===id?"active":""} onClick={()=>changeTab(id)}>{label}</button>)}</div>
    <div className="controls">
      {tab!=="top"&&<input aria-label="Search plays" value={query} maxLength={300} onChange={e=>{updateFilter({query:e.target.value})}} placeholder="Search chart, charter or artist…"/>}
      {(tab==="tracked"||tab==="unrated")&&<select aria-label="Simulation status" value={simulationStatus} onChange={e=>{setSimulationStatus(e.target.value as SimulationStatus);setOffset(0)}}>{simulationStatuses.map(([id,label])=><option key={id} value={id}>{label}</option>)}</select>}
      {tab==="rated"&&<select aria-label="Skillset" value={skill} onChange={e=>{updateFilter({skill:e.target.value as Skill})}}>{skills.map(s=><option key={s}>{s}</option>)}</select>}
      {tab==="dan"&&<select aria-label="Dan family" value={side} onChange={e=>{updateFilter({side:e.target.value as Side})}}><option value="rc">Regular (Rice)</option><option value="ln">LN</option></select>}
      <select aria-label="Sort by" value={sort} onChange={e=>{updateFilter({sort:e.target.value as Sort})}}>{sorts[tab].map(s=><option key={s} value={s}>{sortLabels[s]}</option>)}</select>
      <button aria-label="Reverse sort order" onClick={()=>{updateFilter({direction:direction==="asc"?"desc":"asc"})}}>{direction==="desc"?"↓":"↑"}</button>
    </div>
    <div className="muted results" aria-live="polite">{loading?"Loading…":error?error:page?count(page.total)+" plays":""}</div>
    {!loading&&!error&&page?.items.length===0&&<section className="panel muted">No matching plays.</section>}
    {(tab==="top"||tab==="rated"||tab==="dan")&&<small className="muted">{tab==="rated"?`Best ${skill} SSR`:tab==="dan"?`Best ${side==="rc"?"Regular":"LN"} contributed Dan`:sort==="dan"?"Best contributed Dan":"Best Overall SSR"} per chart and rate.</small>}
    <div className="score-list">{page?.items.map(play=><ScoreRow key={play.score_key} play={play} tab={tab} skill={skill} side={side} sort={sort} onOpen={()=>void openScore(play)}/>)}</div>
    {page&&<div className="pagination"><button disabled={offset===0} onClick={()=>setOffset(x=>Math.max(0,x-page.limit))}>‹ Previous</button><span>{Math.floor(offset/page.limit)+1} / {Math.max(1,Math.ceil(page.total/page.limit))}</span><button disabled={offset+page.limit>=page.total} onClick={()=>setOffset(x=>x+page.limit)}>Next ›</button></div>}
    </section><aside>{profile&&<RatingPanel experimental={Boolean(runtime?.experimental)} profile={profile} selectSkill={selectSkill} selectSide={selectSide}/>}{profile?.insights&&<InsightCards data={profile.insights} total={profile.plays}/>}</aside></div>
    <footer>{profile&&<span title={`Last published local snapshot. ${count(profile.metadata_coverage)} of ${count(profile.plays)} plays have native MSD metadata.`}>Last updated {new Date(profile.published_at).toLocaleString()} · Local snapshot</span>}</footer></>}</main>
    {regularOpen&&<RegularRating active={!detail&&!chart} revision={revision} onClose={()=>setRegularOpen(false)} onBrowse={()=>{setRegularOpen(false);browseSide("rc")}} onOpen={p=>void openScore(p,{tab:"dan",skill:"Overall",side:"rc"})}/>}
    {(detail||chart)&&<ChartDetail key={detailContext.tab+":"+(detail?.score_key??chart?.chart_id)+":"+detailHistory.length} initialTab={detailTab} play={detail} chart={chart} context={detailContext} player={profile?.name} error={detailError} onClose={closeDetails} onBack={backDetails} onSelect={selectHistoryScore}/> }</ArtPreferences.Provider>
  </>
}
createRoot(document.getElementById("root")!).render(<LocaleProvider><App/></LocaleProvider>);
