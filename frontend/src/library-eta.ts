/** Presentation-only ETA based on recent completed work, not the
 * benchmark or engine-only speed. Native work units are charts;
 * Dan work units are rate combinations. Never persist an estimate. */
type Progress={state:string;options?:{engine?:string};total?:number;done?:number;elapsed_seconds?:number;message?:string};
type Sample={elapsed:number;done:number};
export type EtaHistory={key:string;samples:Sample[];lastUpdate:number};
export const emptyEta:EtaHistory={key:"",samples:[],lastUpdate:0};

export function updateEta(previous:EtaHistory,status:Progress,now:number):EtaHistory{
 const {state,options,total,done,elapsed_seconds:elapsed,message}=status;
 // Legacy cache scan is not representative of the following Dan calculation.
 const computing=options?.engine==="native527"?message==="Calculating full 14-rate native MSD grids":
   message==="Calculating missing rates"||message==="Calculating Dan";
 if(state!=="running"||!computing||typeof total!=="number"||!Number.isFinite(total)||total<=0||
    typeof done!=="number"||!Number.isFinite(done)||done<0||done>total||
    typeof elapsed!=="number"||!Number.isFinite(elapsed)||elapsed<0)return emptyEta;
 const key=JSON.stringify([options,total]);
 const last=previous.samples[previous.samples.length-1];
 if(previous.key!==key||!last||elapsed<last.elapsed||done<last.done)
   return {key,samples:[{elapsed,done}],lastUpdate:now};
 if(elapsed===last.elapsed&&done===last.done)return previous;
 // Ignore duplicate timestamps rather than derive infinite throughput.
 if(elapsed===last.elapsed)return {key,samples:[{elapsed,done}],lastUpdate:now};
 const samples=[...previous.samples,{elapsed,done}].filter(s=>elapsed-s.elapsed<=45).slice(-32);
 return {key,samples,lastUpdate:now};
}

export function remainingSeconds(history:EtaHistory,status:Progress,now:number):number|null{
 if(status.state!=="running"||history.key!==JSON.stringify([status.options,status.total])||
    now-history.lastUpdate>15000||history.samples.length<2)return null;
 const first=history.samples[0],last=history.samples[history.samples.length-1];
 if(last.done!==status.done||last.elapsed!==status.elapsed_seconds||typeof status.total!=="number")return null;
 const dt=last.elapsed-first.elapsed,completed=last.done-first.done;
 if(dt<4||completed<=0||last.done>=status.total)return null;
 const seconds=(status.total-last.done)*dt/completed;
 return Number.isFinite(seconds)&&seconds>=0?seconds:null;
}

export function formatRemaining(seconds:number):string{
 const s=Math.max(1,Math.ceil(seconds));
 const h=Math.floor(s/3600),m=Math.floor(s%3600/60),r=s%60;
 return h>0?h+"h "+String(m).padStart(2,"0")+"m "+String(r).padStart(2,"0")+"s":
   m>0?m+"m "+String(r).padStart(2,"0")+"s":r+"s";
}
