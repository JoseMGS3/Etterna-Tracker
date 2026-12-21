import {createContext,useContext,useEffect,useRef,useState} from "react";
export const ArtPreferences=createContext({small:true,large:true,revision:0});
import {getArt} from "./api";
import {ArtQueue} from "./art-queue";
type Size="small"|"large";
const memory=new Map<string,string>();
const MAX_MEMORY=12*1024*1024;
let memoryBytes=0;
function remember(key:string,value:string){
 const size=value.length*2;if(size>MAX_MEMORY)return;
 const previous=memory.get(key);if(previous!==undefined){memoryBytes-=previous.length*2;memory.delete(key)}
 memory.set(key,value);memoryBytes+=size;
 while(memory.size>40||memoryBytes>MAX_MEMORY){const first=memory.keys().next().value;if(first===undefined)break;memoryBytes-=memory.get(first)!.length*2;memory.delete(first)}
}
const queue=new ArtQueue<string>(2);
function load(id:string,size:Size,revision:number){
  const key=revision+":"+id+":"+size,cached=memory.get(key);
  if(cached){memory.delete(key);memory.set(key,cached);return {promise:Promise.resolve(cached),release:()=>{}}}
  return queue.request(key,async()=>{const value=await getArt(id,size);if(value)remember(key,value);return value},size==="large"?1:0);
}
export function ChartArt({id,size,className=""}:{id?:string|null;size:Size;className?:string}){
  const prefs=useContext(ArtPreferences),enabled=prefs[size];
  const ref=useRef<HTMLSpanElement>(null),[image,setImage]=useState<string|null>(null);
  useEffect(()=>{setImage(null);if(!id||!enabled)return;let active=true;let started=false;let release:(()=>void)|undefined;
    const request=()=>{if(started||!active)return;started=true;const job=load(id,size,prefs.revision);release=job.release;void job.promise.then(x=>{if(active)setImage(x)})};
    const observer=size==="small"&&typeof IntersectionObserver!=="undefined"?new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting)){observer?.disconnect();request()}},{rootMargin:"100px"}):null;
    if(observer&&ref.current)observer.observe(ref.current);else request();
    return()=>{active=false;observer?.disconnect();release?.()};
  },[id,size,enabled,prefs.revision]);
  return <span ref={ref} aria-hidden="true" className={"chart-art "+className}>{enabled&&image?<img src={image} alt="" decoding="async" onError={()=>setImage(null)}/>:size==="small"?"♪":null}</span>
}
