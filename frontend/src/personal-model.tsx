import {useEffect,useState} from "react";
import {getPersonalModel,getLibraryParity,skills} from "./api";
import type {PersonalModel,LibraryParity,ModelPool} from "./api";
const fmt=(n:number|null|undefined)=>n==null?"—":n.toFixed(2);
const pct=(n:number|null)=>n==null?"—":(100*n).toFixed(2)+"%";
const names:Record<string,string>={rc:"Regular",ln:"LN",hybrid_rc:"Hybrid RC",hybrid_ln:"Hybrid LN",speed:"Speed",stamina:"Stamina",jack:"Jack",tech:"Tech"};
export function PersonalModelPanel({revision}:{revision:number}){
 const [open,setOpen]=useState(false),[data,setData]=useState<PersonalModel|null>(null),[error,setError]=useState(""),[mode,setMode]=useState<"native"|"dan">("native"),[pool,setPool]=useState("Overall"),[band,setBand]=useState<"all"|"slow"|"base"|"fast">("base");
 useEffect(()=>{if(!open)return;let live=true;setData(null);setError("");getPersonalModel().then(d=>{if(live)setData(d)},e=>{if(live)setError(String(e))});return()=>{live=false}},[open,revision]);
 const pools:Record<string,ModelPool>|undefined=data?.[mode];const selected=pools?.[pool];const cells=selected?(band==="all"?selected.curve:selected.by_rate[band]):[];
 return <details className="panel library-analysis" onToggle={e=>setOpen(e.currentTarget.open)}><summary>Personal Performance Model</summary><p className="muted foot">Local recent best-performance envelope, not a rating or a guaranteed target. Native Wife3 J4 and Dan accuracy are separate. Each chart gets one vote per difficulty cell.</p>
 {error?<p className="error">{error}</p>:!data?open&&<p>Loading model…</p>:<>
 <div className="model-summary"><div><b>{data.linked_plays.toLocaleString()} / {data.total_plays.toLocaleString()}</b><small>Linked plays</small></div><div><b>{data.recent_plays.toLocaleString()}</b><small>Eligible recent plays</small></div><div><b>{data.pb_combinations.toLocaleString()}</b><small>Recorded PB combinations</small></div></div>
 <p className="muted foot">Last {data.recent_days} days of recorded activity · through {data.as_of?.slice(0,10)??"—"} · recent weight half-life {data.half_life_days} days.</p>
 <div className="controls"><select aria-label="Model family" value={mode} onChange={e=>{const v=e.target.value as "native"|"dan";setMode(v);setPool(v==="native"?"Overall":"rc")}}><option value="native">Native (MSD / Wife)</option><option value="dan">Dan (Raw / accuracy)</option></select><select aria-label="Performance pool" value={pool} onChange={e=>setPool(e.target.value)}>{(mode==="native"?skills:Object.keys(data.dan)).map(s=><option key={s} value={s}>{names[s]??s}</option>)}</select><select aria-label="Rate band" value={band} onChange={e=>setBand(e.target.value as typeof band)}><option value="all">All rates (descriptive)</option><option value="slow">Below 0.95x</option><option value="base">0.95–1.05x</option><option value="fast">Above 1.05x</option></select></div>
 {selected&&<><div className="model-summary"><div><b>{fmt(selected.anchor)}</b><small>{mode==="native"?"MSD":"Raw Dan"} anchor · {selected.anchor_maps} charts</small></div><div><b>{selected.maps.toLocaleString()}</b><small>Distinct charts</small></div><div><b>{selected.observations.toLocaleString()}</b><small>Eligible observations</small></div></div>
 <p className="muted foot">Anchor: median difficulty of up to 15 strongest distinct charts by {mode==="native"?"stored skill SSR":"actual Dan credit"}. Fewer than five charts: insufficient. Anchor uses all rate bands.</p>
 <div className="model-table"><table><thead><tr><th>Difficulty</th><th>Charts</th><th>Q25</th><th>Median</th><th>Q75</th><th>Support</th></tr></thead><tbody>{cells.map(c=><tr key={c.lower}><td>{c.lower}–{c.upper}</td><td>{c.maps}</td><td>{pct(c.q25)}</td><td>{pct(c.median)}</td><td>{pct(c.q75)}</td><td>{c.confidence}</td></tr>)}</tbody></table>{!cells.length&&<p className="muted">No observations in this rate band.</p>}</div></>}
 </>}</details>
}
export function LibraryParityPanel(){
 const [data,setData]=useState<LibraryParity|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState("");
 async function run(){setBusy(true);setError("");setData(null);try{setData(await getLibraryParity())}catch(e){setError(String(e))}finally{setBusy(false)}}
 return <details className="panel library-analysis"><summary>Library validation</summary><p className="muted foot">Compare up to 80 distinct overlapping chart/rate pairs with resolved single-family score evidence, matching current file hash and reference OD. Does not compare credited Dan or Hybrid secondary verdicts.</p><button disabled={busy} onClick={()=>void run()}>{busy?"Checking…":"Compare library with scores"}</button>
 {error&&<p className="error">{error}</p>}
 {data&&<><p>{data.comparable} comparable · {data.counts.match??0} match · {data.counts.raw_only??0} raw only · {data.counts.mismatch??0} mismatch</p>{data.reason&&<p className="muted">{data.reason}</p>}<div className="model-table"><table><thead><tr><th>Chart</th><th>Rate</th><th>Score raw</th><th>Library raw</th><th>Result</th></tr></thead><tbody>{data.rows.map(r=><tr key={r.chart_id+":"+r.rate}><td title={r.reason}>{r.title}</td><td>{fmt(r.rate)}x</td><td>{fmt(r.score_raw)}</td><td>{fmt(r.library_raw)}</td><td title={r.reason}>{r.state}</td></tr>)}</tbody></table></div></>}
 </details>
}
