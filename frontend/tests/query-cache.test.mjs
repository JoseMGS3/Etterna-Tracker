import test from "node:test";
import assert from "node:assert/strict";
import {QueryCache} from "../src/query-cache.ts";
test("cache joins in-flight requests, hits, expires and invalidates by publication",async()=>{
 let time=0,calls=0;
 const c=new QueryCache(2,1024,100,()=>time);
 const load=async()=>++calls;
 c.publication("a");
 const [a,b]=await Promise.all([c.run("plays",{a:1,b:2},load),c.run("plays",{b:2,a:1},load)]);
 assert.equal(a,b);assert.equal(calls,1);
 assert.equal(await c.run("plays",{a:1,b:2},load),1);
 time=101;assert.equal(await c.run("plays",{a:1,b:2},load),2);
 c.publication("b");assert.equal(await c.run("plays",{a:1,b:2},load),3);
});
test("old in-flight results never populate the new publication and errors retry",async()=>{
 const c=new QueryCache();c.publication("old");let finish;
 const old=c.run("score",{key:"x"},()=>new Promise(r=>finish=r));
 await Promise.resolve();c.publication("new");
 assert.equal(await c.run("score",{key:"x"},async()=>2),2);
 finish(1);assert.equal(await old,1);
 assert.equal(await c.run("score",{key:"x"},async()=>3),2);
 await assert.rejects(c.run("score",{key:"bad"},async()=>{throw Error("offline")}));
 assert.equal(await c.run("score",{key:"bad"},async()=>4),4);
});
test("live file and runtime data bypass cache; entry and byte limits bound retention",async()=>{
 const c=new QueryCache(1,100,1000);c.publication("a");let calls=0;
 const load=async()=>++calls;
 for(const command of ["judgments","dan_judgments","artwork","profile","status","save","update"]){
  const a=await c.run(command,{},load),b=await c.run(command,{},load);assert.notEqual(a,b);
 }
 const a=await c.run("score",{key:"a"},load);
 await c.run("score",{key:"b"},load);
 assert.notEqual(await c.run("score",{key:"a"},load),a);
 let large=0;const big=async()=>({data:"x".repeat(1000),n:++large});
 await c.run("score",{key:"big"},big);await c.run("score",{key:"big"},big);assert.equal(large,2);
 c.publication(null);assert.notEqual(await c.run("score",{},load),await c.run("score",{},load));
});
