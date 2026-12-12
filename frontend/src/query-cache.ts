// Bounded cache of immutable published read-model queries. Live files,
 // judgments, artwork, runtime operations and unsuccessful responses are excluded.
export const SNAPSHOT_QUERIES=new Set(["plays","charts","score","history","progression","clears","contributions","regular_rating"]);
type Entry={value:unknown;size:number;expires:number};
export class QueryCache{
 private generation=0;
 private stamp:string|null=null;
 private entries=new Map<string,Entry>();
 private pending=new Map<string,Promise<unknown>>();
 private bytes=0;
 private maxEntries:number;private maxBytes:number;private ttl:number;private clock:()=>number;
 constructor(maxEntries=64,maxBytes=8*1024*1024,ttl=15000,clock=()=>Date.now()){this.maxEntries=maxEntries;this.maxBytes=maxBytes;this.ttl=ttl;this.clock=clock}
 publication(stamp:string|null){
  if(stamp===this.stamp)return;
  this.clear();this.stamp=stamp;
 }
 clear(){this.generation++;this.entries.clear();this.pending.clear();this.bytes=0}
 private remove(key:string){const e=this.entries.get(key);if(e){this.bytes-=e.size;this.entries.delete(key)}}
 run<T>(command:string,args:object,load:()=>Promise<T>,event:(kind:string)=>void=()=>{}):Promise<T>{
  if(!this.stamp||!SNAPSHOT_QUERIES.has(command))return load();
  const key=JSON.stringify([command,Object.entries(args).sort(([a],[b])=>a.localeCompare(b))]);
  const cached=this.entries.get(key);
  if(cached){
   if(cached.expires>this.clock()){this.entries.delete(key);this.entries.set(key,cached);event("hit");return Promise.resolve(cached.value as T)}
   this.remove(key);
  }
  const existing=this.pending.get(key);
  if(existing){event("joined");return existing as Promise<T>}
  // Do not retain unbounded promises while the user rapidly changes filters.
  if(this.pending.size>=this.maxEntries)return load();
  const generation=this.generation;
  const promise=Promise.resolve().then(load).then(value=>{
   if(generation===this.generation){
    const serialized=JSON.stringify(value);
    const size=serialized===undefined?0:serialized.length*2+key.length*2;
    if(size>0&&size<=this.maxBytes){
     this.remove(key);this.entries.set(key,{value,size,expires:this.clock()+this.ttl});this.bytes+=size;
     while(this.entries.size>this.maxEntries||this.bytes>this.maxBytes){
      const first=this.entries.keys().next().value;if(first===undefined)break;this.remove(first);
     }
    }
   }
   return value;
  }).finally(()=>{if(this.pending.get(key)===promise)this.pending.delete(key)});
  this.pending.set(key,promise);
  return promise;
 }
}
