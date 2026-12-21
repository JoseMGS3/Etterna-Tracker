import {useEffect,useSyncExternalStore} from "react";
import {invoke} from "@tauri-apps/api/core";
import {debugSnapshot,setDebugEnabled,subscribeDebug,formatDebugEntry} from "./debug-log";

export function useDebugEnabled(){
 return useSyncExternalStore(subscribeDebug,()=>debugSnapshot().enabled);
}
let consoleError="";
const errorListeners=new Set<()=>void>();
function setConsoleError(value:string){consoleError=value;for(const fn of errorListeners)fn()}
function subscribeError(fn:()=>void){errorListeners.add(fn);return()=>{errorListeners.delete(fn)}}
export function DebugSwitch(){
 const enabled=useDebugEnabled();
 const error=useSyncExternalStore(subscribeError,()=>consoleError);
 return <><label className="settings-switch"><span><b>Debug mode</b><small>Reveal ScoreKey, ChartKey and technical details; open the Windows developer console when available. No Save or Reload required.</small></span><input type="checkbox" checked={enabled} onChange={e=>{setConsoleError("");setDebugEnabled(e.target.checked)}}/></label>{error&&<small className="muted" role="status">{error}</small>}</>
}
// A single bounded, serialized bridge; never send artwork or replay bytes.
// React does not render or re-render a console inside the application.
export function DebugBridge(){
 useEffect(()=>{
  let disposed=false,running=false,dirty=true,applied:boolean=false,last=0;
  let desired=debugSnapshot().enabled;
  let reset=false,consoleFailed=false;
  function changed(){
   const enabled=debugSnapshot().enabled;
   if(enabled!==desired){desired=enabled;reset=true;consoleFailed=false;last=0}
   dirty=true;void pump();
  }
  async function pump(){
   if(disposed||running)return;
   running=true;
   try{
    while(dirty&&!disposed){
     dirty=false;
     if(reset){reset=false;if(applied===true){await invoke("desktop_debug",{enabled:false,entries:[]});applied=false}}
     const snapshot=debugSnapshot();
     const enabled=snapshot.enabled;
     if(!enabled){
      if(applied!==false){await invoke("desktop_debug",{enabled:false,entries:[]});applied=false}
      last=0;continue;
     }
     if(consoleFailed)continue;
     const entries=snapshot.entries.filter(e=>e.id>last);
     if(entries.length)last=entries[entries.length-1].id;
     await invoke("desktop_debug",{enabled:true,entries:entries.map(formatDebugEntry)});
     applied=true;
    }
   }catch(e){
    if(!disposed){setConsoleError("Developer details remain enabled; console unavailable: "+String(e));consoleFailed=true;applied=false;reset=false;dirty=false;last=0;try{await invoke("desktop_debug",{enabled:false,entries:[]})}catch{/* Native transport unavailable; do not retry endlessly. */}}
   }finally{running=false;if(dirty&&!disposed)void pump()}
  }
  const unsubscribe=subscribeDebug(changed);
  void pump();
  // Detect a manually closed console even if no new diagnostic arrives.
  const timer=window.setInterval(()=>{if(debugSnapshot().enabled){dirty=true;void pump()}},2000);
  return()=>{disposed=true;unsubscribe();window.clearInterval(timer);setDebugEnabled(false);void invoke("desktop_debug",{enabled:false,entries:[]}).catch(()=>{})};
 },[]);
 return null;
}
