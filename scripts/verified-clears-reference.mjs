// Compare local verified credit against the exact pinned upstream course
// code, not against a second reimplementation. No registry/geometry claims
// for private catalog entries.
import {execFileSync} from "node:child_process";
import {referenceSource} from "./reference-source.mjs";
import {stripTypeScriptTypes} from "node:module";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
const rev="ed96e5341fa5d73d13dbccbb2556c1aedee14a68";
const root=process.argv[2];
if(!root)throw Error("Usage: node scripts/verified-clears-reference.mjs <upstream checkout>");
function lines(path,a,b){
  return referenceSource(root,rev,path).split(/\r?\n/).slice(a-1,b).join("\n");
}
const source=lines("algorithms/player/dan-credit.ts",3,168)+"\n"+
 lines("algorithms/player/dan-courses.ts",7,365)+"\n"+
 `const LN_LADDER_TOP=17;
function danTableLevelForLabel(){throw Error("only 4K");}
function danTableFloorFor(){return .5;}
function danTableCeilingFor(side){return side==="ln"?17.5:null;}
function danLevelForLabel(l){let n=["1","2","3","4","5","6","7","8","9","10","alpha","beta","gamma","delta","epsilon","zeta","eta","theta","iota","kappa"].indexOf(l);return n<0?null:n+1;}`;
const ref=await import("data:text/javascript;base64,"+Buffer.from(stripTypeScriptTypes(source,{mode:"strip"})).toString("base64"));
const catalog=JSON.parse(readFileSync("tracker/verified_clear_catalog.json","utf8"));
assert.equal(catalog.upstream_revision,rev);
const registered=catalog.entries.filter(e=>e.registration==="upstream_registry");
assert.deepEqual(registered.map(e=>[e.beatmap_id,e.side,e.level,e.name,e.added??null]),
 ref.listDanCourses().filter(e=>e.keyCount===4).map(e=>[e.beatmapId,e.side,e.level,e.courseName,e.added??null]));
const python=process.env.PYTHON||"python";
const fixtures=JSON.parse(execFileSync(python,["-B","-c",`
import json
from tracker.verified_clears import credit
cases=[]
for side,level in (("rc","alpha"),("ln","12")):
 for kind in ("course","practice"):
  e=dict(side=side,kind=kind,level=level)
  for i in range(9000,10001):
   a=i/10000
   cases.append(dict(entry=e,accuracy=a,result=credit(e,a)))
  for bar in (.96 if side=="rc" else .97,):
   for d in (-.02,-.01,0,.015,.02,.035):
    for eps in (-2e-9,-.5e-9,0,.5e-9,2e-9):
     a=bar+d+eps
     if 0<=a<=1: cases.append(dict(entry=e,accuracy=a,result=credit(e,a)))
print(json.dumps(cases))
`],{encoding:"utf8",maxBuffer:8*1024*1024}));
for(const {entry:e,accuracy:a,result} of fixtures){
  const course={beatmapId:1,keyCount:4,side:e.side,level:e.level,courseName:"fixture",
    ...(e.kind==="practice"?{skillset:"speed"}:{})};
  const bar=e.side==="rc"?.96:.97;
  const options={barFor:()=>({accuracy:bar,currency:e.side==="rc"?"stable":"v2"}),stableEquivalentV2BarOffset:.005};
  const out=ref.creditDanCoursePasses([{beatmapId:1,mods:[],displayed:a,stable:a,scoreV2:a,play:{isLazer:false}}],options,new Map([[1,course]]))[0];
  assert.equal(out?.rawDan??null,result?.course_raw_dan??null,JSON.stringify({e,a,result,out}));
  if(out){
    assert.equal(out.currency,result.currency);assert.equal(out.bar,result.bar);
    assert.equal(out.accuracy,result.accuracy);
    assert.equal(result.status,a+1e-9>=bar?"verified_clear":"near_clear");
  }
}
console.log(JSON.stringify({upstream_revision:rev,catalog_entries_checked:registered.length,
  credit_cases_checked:fixtures.length,exact_credit_parity:true,scope:"4K course/practice numerical credit and public course registry only"}));
