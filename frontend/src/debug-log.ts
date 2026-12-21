// Local, bounded diagnostics only. No replay contents, artwork data, shell or telemetry.
export type DebugEntry={id:number;time:string;label:string;level:"info"|"error";data:unknown};
export type DebugState={enabled:boolean;entries:DebugEntry[]};
const KEY="etterna-tracker.debug-mode.v1";
export const MAX_DEBUG_ENTRIES=200;
function initial(){try{return globalThis.localStorage.getItem(KEY)==="true"}catch{return false}}
let state:DebugState={enabled:false,entries:[]},seq=0,epoch=0,statusSignature="";
const listeners=new Set<()=>void>();
export function subscribeDebug(fn:()=>void){listeners.add(fn);return()=>{listeners.delete(fn)}}
export function debugSnapshot(){return state}
function publish(next:DebugState){state=next;for(const fn of listeners)fn()}
export function setDebugEnabled(enabled:boolean){
 if(state.enabled===enabled)return;
 ++epoch;statusSignature="";
 try{globalThis.localStorage.setItem(KEY,String(enabled))}catch{}
 publish({enabled,entries:[]});
 if(enabled)debugLog("Debug mode enabled",{policy:"local in-memory diagnostics; no command execution"});
}
export function clearDebug(){++epoch;statusSignature="";publish({...state,entries:[]})}
export function debugLog(label:string,data:unknown,level:DebugEntry["level"]="info"){
 if(!state.enabled)return;
 publish({...state,entries:[...state.entries.slice(-(MAX_DEBUG_ENTRIES-1)),{id:++seq,time:new Date().toISOString(),label,level,data}]});
}
type Obj=Record<string,unknown>;
function obj(x:unknown):Obj{return x&&typeof x==="object"&&!Array.isArray(x)?x as Obj:{}}
function pick(x:unknown,keys:string[]){const o=obj(x);return Object.fromEntries(keys.filter(k=>k in o).map(k=>[k,o[k]]))}
export function scoreDebug(x:unknown){
 return pick(x,["title","chart_key","score_key","variant_key","library_id","rate","date_time","status","reason","category","od","note_count","holds","modifiers","judge_scale","ssr_calc_version","ssr","ssrs","msd","dominant","wife","wife_original","accuracy_v1","accuracy_v2","raw_dan","rc","ln","dan_tiles","dan_sides","selected_sides","side_judgments","display_simulations","simulation_reasons","geometry_transform","dan_detail","dan_audit","unrated_reasons"]);
}
export function formatDebugEntry(entry:DebugEntry){
 const line=entry.time+" ["+entry.level.toUpperCase()+"] "+entry.label+" "+JSON.stringify(entry.data);
 // Bound UTF-8 IPC payloads, keeping surrogate pairs intact.
 return line.length>12000?line.slice(0,11999).replace(/[\uD800-\uDBFF]$/,"")+"…":line;
}
export function debugRequest(command:string,args:Obj){
 if(!state.enabled)return null;
 return {epoch,start:performance.now(),command,args:pick(args,["tab","sort","direction","skill","side","query","limit","offset","score_key","chart_id","mode","axis","start","end","size"])};
}
export function debugResponse(ticket:ReturnType<typeof debugRequest>,value:unknown,error?:unknown){
 if(!ticket||!state.enabled||ticket.epoch!==epoch)return;
 const {command,args,start}=ticket,ms=Math.round((performance.now()-start)*10)/10,o=obj(value);
 if(error!==undefined){debugLog(command+" failed",{args,ms,error:String(error).slice(0,1500)},"error");return}
 let result:unknown;
 switch(command){
 case "status":{
  const u=pick(o.update,["state","stage","done","total","error","warning","finished","timings"]);
  const signature=JSON.stringify([o.busy,u,o.blockers,obj(o.published).published_at]);
  if(signature===statusSignature)return;statusSignature=signature;
  result={busy:o.busy,update:u,blockers:o.blockers,published:pick(o.published,["published_at","plays","profile_sha256"])};
  break;
 }
 case "score":result=scoreDebug(value);break;
 case "dan_judgments":result={...pick(value,["complete","reason","mode","revision","side","od","rate","counts","accuracy_v1","accuracy_v2"]),events:Array.isArray(o.events)?o.events.length:0};break;
 case "judgments":result={...pick(value,["complete","reason","native"]),events:Array.isArray(o.events)?o.events.length:0};break;
 case "artwork":return; // Success traffic is noisy and image bytes are never logged.
 case "profile":result=pick(value,["schema","ui_revision","plays","selected_scores","published_at","freshness","metadata_coverage"]);break;
 default:result={...pick(value,["total","limit","offset","skill","accepted","reason","saved","blockers","policy"]),...(Array.isArray(o.items)?{items:o.items.length}:{})};break;
 }
 debugLog(command,{args,ms,result});
}

/** Keep player-actionable rejection explanations; raw pipeline strings belong to debug mode. */
export function playerUnratedReason(reasons:readonly string[]|undefined){
 const visible=(reasons??[]).filter(r=>r==="Etterna marked this score invalid"||r==="Below the minimum Dan credit accuracy"||r==="OD below the eligible Dan range"||r.startsWith("Incompatible modifiers: "));
 return visible.length?visible.join(" · "):"No eligible Dan rating";
}
