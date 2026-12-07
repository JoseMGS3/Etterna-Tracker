import test from "node:test";
import assert from "node:assert/strict";
import {laneMatches,manipMean} from "../src/score-hand.ts";
import {section} from "../src/plot-range.ts";
test("Total/L/D and single lane preserve physical 4K column identities",()=>{
 const lanes=[0,1,2,3];
 assert.deepEqual(lanes.filter(l=>laneMatches(l,"all")),lanes);
 assert.deepEqual(lanes.filter(l=>laneMatches(l,"left")),[0,1]);
 assert.deepEqual(lanes.filter(l=>laneMatches(l,"right")),[2,3]);
 assert.deepEqual(lanes.filter(l=>laneMatches(l,"2")),[2]);
});
test("MF is weighted by comparisons; missing hand is unavailable not zero",()=>{
 const samples=[[0,0,.1],[1,1,.3],[2,2,.6]];
 assert.equal(manipMean(samples,"left").value,20);
 assert.equal(manipMean(samples,"right").value,60);
 assert.ok(Math.abs(manipMean(samples,"all").value-100/3)<1e-12);
 assert.deepEqual(manipMean(samples.slice(0,2),"right"),{value:null,count:0});
 assert.deepEqual(manipMean(samples,"0"),{value:null,count:0});
 assert.deepEqual(manipMean([[1,0,0]],"left"),{value:0,count:1});
 const selected=section(samples,1,2,s=>s[0]);
 assert.equal(manipMean(selected,"left").value,30);
});
