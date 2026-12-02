// Independent Node/V8 host for the pinned Mania Tracker WASM and original TS vibro code.
// Node >=22.13. No network, no npm install, no production endpoint.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { stripTypeScriptTypes } from "node:module";
import { execFileSync, spawnSync } from "node:child_process";
const REV = "ed96e5341fa5d73d13dbccbb2556c1aedee14a68";
const SKILLS = ["Overall","Stream","Jumpstream","Handstream","Stamina","JackSpeed","Chordjack","Technical"];
const RATES = [.75,1,1.2,1.5,2];
const GOALS = [.8001,.85,.9,.93,.95,.965,.97,.98,.99,.9975];
const [upstreamArg, engineArg, reportPath] = process.argv.slice(2);
if (!upstreamArg || !engineArg) {
  console.error("Usage: node scripts/validate-ssr.mjs <pinned mania-hub checkout> <worker exe> [import-report.json]");
  process.exit(2);
}
const root = path.resolve(upstreamArg), engine = path.resolve(engineArg);
const revision = execFileSync("git", ["-C",root,"rev-parse","HEAD"], {encoding:"utf8"}).trim();
if (revision !== REV) throw Error("Reference checkout must be pinned to " + REV);
const files = ["chart/beatmap","vibro/sections","vibro/motion","classification/dan-eligibility"];
const wasmPath = "algorithms/dan-calc/crates/leoblack-ett/minacalc/minaclac-72.3.wasm";
for (const file of [...files.map(f=>"algorithms/"+f+".ts"),wasmPath]) {
  const diff = execFileSync("git",["-C",root,"diff","HEAD","--",file],{encoding:"utf8"});
  if (diff) throw Error("Modified reference source: "+file);
}
const tmp = fs.mkdtempSync(path.join(os.tmpdir(),"etterna-parity-"));
try {
  // Only Prism's declaration lacks a JS implementation in the public tree;
  // 4K never selects Prism. All other vibro logic is the original TS.
  for (const file of files) {
    const dest = path.join(tmp,file+".mjs");
    fs.mkdirSync(path.dirname(dest),{recursive:true});
    const src=fs.readFileSync(path.join(root,"algorithms",file+".ts"),"utf8");
    // These four upstream modules contain only erasable TypeScript syntax.
    // Node 26 removed transform mode; strip works on both Node 22 and 26.
    fs.writeFileSync(dest,stripTypeScriptTypes(src,{mode:"strip"})
      .replace(/(from\s*["'])(\.\.?\/[^"']+)(["'])/g,"$1$2.mjs$3"));
  }
  fs.mkdirSync(path.join(tmp,"msd"),{recursive:true});
  fs.writeFileSync(path.join(tmp,"msd/prism.mjs"),
    "export function usesPrism(k){if(k!==4)throw Error('4K only');return false;}");
  const {parseManiaBeatmap} = await import(pathToFileURL(path.join(tmp,"chart/beatmap.mjs")));
  const {prepareVibroChart,conservativeVibroAccuracy} = await import(pathToFileURL(path.join(tmp,"vibro/sections.mjs")));
  const module = await WebAssembly.compile(fs.readFileSync(path.join(root,wasmPath)));
  let e, clean;
  const env = ["USER=web_user","LOGNAME=web_user","PATH=/","PWD=/","HOME=/home/web_user","LANG=en_US.UTF-8","_=./this.program"];
  const data = () => new DataView(e.m.buffer);
  const put = (p,v) => data().setUint32(p,v,true);
  const unexpected = name => () => {throw Error("Unhandled WASM import "+name);};
  async function init() {
    e = (await WebAssembly.instantiate(module,{a:{
      a:(fd,p,n,out)=>{if(fd<0||fd>2)return 8;let size=0;for(let i=0;i<n;i++)size+=data().getUint32(p+8*i+4,true);put(out,size);return 0;},
      b:unexpected("abort"),c:unexpected("cxa_throw"),d:n=>e.q(n+16)+16,
      e:(p,b)=>{let off=0;for(let i=0;i<env.length;i++){let bytes=Buffer.from(env[i]+"\0");put(p+4*i,b+off);new Uint8Array(e.m.buffer).set(bytes,b+off);off+=bytes.length;}return 0;},
      f:(p,b)=>{put(p,env.length);put(b,env.reduce((n,x)=>n+Buffer.byteLength(x)+1,0));return 0;},
      g:fd=>fd>=0&&fd<=2?0:8,h:unexpected("fd_read"),
      i:n=>{try{let delta=Math.ceil(((n>>>0)-e.m.buffer.byteLength)/65536);if(delta>0)e.m.grow(delta);return 1;}catch{return 0;}},
      j:(dest,src,n)=>{new Uint8Array(e.m.buffer).copyWithin(dest,src,src+n);return dest;},
      k:fd=>fd>=0&&fd<=2?70:8,l:unexpected("strftime")
    }})).exports;
    e.n();
    clean = new Uint8Array(e.m.buffer).slice();
  }
  await init();
  function solve(notes,rate,goal) {
    const rows=new Map();
    for(const n of notes) rows.set(n.time,(rows.get(n.time)||0)|(1<<n.column));
    const times=[...rows.keys()].sort((a,b)=>a-b);
    if(times.length<=1)return SKILLS.map(()=>0);
    const shift=Math.max(0,-times[0]);
    const mem=new Uint8Array(e.m.buffer);mem.fill(0);mem.set(clean);
    const a=e.q(times.length*4),b=e.q(times.length*4),c=e.q(32);
    new Uint32Array(e.m.buffer,a,times.length).set(times.map(t=>rows.get(t)));
    new Float32Array(e.m.buffer,b,times.length).set(times.map(t=>(t+shift)/1000));
    if(!e.o(4,rate,goal,a,b,times.length,c))throw Error("Reference WASM failed");
    const out=Array.from(new Float32Array(e.m.buffer,c,8),v=>Number.isFinite(v)?v:0);
    for(const p of [a,b,c])e.r(p);
    return out;
  }
  const textOf=notes=>"osu file format v14\n[General]\nMode:3\n[Difficulty]\nCircleSize:4\nOverallDifficulty:9\n[TimingPoints]\n0,500,4,2,0,100,1,0\n[HitObjects]\n"+
    notes.map(([c,h,t])=>[64+c*128,192,h,t!==null&&t>h?128:1,0,t!==null&&t>h?t+":0:0:0:0:":"0:0:0:0:"].join(",")).join("\n")+"\n";
  const fixtures=[];
  function fixture(name, make) {
    const notes=[];for(let i=0;i<240;i++)for(const [c,t,d] of make(i))notes.push([c,t,d==null?null:t+d]);
    fixtures.push({name,notes,text:textOf(notes)});
  }
  fixture("stream",i=>[[i%4,i*105,null]]);
  fixture("jumpstream",i=>[[i%4,i*95,null],...(i%2===0?[[(i+2)%4,i*95,null]]:[])]);
  fixture("handstream",i=>[[i%4,i*110,null],[(i+1)%4,i*110,null],...(i%3===0?[[(i+2)%4,i*110,null]]:[])]);
  fixture("jack",i=>[[Math.floor(i/6)%4,i*105,null]]);
  fixture("chordjack",i=>[[Math.floor(i/4)%2,i*130,null],[2+Math.floor(i/4)%2,i*130,null]]);
  fixture("technical",i=>[[[0,2,1,3,0,1,3][i%7],i*100+(i%3)*10,null]]);
  fixture("LN",i=>[[i%4,i*125,280]]);
  fixture("hybrid",i=>[[i%4,i*120,i%2?null:300]]);
  fixture("vibro",i=>[[0,i*25,null],[1,i*25,null],[2,i*25,null],[3,i*25,null]]);
  fixture("mixed-vibro",i=>[[i%4,i<180?i*105:180*105+(i-180)*25,null],...(i>=180?[[ (i+2)%4,180*105+(i-180)*25,null]]:[])]);
  // The upstream adjusted branch needs >=300 retained notes and >=20s
  // retained active time, with a small localized burst. The earlier
  // 240-row fixtures could not reliably satisfy those gates.
  const localBurst=[];
  for(let i=0;i<500;i++)localBurst.push([i%4,i*150,null]);
  for(let i=0;i<30;i++)localBurst.push([0,75000+i*50,null]);
  for(let i=0;i<500;i++)localBurst.push([i%4,76500+i*150,null]);
  fixtures.push({name:"localized-jack-burst",notes:localBurst,text:textOf(localBurst)});
  const syntheticCount=fixtures.length;
  if(reportPath) {
    const report=JSON.parse(fs.readFileSync(reportPath,"utf8"));
    const charts=Object.entries(report.charts||{});
    if(!charts.length||charts.some(([,v])=>!Array.isArray(v.notes)))throw Error("Use a full import report WITHOUT --ssr");
    // Spread the eight real cases across formats and hold proportions.
    const bins=new Map();
    for(const item of charts.sort(([a],[b])=>a.localeCompare(b))){
      const v=item[1], share=v.notes.filter(n=>n[2]!=null&&n[2]>n[1]).length/Math.max(1,v.notes.length);
      const bin=v.format+":"+(share<.1?"rice":share<.45?"mixed":"hold");
      if(!bins.has(bin))bins.set(bin,[]);
      bins.get(bin).push(item);
    }
    const chosen=[];
    while(chosen.length<8&&[...bins.values()].some(b=>b.length)){
      for(const b of bins.values())if(b.length&&chosen.length<8)chosen.push(b.shift());
    }
    for(const [key,v] of chosen) {
      let text=textOf(v.notes);
      if(v.format==="osu"&&fs.existsSync(v.path))text=fs.readFileSync(v.path,"utf8");
      fixtures.push({name:key,notes:v.notes,text});
    }
  }
  const requests=fixtures.flatMap(f=>RATES.map(rate=>({f,rate,notes:f.notes,goals:GOALS})));
  const worker=spawnSync(engine,[],{input:requests.map(({notes,rate,goals})=>JSON.stringify({notes,rate,goals})).join("\n")+"\n",
    encoding:"utf8",maxBuffer:64*1024*1024});
  if(worker.error||worker.status!==0)throw Error("Worker failed: "+(worker.error||worker.stderr));
  const actual=worker.stdout.trim().split(/\r?\n/).map(JSON.parse);
  if(actual.length!==requests.length)throw Error("Worker response count mismatch");
  let compared=0,maxError=0,failures=[],statuses={},syntheticStatuses={};
  const canonical=notes=>notes.map(n=>[n.column,n.time,n.isHold&&n.endTime>n.time?n.endTime:null])
    .sort((a,b)=>a[0]-b[0]||a[1]-b[1]||(a[2]??-Infinity)-(b[2]??-Infinity));
  const asMap=notes=>notes.map(([column,time,tail])=>({column,time,isHold:tail!=null&&tail>time,endTime:tail??time}));
  for(let k=0;k<requests.length;k++) {
    const {f,rate}=requests[k], result=actual[k], map=parseManiaBeatmap(f.text);
    const id=f.name+" @ "+rate;
    if(map.keyCount!==4)throw Error("Non-4K reference: "+id);
    if(JSON.stringify(canonical(map.notes))!==JSON.stringify(canonical(asMap(f.notes)))) {
      failures.push({id,kind:"geometry mismatch"});continue;
    }
    if(result.version!=="0.72.3"||!Array.isArray(result.rows)||result.rows.length!==GOALS.length) {
      failures.push({id,kind:"worker error",result});continue;
    }
    const prepared=prepareVibroChart(f.text,rate,map), a=prepared.analysis;
    statuses[a.status]=(statuses[a.status]||0)+1;
    if(k<syntheticCount*RATES.length)syntheticStatuses[a.status]=(syntheticStatuses[a.status]||0)+1;
    const adjusted=parseManiaBeatmap(prepared.osuText).notes;
    const cache=new Map();
    function at(notes,g,flag) {
      const key=flag+":"+g;
      if(!cache.has(key))cache.set(key,solve(notes,rate,g));
      return cache.get(key);
    }
    for(let i=0;i<GOALS.length;i++){
      const raw=GOALS[i],r=result.rows[i];
      const g=a.status==="adjusted"?conservativeVibroAccuracy(raw,a.judgementShare):raw;
      const use=a.status==="adjusted"&&g>0;
      const goal=Math.round(Math.min(.9975,use?g:raw)*10000)/10000;
      if(r.error||r.extrapolation_fallback||r.vibro_status!==a.status||
        r.vibro_adjusted!==use||Math.abs(r.vibro_judgement_share-a.judgementShare)>1e-8||r.goal!==goal){
        failures.push({id,raw,kind:"goal/vibro mismatch",expected:{goal,status:a.status,share:a.judgementShare,adjusted:use},actual:r});continue;
      }
      const notes=use?adjusted:map.notes;
      const cap=at(notes,Math.min(goal,.965),use);
      let expected=cap;
      if(goal>.965){
        const base=at(notes,.93,use);
        expected=cap.map((v,j)=>base[j]>0&&v>base[j]?v*Math.pow(Math.min(v/base[j],1.2),(goal-.965)/(.965-.93)):v);
      }
      for(let j=0;j<SKILLS.length;j++){
        const name=SKILLS[j], got=r.values?.[name], diff=Math.abs(got-expected[j]);
        if(!Number.isFinite(diff)||diff>0.01)failures.push({id,raw,skill:name,expected:expected[j],actual:got});
        if(Number.isFinite(diff))maxError=Math.max(maxError,diff);
        compared++;
      }
    }
  }
  for(const status of ["clean","adjusted","excluded"])if(!syntheticStatuses[status])failures.push({kind:"missing synthetic vibro coverage",status});
  console.log(JSON.stringify({revision:REV,charts:fixtures.length,syntheticCharts:syntheticCount,realCharts:fixtures.length-syntheticCount,requests:requests.length,
    expectedValues:requests.length*GOALS.length*8,compared,maxError,statuses,syntheticStatuses,failures},null,2));
  if(failures.length||compared!==requests.length*GOALS.length*8)process.exitCode=1;
} finally {fs.rmSync(tmp,{recursive:true,force:true});}
