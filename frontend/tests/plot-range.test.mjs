import test from "node:test";
import assert from "node:assert/strict";
import {section,nearest} from "../src/plot-range.ts";
test("indexed ranges and nearest preserve exhaustive filter and first tie",()=>{
 const events=Array.from({length:500},(_,i)=>({t:Math.floor(i/5)-20,i}));
 const key=e=>e.t;
 for(let a=-22;a<82;a+=3)for(let b=a;b<82;b+=7)
  assert.deepEqual(section(events,a,b,key),events.filter(e=>e.t>=a&&e.t<=b));
 for(let t=-25;t<85;t+=.5)
  assert.equal(nearest(events,t,key),events.reduce((b,e)=>b===null||Math.abs(e.t-t)<Math.abs(b.t-t)?e:b,null));
 assert.equal(nearest([],1,key),null);
});
