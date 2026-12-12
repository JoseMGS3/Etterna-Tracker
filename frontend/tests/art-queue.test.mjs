import test from "node:test";
import assert from "node:assert/strict";
import {ArtQueue} from "../src/art-queue.ts";
test("cancels abandoned queued work, shares consumers and prioritizes backgrounds",async()=>{
 const q=new ArtQueue(1),calls=[];let finish;
 const a=q.request("a",()=>new Promise(r=>{finish=r;calls.push("a")}));
 const b=q.request("b",async()=>{calls.push("b");return "b"});
 const c=q.request("c",async()=>{calls.push("c");return "c"});
 const shared=q.request("c",async()=>{throw Error("duplicate")});
 const d=q.request("d",async()=>{calls.push("d");return "d"},1);
 b.release();c.release();
 assert.equal(await b.promise,null);
 await Promise.resolve();finish("a");await a.promise;
 assert.equal(await d.promise,"d");assert.equal(await shared.promise,"c");
 assert.deepEqual(calls,["a","d","c"]);
});
