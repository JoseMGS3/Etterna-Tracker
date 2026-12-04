// Phase 4G: execute actual pinned upstream TypeScript functions on already
// verified local clear evidence. No imitation of the upstream aggregation.
// The adapters substitute Etterna ChartKeys and pre-validated tiles for
// osu beatmap ids/SSR/catalog data. Numeric parity, not osu ingestion parity.
import {execFileSync} from "node:child_process";
import {stripTypeScriptTypes} from "node:module";
import {readFileSync} from "node:fs";
import {createHash} from "node:crypto";
import assert from "node:assert/strict";

const REV="ed96e5341fa5d73d13dbccbb2556c1aedee14a68";
const slices=[
  ["algorithms/player/dan-credit.ts",[[3,168]]],
  ["algorithms/player/dan-clears.ts",[[22,49],[165,192],[226,241],[435,709],[720,751],[891,918]]],
  ["algorithms/player/skill-ratings.ts",[[257,259],[1093,1093],[1136,1139]]],
];
const adapter=`
const INVERSE_MOD_VARIANT="IN";
const LN_SKILLSET_IDS=[]; // global LN only; no LN tiles requested
function danTableCeilingFor(side,keyCount){if(keyCount!==4)throw Error("4K only");return side==="ln"?17.5:null;}
function danTableFloorFor(side,keyCount){if(keyCount!==4)throw Error("4K only");return .5;}
// Labels deliberately excluded from upstream numeric comparison: user uses
// Mania Tracker's integer-start bands instead of Mania Hub's centered bands.
function chartDanLabel(rawDan,side,keyCount){return String(rawDan);}
function danSkillsetBucketsForClear(buckets,clear,chart){
  // Phase 3 verified the actual upstream tile algorithm. Secondary speed
  // already removed where required. No recomputation from fake osu SSR.
  return clear.play.tiles.map(id=>buckets.find(b=>b.id===id));
}
export {danFromClears};
`;
export async function loadReference(root) {
  const src=slices.map(([path,ranges])=>{
    const lines=execFileSync("git",["-C",root,"show",REV+":"+path],
      {encoding:"utf8",maxBuffer:4*1024*1024}).split(/\r?\n/);
    return ranges.map(([a,b])=>lines.slice(a-1,b).join("\n")).join("\n");
  }).join("\n")+adapter;
  return import("data:text/javascript;base64,"+Buffer.from(stripTypeScriptTypes(src,{mode:"strip"})).toString("base64"));
}

const key=c=>c.play.identity+"|"+c.side;
const near=(a,b)=>Math.abs(a-b)<=1e-10;

export function verifyReport(ref,report) {
  assert.equal(report.upstream_revision,REV);
  const candidates=report.candidate_clears;
  const ids=new Map([...new Set(candidates.map(c=>c.chart_key))].sort().map((v,i)=>[v,i+1]));
  const infos=new Map();
  const input=candidates.map(c=>{
    const beatmapId=ids.get(c.chart_key);
    if(infos.has(beatmapId)) assert.equal(infos.get(beatmapId).chartFamily,c.family_key);
    infos.set(beatmapId,{chartFamily:c.family_key});
    assert.equal(c.played_rate,c.rate);
    const bar=ref.danClearBarFor(c.side,4,c.chart_dan);
    assert.equal(bar.accuracy,c.bar);assert.equal(bar.currency,c.currency);
    assert.ok(c.od>=ref.danOdFloorFor(ref.danMinOdFor(4,c.side),{odRanked:false}));
    const credit=ref.creditedDanFor(c.chart_dan,c.accuracy,bar.accuracy,c.side,4,{primaryTile:c.tiles[0]});
    assert.ok(credit!=null&&near(credit,c.credited_dan),"credit mismatch "+c.score_key);
    return {play:{beatmapId,keyCount:4,rate:c.rate,inverse:false,identity:c.score_key,tiles:c.tiles},
      side:c.side,chartDan:c.chart_dan,creditedDan:credit,accuracy:c.accuracy,bar:c.bar,currency:c.currency,
      hybridSecondary:c.role==="secondary"};
  });
  const compareVerdict=(a,b,where)=>{
    if(a==null||b==null){assert.equal(a??null,b??null,where);return;}
    assert.equal(a.rawDan,b.raw_dan,where+" raw");
    assert.equal(a.clears,b.clears,where+" clears");
    assert.deepEqual(a.clearWindow,b.clear_window,where+" window");
    assert.equal(Boolean(a.beyondTable),Boolean(b.beyond_table),where+" ceiling");
  };
  const compareRatings=(list,ratings,where)=>{
    const selected=ref.selectDanRatingClears(list,infos);
    for(const side of ["rc","ln"]){
      const sideList=selected.filter(c=>c.side===side);
      const v=ref.danSideFromClears(4,side,sideList,infos,[]);
      compareVerdict(v,ratings[side],where+" "+side);
      if(side==="rc"&&v){
        compareVerdict(ref.danFromClears(sideList,side,4,infos),ratings[side].global_clear_window_verdict,where+" global");
        for(const t of ["jack","tech","speed","stamina"])
          compareVerdict(v.skillsets?.[t],ratings[side].skillsets[t],where+" "+t);
      }
    }
    return selected;
  };
  const selected=compareRatings(input,report.ratings,"current");
  assert.deepEqual(selected.map(key),report.selected_clears.map(c=>c.score_key+"|"+c.side),"selected clear identities");
  // Check every historical date against the original aggregation with all
  // earlier candidates, not just the final winners.
  const dates=new Map(candidates.map(c=>[c.score_key+"|"+c.side,c.date_time]));
  let historyPoints=0;
  for(const point of report.history.points){
    const list=input.filter(c=>typeof dates.get(key(c))==="string"&&dates.get(key(c)).slice(0,10)<=point.date);
    const kept=compareRatings(list,point.ratings,point.date);
    assert.equal(kept.length,point.selected_side_clears);
    assert.equal(createHash("sha256").update(kept.map(key).join("\n")).digest("hex"),point.selection_sha256,point.date+" selected clear identities");
    historyPoints++;
  }
  return {policy:"pinned_upstream_numeric_parity_v1",upstream_revision:REV,
    candidate_credits_checked:input.length,selected_clears_checked:selected.length,
    historical_selection_digests_checked:historyPoints,
    historical_points_checked:historyPoints,current_ratings_checked:6,
    exact_numeric_parity:true,labels_intentionally_different:true,
    scope:"verified_local_clear_inputs_no_osu_catalog_or_course_claim"};
}

export function selfTest(ref) {
  let n=0;
  for(const side of ["rc","ln"])for(const tile of ["jack","tech"]){
    const bar=ref.danClearBarFor(side,4,10).accuracy;
    assert.equal(ref.creditedDanFor(10,.909,bar,side,4,{primaryTile:tile}),null);
    assert.equal(ref.creditedDanFor(10,bar,bar,side,4,{primaryTile:tile}),10);
    assert.ok(near(ref.creditedDanFor(10,1,bar,side,4,{primaryTile:tile}),10+(side==="ln"?.7:tile==="jack"?.75:1.5)));
    n+=3;
  }
  return n;
}
const [root,path]=process.argv.slice(2);
if(!root)throw Error("Usage: node scripts/player-dan-reference.mjs <pinned upstream checkout> <player-dan JSON|--self-test>");
const ref=await loadReference(root);
const checks=selfTest(ref);
console.log(JSON.stringify(path==="--self-test"?{self_tests:checks,upstream_revision:REV}:
  {...verifyReport(ref,JSON.parse(readFileSync(path,"utf8"))),self_tests:checks},null,2));
