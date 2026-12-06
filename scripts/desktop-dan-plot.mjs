// Read-only diagnostic trace using the same immutable Mania Hub reference
// and raw event conversion as replay-judge.mjs. No rating calculation.
import {execFileSync} from "node:child_process";
import {stripTypeScriptTypes} from "node:module";
import {readFileSync} from "node:fs";
const rev="ed96e5341fa5d73d13dbccbb2556c1aedee14a68";
const src=execFileSync("git",["-C",process.argv[2],"show",rev+":algorithms/replay-judge/mania-replay-judgement.ts"],{encoding:"utf8",maxBuffer:4*1024*1024});
const m=await import("data:text/javascript;base64,"+Buffer.from(stripTypeScriptTypes(src,{mode:"strip"})).toString("base64"));
const r=JSON.parse(readFileSync(0,"utf8"));
const rules=m.getManiaReplayRuleset(false,r.chart_category==="rice"?[]:["SV2"],false,r.rate);
const windows=m.getManiaReplayHitWindows(r.od,rules);
const notes=r.notes.map(([column,time,tail])=>({column,time,endTime:tail??time,isHold:tail!=null}));
let state=0,last=-Infinity;
const frames=r.events.map(e=>{
 const time=(e.song_seconds+r.global_offset*r.rate)*1000;
 if(!Number.isFinite(time)||time<last||Boolean(state&(1<<e.column))===e.is_press)throw Error("Invalid input sequence");
 state=e.is_press?state|(1<<e.column):state&~(1<<e.column);last=time;
 return {time,keyState:state};
});
if(state!==0)throw Error("Unreleased input");
const end=notes.reduce((v,n)=>Math.max(v,n.endTime),-Infinity);
const segments=m.buildReplaySegments(frames,4,Math.max(last,end+windows.miss*1.5));
const result=m.simulateManiaReplayJudgements(notes,segments,4,windows,rules.accuracyMode,{speedMultiplier:r.rate,legacyReplayFrameRounding:false});
const counts=[0,0,0,0,0,0,0],events=[];
for(const e of result.events){
 if(e.judgment==null||e.judgment===0)continue;
 const n=notes[e.noteIndex],s=result.noteStates[e.noteIndex];
 counts[e.judgment]++;
 events.push({index:e.noteIndex,kind:e.part,judgment:e.judgment,offset:e.offsetMs,time:e.time,
   note_time:e.part==="hold-tail"||e.part==="hold-combined"?n.endTime:n.time,
   head_offset:s.headOffsetMs,tail_offset:n.isHold?s.tailOffsetMs:null,
   release_time:n.isHold?s.releaseTime:null,tail_time:n.isHold?n.endTime:null,
   timeout:s.stableHeldOkTimeout===true,held_at_timeout:s.stableTailWasHeldAtJudgement===true,
   body_break:s.bodyBreakTime??null});
}
console.log(JSON.stringify({revision:rev,mode:rules.accuracyMode,counts,windows,
 accuracy_v1:m.calculateReplayAccuracy(counts,"stable"),accuracy_v2:m.calculateReplayAccuracy(counts,"stable-scorev2"),events}));
