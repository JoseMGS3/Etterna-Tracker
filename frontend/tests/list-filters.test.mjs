import test from "node:test";
import assert from "node:assert/strict";
import {playFilters,chartFilters,readFilters,writeFilters,PLAY_KEY,CHART_KEY} from "../src/list-filters.ts";
test("independent tabs and charts restore persisted filters",()=>{
 const memory=new Map();
 globalThis.localStorage={getItem:k=>memory.get(k)??null,setItem:(k,v)=>memory.set(k,v)};
 const p=playFilters({top:{sort:"dan",direction:"asc"},rated:{sort:"ssr",skill:"JackSpeed",query:"song"},dan:{side:"ln"}});
 writeFilters(PLAY_KEY,p);
 writeFilters(CHART_KEY,chartFilters({sort:"title",direction:"asc",played:"unplayed",query:"pack"}));
 assert.deepEqual(playFilters(readFilters(PLAY_KEY)),p);
 assert.equal(p.top.sort,"dan");assert.equal(p.rated.skill,"JackSpeed");assert.equal(p.dan.side,"ln");
 assert.equal(p.tracked.direction,"desc");
 assert.deepEqual(chartFilters(readFilters(CHART_KEY)),{sort:"title",direction:"asc",played:"unplayed",query:"pack",skill:"Overall"});
});
test("invalid data falls back to valid defaults",()=>{
 assert.equal(playFilters({top:{sort:"date",direction:"bad"}}).top.sort,"ssr");
 assert.equal(playFilters({rated:{skill:"invalid"}}).rated.skill,"Overall");
 assert.equal(chartFilters({played:"bad",sort:"bad"}).played,"all");
 assert.equal(chartFilters(null).sort,"msd");
});
