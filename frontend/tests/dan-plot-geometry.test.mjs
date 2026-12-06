import test from "node:test";
import assert from "node:assert/strict";
import {W,H,L,R,T,B,timeBounds,xAt,yAt,marker,timeAt} from "../src/dan-plot-geometry.ts";
test("canvas markers stay inside SVG plot at endpoints and extreme offsets",()=>{
 const [lo,hi]=timeBounds([{note_time:1000},{note_time:-25},{note_time:4000}]);
 assert.deepEqual([lo,hi],[-25,4000]);
 for(const t of [lo,0,1000,hi])for(const offset of [-500,-180,0,180,500])for(const miss of [false,true]){
  const p=marker(t,offset,miss,lo,hi);
  assert.ok(p.x>=L&&p.x+p.size<=W-R+1e-9);
  assert.ok(p.y>=T&&p.y+p.size<=H-B+1e-9);
 }
 assert.equal(yAt(0),(T+H-B)/2);
 assert.equal(timeAt(L,lo,hi),lo);assert.equal(timeAt(W-R,lo,hi),hi);
 for(const t of [lo,0,1000,hi])assert.ok(Math.abs(timeAt(xAt(t,lo,hi),lo,hi)-t)<1e-9);
});
test("empty, single and negative-time traces have nonzero domains",()=>{
 for(const events of [[],[{note_time:0}],[{note_time:-10}]]){
  const [lo,hi]=timeBounds(events);assert.ok(hi>lo);
 }
});
