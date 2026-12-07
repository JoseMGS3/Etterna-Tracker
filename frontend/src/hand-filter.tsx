import type {LaneScope} from "./score-hand";
export function HandFilter({value,onChange,label}:{value:LaneScope;onChange:(scope:LaneScope)=>void;label:string}){
 return <div className="judgment-plot-head" role="group" aria-label={label}>
 {(["all","left","right"] as const).map((scope,i)=><button type="button" key={scope} aria-pressed={value===scope} title={["All columns","Left hand · columns 1–2","Right hand · columns 3–4"][i]} className="hand-filter-button" onClick={()=>onChange(scope)}>{["Total","L","D"][i]}</button>)}
 <select aria-label={label+" individual column"} value={["all","left","right"].includes(value)?"":value} onChange={e=>onChange((e.target.value||"all") as LaneScope)}><option value="">Individual lane</option>{(["0","1","2","3"] as const).map((lane,i)=><option key={lane} value={lane}>Lane {i+1}</option>)}</select>
 </div>
}
