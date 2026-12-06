import test from "node:test";
import assert from "node:assert/strict";
import {debugSnapshot,setDebugEnabled,debugLog,debugRequest,debugResponse,clearDebug,MAX_DEBUG_ENTRIES,formatDebugEntry,playerUnratedReason} from "../src/debug-log.ts";
test("debug logging is opt-in, bounded and strips replay/artwork payloads",()=>{
 setDebugEnabled(false);debugLog("ignored",{});assert.equal(debugSnapshot().entries.length,0);
 setDebugEnabled(true);
 debugResponse(debugRequest("dan_judgments",{score_key:"S1",side:"rc"}),{mode:"stable",complete:true,events:[{private_replay:1}]});
 const entry=debugSnapshot().entries.at(-1);
 assert.equal(entry.data.result.mode,"stable");assert.equal(entry.data.result.events,1);
 assert.ok(!JSON.stringify(entry).includes("private_replay"));
 debugResponse(debugRequest("artwork",{}),"large-base64");assert.equal(debugSnapshot().entries.at(-1),entry);
 for(let i=0;i<MAX_DEBUG_ENTRIES+10;i++)debugLog("entry",{i});
 assert.equal(debugSnapshot().entries.length,MAX_DEBUG_ENTRIES);
 const pending=debugRequest("score",{});clearDebug();debugResponse(pending,{score_key:"old"});assert.equal(debugSnapshot().entries.length,0);
 setDebugEnabled(false);assert.equal(debugSnapshot().entries.length,0);
});

test("native console formatting bounds diagnostics and preserves valid Unicode",()=>{
 const entry={id:1,time:"2026-12-06T00:00:00.000Z",level:"info",label:"score",data:{chart_key:"X1"}};
 assert.match(formatDebugEntry(entry),/\[INFO\] score.*X1/);
 const long=formatDebugEntry({...entry,data:"😀".repeat(10000)});
 assert.ok(long.length<=12000);
 assert.ok(long.endsWith("…"));
 assert.equal(Buffer.from(long,"utf8").toString("utf8"),long);
});

test("normal view preserves actionable unrated reasons but not pipeline diagnostics",()=>{
 assert.equal(playerUnratedReason(["source_candidate_failure","below_bar"]),"No eligible Dan rating");
 assert.equal(playerUnratedReason(["diagnostic_simulated","Below the minimum Dan credit accuracy"]),"Below the minimum Dan credit accuracy");
});
