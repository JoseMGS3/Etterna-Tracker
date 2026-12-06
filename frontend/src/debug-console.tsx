import {useEffect,useRef,useState,useSyncExternalStore} from "react";
import {clearDebug,debugSnapshot,setDebugEnabled,subscribeDebug} from "./debug-log";
export function DebugSwitch(){
 const state=useSyncExternalStore(subscribeDebug,debugSnapshot);
 return <label className="settings-switch"><span><b>Debug mode</b><small>Open the local diagnostic console immediately. Logs remain in memory and are cleared when disabled.</small></span><input type="checkbox" checked={state.enabled} onChange={e=>setDebugEnabled(e.target.checked)}/></label>
}
export function DebugConsole(){
 const state=useSyncExternalStore(subscribeDebug,debugSnapshot);
 const [collapsed,setCollapsed]=useState(false),[follow,setFollow]=useState(true),[message,setMessage]=useState("");
 const body=useRef<HTMLDivElement>(null);
 useEffect(()=>{if(state.enabled&&!collapsed&&follow&&body.current)body.current.scrollTop=body.current.scrollHeight},[state.entries,collapsed,follow,state.enabled]);
 useEffect(()=>{if(state.enabled){setCollapsed(false);setMessage("")}},[state.enabled]);
 if(!state.enabled)return null;
 async function copy(){try{await navigator.clipboard.writeText(state.entries.map(e=>e.time+" ["+e.level.toUpperCase()+"] "+e.label+" "+JSON.stringify(e.data,null,2)).join("\n"));setMessage("Copied")}catch{setMessage("Clipboard unavailable; select and copy text manually.")}}
 return <aside className={"debug-console"+(collapsed?" collapsed":"")} aria-label="Development console">
 <div className="debug-head"><strong>⌘ Debug console</strong><small>{state.entries.length}/200</small><button type="button" onClick={()=>setCollapsed(x=>!x)}>{collapsed?"Expand":"Minimize"}</button><button type="button" onClick={()=>setDebugEnabled(false)} aria-label="Disable debug mode">×</button></div>
 {!collapsed&&<><div className="debug-actions"><label><input type="checkbox" checked={follow} onChange={e=>setFollow(e.target.checked)}/> Auto-scroll</label><button onClick={()=>void copy()}>Copy log</button><button onClick={()=>{clearDebug();setMessage("")}}>Clear</button><small role="status">{message}</small></div>
 <div className="debug-body" ref={body}>{state.entries.map(e=><div key={e.id} className={"debug-entry "+e.level}><div><time>{e.time.slice(11,23)}</time> <b>{e.label}</b></div><pre>{JSON.stringify(e.data,null,2)}</pre></div>)}</div><small className="debug-note">Local diagnostics · no shell commands · no replay or image bytes</small></>}
 </aside>
}
