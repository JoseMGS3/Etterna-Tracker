import {createContext,useContext,useEffect,useRef,useState} from "react";
export const ArtPreferences=createContext({small:true,large:true,revision:0});
import {getArt} from "./api";
type Size="small"|"large";
const memory=new Map<string,string>();
const inflight=new Map<string,Promise<string|null>>();
let running=0;
const queue:Array<()=>void>=[];
function pump(){while(running<2&&queue.length){running++;queue.shift()?.()}}
function load(id:string,size:Size,revision:number){
  const key=revision+":"+id+":"+size, cached=memory.get(key);
  if(cached){memory.delete(key);memory.set(key,cached);return Promise.resolve(cached)}
  const existing=inflight.get(key);if(existing)return existing;
  const promise=new Promise<string|null>(resolve=>{
    queue.push(()=>{getArt(id,size).then(value=>{if(value){memory.set(key,value);while(memory.size>40){const first=memory.keys().next().value;if(first)memory.delete(first);else break}}resolve(value)},()=>resolve(null)).finally(()=>{running--;inflight.delete(key);pump()})});pump();
  });inflight.set(key,promise);return promise;
}
export function ChartArt({id,size,className=""}:{id?:string|null;size:Size;className?:string}){
  const prefs=useContext(ArtPreferences),enabled=prefs[size];
  const ref=useRef<HTMLSpanElement>(null),[image,setImage]=useState<string|null>(null);
  useEffect(()=>{setImage(null);if(!id||!enabled)return;let active=true;let started=false;
    const request=()=>{if(started||!active)return;started=true;void load(id,size,prefs.revision).then(x=>{if(active)setImage(x)})};
    const observer=size==="small"&&typeof IntersectionObserver!=="undefined"?new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting)){observer?.disconnect();request()}},{rootMargin:"100px"}):null;
    if(observer&&ref.current)observer.observe(ref.current);else request();
    return()=>{active=false;observer?.disconnect()};
  },[id,size,enabled,prefs.revision]);
  return <span ref={ref} aria-hidden="true" className={"chart-art "+className}>{enabled&&image?<img src={image} alt="" decoding="async" onError={()=>setImage(null)}/>:size==="small"?"♪":null}</span>
}
