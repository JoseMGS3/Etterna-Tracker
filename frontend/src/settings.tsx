import {useEffect,useState} from "react";
import {runtimeSettings,discoverEtterna,saveSettings} from "./api";
import type {DesktopSettings,RuntimeStatus} from "./api";
const paths=[["seed_report","Previous validated report (migration)"],["index","Inventory database"],["state","Computational cache"],["engine","Dan engine executable"],["upstream","Pinned Mania Hub checkout"],["manifest","External source manifest"],["theory","Theoretical rate engine"],["reform_catalog","Reform catalog ZIP"],["reform_sha256","Trusted Reform SHA256"],["verified_references","Verified reference directory"]] as const;
const switches=[["auto_update","Automatic updates","Detect stable changes to the saved profile."],["update_on_startup","Update on startup","Check whether the selected profile differs from the published snapshot."],["thumbnails","Chart thumbnails","Artwork beside score titles."],["backgrounds","Large chart backgrounds","Artwork in score details."],["minimize_to_tray","Minimize to system tray","Closing the window hides it; Quit from the tray to exit."],["verified_practice","Public practice references","Use already imported public reference metadata; never download automatically."],["fast_metadata","Fast metadata reuse","Validated 5J optimization; disable for strict byte verification."]] as const;
export function SettingsPage({status,onSaved}:{status:RuntimeStatus|null;onSaved:()=>void}){
 const [value,setValue]=useState<DesktopSettings|null>(null),[roots,setRoots]=useState<string[]>([]),[profiles,setProfiles]=useState<string[]>([]),[message,setMessage]=useState(""),[saving,setSaving]=useState(false);
 useEffect(()=>{let active=true;runtimeSettings().then(c=>{if(active)setValue(c)},e=>{if(active)setMessage(String(e))});return()=>{active=false}},[]);
 useEffect(()=>{if(!value)return;let active=true;const timer=window.setTimeout(()=>discoverEtterna(value.root).then(x=>{if(active){setRoots(x.roots);setProfiles(x.profiles)}},e=>{if(active)setMessage(String(e))}),300);return()=>{active=false;window.clearTimeout(timer)}},[value?.root]);
 if(!value)return <section className="panel">{message||"Loading settings…"}</section>;
 function field<K extends keyof DesktopSettings>(k:K,v:DesktopSettings[K]){setValue(old=>old?{...old,[k]:v}:old)}
 async function save(){if(!value)return;setSaving(true);setMessage("");try{const {last_report,...rest}=value;const allowed=Object.fromEntries(Object.entries(rest).filter(([k])=>k!=="schema"&&k!=="baseline").map(([k,v])=>[k,k==="source_dirs"?(v as string[]).map(p=>p.trim()).filter(Boolean):v])) as Partial<DesktopSettings>;const result=await saveSettings(allowed);setMessage(result.blockers.length?"Saved. Update requires: "+result.blockers.join(" · "):(value.auto_update?"Settings saved. Automatic profile check will retry.":"Settings saved. Reload to update now."));onSaved()}catch(e){setMessage(String(e))}finally{setSaving(false)}}
 return <><h1>settings</h1><section className="panel settings-panel"><h2>Etterna installation</h2><label>Game directory<input value={value.root} onChange={e=>{field("root",e.target.value);field("profile","")}} placeholder="Absolute path to Etterna"/></label>{roots.length>0&&<select aria-label="Detected installations" value={roots.includes(value.root)?value.root:""} onChange={e=>{if(e.target.value){field("root",e.target.value);field("profile","")}}}><option value="">Detected installations</option>{roots.map(p=><option key={p}>{p}</option>)}</select>}<label>Active profile<input value={value.profile} onChange={e=>field("profile",e.target.value)} placeholder="Etterna.xml or Etterna.xml.gz"/></label>{profiles.length>0&&<select aria-label="Detected profiles" value={profiles.includes(value.profile)?value.profile:""} onChange={e=>field("profile",e.target.value)}><option value="">Select local profile</option>{profiles.map(p=><option key={p}>{p}</option>)}</select>}<p className="muted foot">A new selection becomes the displayed profile only after successful publication. Existing results remain visible until then.</p></section>
 <section className="panel settings-panel"><h2>Preferences</h2>{switches.map(([k,title,desc])=><label className="settings-switch" key={k}><span><b>{title}</b><small>{desc}</small></span><input type="checkbox" checked={value[k]} onChange={e=>field(k,e.target.checked)}/></label>)}<label>Artwork cache limit<select value={value.cache_mib} onChange={e=>field("cache_mib",Number(e.target.value))}>{[50,100,250,500,1024,2048].map(n=><option key={n} value={n}>{n} MiB</option>)}</select></label><label>Processing workers<select value={value.workers} onChange={e=>field("workers",Number(e.target.value))}>{[1,2,3,4].map(n=><option key={n}>{n}</option>)}</select></label></section>
 <section className="panel settings-panel"><h2>Update dependencies</h2><p className="muted foot">Reuse the Phase 5J databases and validated reference files. No files are downloaded automatically. Previously evaluated catalogs must remain available.</p>{paths.map(([k,title])=><label key={k}>{title}<input value={value[k]??""} onChange={e=>field(k,e.target.value)} placeholder={k==="reform_sha256"?"64-character trusted hash":"Absolute path"}/></label>)}<label>Additional chart source directories (one per line)<textarea value={value.source_dirs.join("\n")} onChange={e=>field("source_dirs",e.target.value.split("\n"))} rows={3}/></label>{value.last_report&&<p className="muted foot">Last report: {value.last_report}</p>}</section>
 <section className="panel settings-panel"><button disabled={saving||status?.busy} onClick={()=>void save()}>{saving?"Saving…":"Save settings"}</button>{message&&<p className="muted" role="status">{message}</p>}{status?.busy&&<small>Settings are locked during an update.</small>}</section></>
}
const updateStages=[
 {label:"Check",stage:"Checking configuration"},
 {label:"Import",stage:"Importing and validating scores"},
 {label:"Scores",stage:"Processing scores"},
 {label:"Dan ratings",stage:"Aggregating Dan ratings"},
 {label:"Course audit",stage:"Auditing course references"},
 {label:"Backend",stage:"Publishing validated backend report"},
 {label:"Publish",stage:"Preparing and publishing desktop data"},
] as const;
function UpdateProgress({update:u}:{update:RuntimeStatus["update"]}){
 const index=u.stage==="Starting update"?0:updateStages.findIndex(s=>s.stage===u.stage);
 const measured=u.stage==="Processing scores"&&typeof u.done==="number"&&typeof u.total==="number"&&Number.isFinite(u.done)&&Number.isFinite(u.total)&&u.total>0&&u.done>=0;
 const percentage=measured?Math.min(100,100*u.done!/u.total!):0;
 return <div className="update-loading">
  <div className="update-loading-heading"><small>{index>=0?"Stage "+(index+1)+" of "+updateStages.length:"Update in progress"}</small><small>{measured?u.done+" / "+u.total+" scores · "+percentage.toFixed(1)+"%":"Working…"}</small></div>
  <div className={"update-loading-track"+(measured?" measured":" indeterminate")} role="progressbar" aria-label={u.stage} aria-valuemin={0} aria-valuemax={100} aria-valuenow={measured?percentage:undefined} aria-valuetext={measured?u.done+" of "+u.total+" scores":undefined}>
   <span style={measured?{width:percentage+"%"}:undefined}/>
  </div>
  {index>=0&&<ol className="update-stages" aria-label="Update stages">{updateStages.map((s,i)=><li key={s.stage} className={i<index?"complete":i===index?"active":"pending"} aria-current={i===index?"step":undefined} title={s.stage}><i aria-hidden="true"/><span>{s.label}</span></li>)}</ol>}
 </div>
}
export function UpdateStrip({status,error}:{status:RuntimeStatus|null;error:string}){
 if(error)return <section className="update-strip error">{error}</section>;
 if(!status)return null;
 const u=status.update;
 return <section className="update-strip" aria-live="polite"><div><b>{status.busy?u.stage:u.state==="success"?"Profile updated":u.state==="error"?"Update failed":status.blockers.length?"Update setup required":"Local snapshot ready"}</b>{status.published&&<small> · {status.published.name} · {new Date(status.published.published_at).toLocaleString()}</small>}</div>{status.busy&&<><UpdateProgress update={u}/><small>Previous published results remain available until the new snapshot is ready.</small></>}{!status.busy&&status.monitor&&<small title={status.monitor.checked_at??""}>Automatic monitor: {status.monitor.detail}</small>}{!status.busy&&u.state==="success"&&u.delta&&<small>{Object.entries(u.delta).map(([k,v])=>v+" "+k.replaceAll("_"," ")).join(" · ")}</small>}{!status.busy&&u.warning&&<small>{u.warning}</small>}{!status.busy&&u.error&&<small className="error">{u.error}</small>}{!status.busy&&status.blockers.length>0&&<details><summary>{status.blockers.length} configuration requirements</summary>{status.blockers.map(x=><div key={x}>{x}</div>)}</details>}</section>
}
