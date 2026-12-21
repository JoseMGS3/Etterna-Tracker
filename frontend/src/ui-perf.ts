import {debugSnapshot,debugLog} from "./debug-log";
export function perfStart(){return debugSnapshot().enabled?performance.now():null}
export function perfEnd(label:string,start:number|null,detail:object={}){
 if(start!==null&&debugSnapshot().enabled)debugLog(label,{...detail,ms:Math.round((performance.now()-start)*10)/10});
}
/** Two animation-frame callbacks approximate a displayed frame, not GPU completion. */
export function afterFrame(label:string,start:number|null,detail:object={}){
 if(start===null)return ()=>{};
 let second=0;
 const first=requestAnimationFrame(()=>{second=requestAnimationFrame(()=>perfEnd(label,start,detail))});
 return ()=>{cancelAnimationFrame(first);if(second)cancelAnimationFrame(second)};
}
