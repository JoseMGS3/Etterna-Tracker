import test from "node:test";
import assert from "node:assert/strict";
import {W,H,L,R,T,B,timeBounds,xAt,yAt,marker,timeAt,rasterMarker,hasSelection,finishSelection} from "../src/dan-plot-geometry.ts";
import {rasterSize,rasterRect} from "../src/plot-raster.ts";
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
test("HiDPI raster follows CSS dimensions and keeps markers within physical plot bounds",()=>{
 assert.deepEqual(rasterSize(1000,250,2),{width:2000,height:500});
 assert.deepEqual(rasterSize(380,100,1.5),{width:570,height:150});
 const large=rasterSize(100000,100000,3);
 assert.ok(large.width<=4096&&large.height<=4096&&large.width*large.height<=8388608);
 for(const [width,height] of [[760,200],[1500,395],[570,150],[2000,500]]){
  for(const time of [0,1000,2000])for(const offset of [-999,0,999])for(const miss of [false,true]){
   const r=rasterMarker(marker(time,offset,miss,0,2000),width,height);
   for(const v of Object.values(r))assert.ok(Number.isInteger(v));
   assert.ok(r.x>=Math.ceil(L*width/W)&&r.x+r.width<=Math.floor((W-R)*width/W));
   assert.ok(r.y>=Math.ceil(T*height/H)&&r.y+r.height<=Math.floor((H-B)*height/H));
   assert.ok(r.width>0&&r.height>0);
  }
 }
});
test("click clears a selected section, focuses only when full range, reverse drag selects",()=>{
 assert.equal(hasSelection([0,100],0,100),false);
 assert.deepEqual(finishSelection(40,40,[20,70],0,100,true),{action:"clear",range:[0,100]});
 assert.deepEqual(finishSelection(40,40,[0,100],0,100,true),{action:"focus",range:[0,100]});
 assert.deepEqual(finishSelection(80,30,[20,70],0,100,false),{action:"select",range:[30,80]});
});
test("native markers retain logical positions and pixel-aligned edges at different densities",()=>{
 const W=760,H=190,L=37,R=12,T=12,B=24;
 for(const [w,h] of [[760,190],[1520,380],[1710,427],[570,142],[2280,570]]){
  for(const x of [L,380,W-R])for(const y of [T,T+5,(T+H-B)/2,H-B-5,H-B]){
   const r=rasterRect(x-1.25,y-1.25,2.5,W,H,w,h);
   for(const v of Object.values(r))assert.ok(Number.isInteger(v));
   assert.ok(r.width>=1&&r.height>=1);
   assert.ok(Math.abs((r.x+r.width/2)-x*w/W)<=1);
   assert.ok(Math.abs((r.y+r.height/2)-y*h/H)<=1);
   assert.ok(r.x>=0&&r.y>=0&&r.x+r.width<=w&&r.y+r.height<=h);
  }
 }
 assert.deepEqual(rasterRect(10,20,2.5,760,190,1520,380),{x:20,y:40,width:5,height:5});
});
