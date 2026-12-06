/** Bounded concurrency, shared consumers and cancellation before dispatch. */
type Job<T>={key:string;load:()=>Promise<T|null>;resolve:(v:T|null)=>void;promise:Promise<T|null>;users:number;started:boolean;priority:number};
export class ArtQueue<T>{
 private jobs=new Map<string,Job<T>>();
 private waiting:Job<T>[]=[];
 private running=0;
 private limit:number;
 constructor(limit=2){this.limit=limit}
 request(key:string,load:()=>Promise<T|null>,priority=0){
  let job=this.jobs.get(key);
  if(!job){
   let resolve!:(v:T|null)=>void;
   const promise=new Promise<T|null>(r=>{resolve=r});
   job={key,load,resolve,promise,users:0,started:false,priority};
   this.jobs.set(key,job);this.waiting.push(job);
  }
  const current=job;current.users++;current.priority=Math.max(current.priority,priority);
  this.pump();
  let released=false;
  return {promise:current.promise,release:()=>{
   if(released)return;released=true;current.users--;
   if(!current.started&&current.users===0){
    this.waiting=this.waiting.filter(j=>j!==current);
    if(this.jobs.get(key)===current)this.jobs.delete(key);
    current.resolve(null);
   }
  }};
 }
 private pump(){
  while(this.running<this.limit&&this.waiting.length){
   this.waiting.sort((a,b)=>b.priority-a.priority);
   const job=this.waiting.shift()!;
   if(!job.users)continue;
   job.started=true;this.running++;
   Promise.resolve().then(job.load).then(v=>job.resolve(v),()=>job.resolve(null)).finally(()=>{
    this.running--;if(this.jobs.get(job.key)===job)this.jobs.delete(job.key);this.pump();
   });
  }
 }
}
