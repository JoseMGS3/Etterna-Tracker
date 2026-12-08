import test from "node:test";
import assert from "node:assert/strict";
import {emptyEta,updateEta,remainingSeconds,formatRemaining} from "../src/library-eta.ts";

const native=(done,elapsed,more={})=>({state:"running",options:{engine:"native527"},total:1000,done,elapsed_seconds:elapsed,message:"Calculating full 14-rate native MSD grids",...more});
test("ETA uses observed completed charts and excludes startup time",()=>{
 let s=native(0,20),h=updateEta(emptyEta,s,0);
 assert.equal(remainingSeconds(h,s,0),null);
 s=native(50,25);h=updateEta(h,s,5000);
 assert.equal(remainingSeconds(h,s,5000),95);
 s=native(100,30);h=updateEta(h,s,10000);
 assert.equal(remainingSeconds(h,s,10000),90);
});
test("rolling window adapts to slower work and stale progress",()=>{
 let h=updateEta(emptyEta,native(0,5),0);
 h=updateEta(h,native(500,10),5000);
 h=updateEta(h,native(520,50),45000);
 const s=native(530,55);h=updateEta(h,s,50000);
 assert.equal(remainingSeconds(h,s,50000),705);
 assert.equal(remainingSeconds(updateEta(h,s,66000),s,66000),null);
});
test("pause, restart, finish, invalid totals and no advancement suppress ETA",()=>{
 let h=updateEta(emptyEta,native(10,10),0);
 let s=native(10,15);h=updateEta(h,s,5000);
 assert.equal(remainingSeconds(h,s,5000),null);
 for(const state of ["paused","pausing","cancelled","cancelling","complete","error","starting"])
   assert.equal(remainingSeconds(updateEta(h,{...s,state},5000),{...s,state},5000),null);
 const resumed=native(1,1);
 assert.equal(updateEta(h,resumed,6000).samples.length,1);
 assert.equal(updateEta(h,native(10,16,{total:2000}),6000).samples.length,1);
 assert.equal(updateEta(h,native(0,16,{total:0}),6000).samples.length,0);
});
test("legacy cache scan is excluded, Dan rate units are measured",()=>{
 const legacy=(done,elapsed,message)=>native(done,elapsed,{options:{},message});
 let h=updateEta(emptyEta,legacy(600,8,"Checking cached combinations"),0);
 assert.equal(h.samples.length,0);
 h=updateEta(h,legacy(700,10,"Calculating missing rates"),2000);
 const s=legacy(750,15,"Calculating Dan");h=updateEta(h,s,7000);
 assert.equal(remainingSeconds(h,s,7000),25);
});
test("duration format",()=>{
 assert.equal(formatRemaining(1000),"16m 40s");
 assert.equal(formatRemaining(3661),"1h 01m 01s");
 assert.equal(formatRemaining(.1),"1s");
});
