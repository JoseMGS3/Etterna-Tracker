import {useEffect,useLayoutEffect,useRef,useState} from "react";
import {getRegularRating,getScore} from "./api";
import type {RegularSkill,RegularRatingDetails,Play,Rating} from "./api";
import {DanBadge,danColors,RateBadge} from "./presentation";
import {ChartArt} from "./chart-art";
const fmt=(n:number|null|undefined)=>n==null?"—":n.toFixed(2);
const names:Record<RegularSkill,string>={jack:"Jack",tech:"Tech",speed:"Speed",stamina:"Stamina"};
const floor=(r:Rating|null|undefined)=>r?.final_raw!=null&&r?.verified_clear_raw!=null&&(r.calculated_raw==null||r.verified_clear_raw>r.calculated_raw);
export function RegularRating({active,revision,onClose,onOpen,onBrowse}:{active:boolean;revision:number;onClose:()=>void;onOpen:(p:Play)=>void;onBrowse:()=>void}){
 const [skill,setSkill]=useState<RegularSkill|null>(null),[data,setData]=useState<RegularRatingDetails|null>(null),[error,setError]=useState(""),[loading,setLoading]=useState(true);
 const dialog=useRef<HTMLDialogElement>(null),scroll=useRef(0),floorRequest=useRef(0);
 // Close the native top-layer dialog while a child detail is open, but keep
 // this component and its loaded contribution list mounted.
 useLayoutEffect(()=>{
  const el=dialog.current;if(!el)return;
  if(active){
   if(!el.open)el.showModal();
   el.scrollTop=scroll.current;
   return()=>{scroll.current=el.scrollTop;el.close();++floorRequest.current};
  }
  if(el.open)el.close();
 },[active]);
 useLayoutEffect(()=>{if(active&&data)if(dialog.current)dialog.current.scrollTop=scroll.current},[active,data]);
 useEffect(()=>{let active=true;setLoading(true);setError("");setData(null);getRegularRating(skill).then(x=>{if(active)setData(x)},e=>{if(active)setError(String(e))}).finally(()=>{if(active)setLoading(false)});return()=>{active=false}},[skill,revision]);
 const selected=data?.skills.find(x=>x.skill===skill),r=selected?.rating;
 async function openFloor(key:string){const request=++floorRequest.current;try{const p=await getScore(key);if(request===floorRequest.current)onOpen(p)}catch(e){if(request===floorRequest.current)setError(String(e))}}
 return <dialog ref={dialog} className="panel regular-rating-dialog" aria-label="4K Regular Dan rating" onCancel={e=>{e.preventDefault();onClose()}} onClick={e=>{if(e.target===e.currentTarget){const b=e.currentTarget.getBoundingClientRect();if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom)onClose()}}}>
 <div className="regular-rating-top"><small>4K Regular Dan</small><button type="button" onClick={onClose} aria-label="Close Regular Dan rating">×</button></div>
 {error&&<p className="error" role="alert">{error}</p>}{loading&&<p className="muted">Loading rating…</p>}
 {data&&<><div className="regular-rating-head"><DanBadge label={data.rating?.final_label} side="rc"/><div><h2>{data.name??"Player"} · <span>{data.rating?.final_label??"Unrated"} Dan</span></h2><p>Exact estimate: <b>{fmt(data.rating?.final_raw)}</b>{floor(data.rating)&&<> · Calculated: {fmt(data.rating?.calculated_raw)} · Accredited floor</>}</p><small className="muted">{data.headline_method==="skillset_mean"?"Calculated from the rated Regular skillsets.":"Calculated from the global clear window."}</small></div></div>
 <div className="regular-skill-grid" aria-label="Regular Dan skillsets">{data.skills.map(s=><button key={s.skill} aria-pressed={skill===s.skill} className={skill===s.skill?"regular-skill active":"regular-skill"} onClick={()=>{scroll.current=0;setSkill(s.skill)}}><b style={{color:danColors[s.skill]}}>{names[s.skill]}</b><DanBadge label={s.rating?.final_label} side="rc"/><strong>{fmt(s.rating?.final_raw)}</strong><small>{s.unique_clears==null?s.primary_clears+" primary clears":s.unique_clears+" eligible clears"}</small>{floor(s.rating)&&<small>Accredited floor</small>}</button>)}</div>
 {selected&&<section className="regular-window"><div className="regular-window-head"><h3 style={{color:danColors[selected.skill]}}>{names[selected.skill]} · rating contributions</h3><b>{selected.counted}/20 scores</b></div>
 <p className="muted foot">Exact counted scores in the current calculated rating window, in contribution order. {selected.ignored_strays>0?selected.ignored_strays+" low outliers excluded by the rating policy. ":""}{selected.counted<20?"Only counted scores are shown.":""}</p>
 {floor(r)&&<div className="regular-floor"><span>Calculated {fmt(r?.calculated_raw)} · accredited floor {fmt(r?.verified_clear_raw)}. The floor is separate from the score average.</span>{r?.best_clear&&<button onClick={()=>void openFloor(r.best_clear!.score_key)}>Open accredited clear</button>}</div>}
 {!data.items.length&&<p className="muted">No calculated rating window available for this skill.</p>}
 {data.items.map((p,i)=><button className="regular-window-row" key={p.score_key} onClick={()=>onOpen(p)}><span className="regular-rank">{i+1}</span><ChartArt id={p.art_id??p.library_id} size="small" className="chart-icon"/><div className="song-info"><b>{p.title}</b><span>{[p.artist,p.difficulty].filter(Boolean).join(" · ")}</span><small><RateBadge rate={p.rate}/> · {p.date_time??"Unknown date"}</small></div><div className="regular-credit"><DanBadge label={p.dan_labels?.rc} side="rc"/><b>{fmt(p.rc)}</b></div></button>)}</section>}
 {!skill&&<p className="muted foot">Select a skillset to inspect up to 20 scores that form its calculated rating.</p>}
 </>}
 <button className="regular-browse" onClick={onBrowse}>Browse all Regular Dan plays</button>
 </dialog>
}
