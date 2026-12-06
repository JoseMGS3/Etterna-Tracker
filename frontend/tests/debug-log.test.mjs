import test from "node:test";
import assert from "node:assert/strict";
import {debugSnapshot,setDebugEnabled,debugLog,debugRequest,debugResponse,clearDebug,MAX_DEBUG_ENTRIES} from "../src/debug-log.ts";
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
