import type {Tab,Sort,Skill,Side} from "./api";
export const sorts:Record<Tab,Sort[]>={tracked:["date","msd","dan","wife"],top:["ssr","dan"],rated:["date","ssr"],dan:["date","dan"],unrated:["date"]};
const skillNames=["Overall","Stream","Jumpstream","Handstream","Stamina","JackSpeed","Chordjack","Technical"] as const;
export type Direction="asc"|"desc";
export type PlayFilters={sort:Sort;direction:Direction;skill:Skill;side:Side;query:string};
export type ChartFilters={sort:string;direction:Direction;skill:Skill;played:string;query:string};
export const PLAY_KEY="etterna-tracker.play-filters.v1",CHART_KEY="etterna-tracker.chart-filters.v1";
const object=(x:unknown):Record<string,unknown>=>x&&typeof x==="object"&&!Array.isArray(x)?x as Record<string,unknown>:{};
const validSkill=(x:unknown):Skill=>skillNames.includes(x as Skill)?x as Skill:"Overall";
const direction=(x:unknown):Direction=>x==="asc"?"asc":"desc";
const query=(x:unknown)=>typeof x==="string"?x.slice(0,300):"";
export function playFilters(raw:unknown):Record<Tab,PlayFilters>{
 const v=object(raw),out={} as Record<Tab,PlayFilters>;
 for(const tab of Object.keys(sorts) as Tab[]){
  const x=object(v[tab]);
  out[tab]={sort:sorts[tab].includes(x.sort as Sort)?x.sort as Sort:sorts[tab][0],
   direction:direction(x.direction),skill:validSkill(x.skill),side:x.side==="ln"?"ln":"rc",query:tab==="top"?"":query(x.query)};
 }
 return out;
}
export function chartFilters(raw:unknown):ChartFilters{
 const x=object(raw);
 return {sort:["msd","title","plays"].includes(x.sort as string)?x.sort as string:"msd",
  direction:direction(x.direction),skill:validSkill(x.skill),
  played:["all","played","unplayed"].includes(x.played as string)?x.played as string:"all",query:query(x.query)};
}
export function readFilters(key:string):unknown{
 try{return JSON.parse(globalThis.localStorage.getItem(key)??"null")}catch{return null}
}
export function writeFilters(key:string,value:unknown){
 try{globalThis.localStorage.setItem(key,JSON.stringify(value))}catch{/* unavailable storage: in-memory navigation remains usable */}
}
