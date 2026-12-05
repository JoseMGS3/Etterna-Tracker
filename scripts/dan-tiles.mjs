// 4K Rice tile assignment; execute the pinned upstream functions, not a
// reimplementation of their bucketing model. MIT upstream:
// https://github.com/aleju03/mania-hub/blob/ed96e5341fa5d73d13dbccbb2556c1aedee14a68/LICENSE
import {execFileSync} from "node:child_process";
import {stripTypeScriptTypes} from "node:module";
import assert from "node:assert/strict";

const REV="ed96e5341fa5d73d13dbccbb2556c1aedee14a68";
export const TILE_POLICY="upstream_4k_rice_tiles_v1";

// Whole declarations from the immutable Git object. Keep the dependency
// subset small: no database, web/backend imports or native npm packages.
const slices=[
  ["algorithms/ln/workload.ts",[[5,5]]],
  ["algorithms/dan-estimator/ln.ts",[[246,252]]],
  ["algorithms/dan-estimator/ln-effective.ts",[[52,56],[74,86],[93,103]]],
  ["algorithms/classification/jack-demand.ts",[[134,146]]],
  ["algorithms/player/skill-ratings.ts",[[24,33],[41,45],[60,102],[701,705],
    [727,775],[934,950],[1207,1246]]],
  ["algorithms/player/dan-clears.ts",[[12,20],[100,131],[720,833],[919,1078]]],
];

// Adapter of the 4K fields read by chartSkillInfoFromAnalysisRow.
// Base analysis is deliberately separate from played-rate MSD values.
// Omit 7K-only fields; do not synthesize unavailable motion or clusters.
const adapter=`
export function riceTiles(base,played,rate,length) {
  const patternScores=new Map();
  for (const hit of base.patterns) {
    const id=String(hit?.id ?? "");
    if (id) patternScores.set(id,Math.max(patternScores.get(id) ?? 0,Number(hit?.score ?? 0)));
  }
  const chordjackScore=patternScores.get("chordjack") ?? 0;
  const jackScore=patternScores.get("jack") ?? 0;
  const jackShare=clusterShare(base,JACK_CLUSTERS);
  const vetoesTech=jackVetoesTech(4,chordjackScore,jackScore,jackShare);
  const rawLnRatio=Number(base.lnRatio);
  const lnRatio=Number.isFinite(rawLnRatio)?Math.max(0,Math.min(1,rawLnRatio)):null;
  const chartReadsLn=chartIsLn(4,{lnRatio,lnEffectiveRatio:readShare(base.lnEffectiveRatio)})===true;
  const category=base.clusterCategory;
  const hasCategory=typeof category==="string" && category.trim()!=="";
  const techCategory=hasCategory?TECH_CLUSTER_CATEGORY.test(category):null;
  const isTech=chartIsTech(4,patternScores.get("tech")??0,vetoesTech,techCategory,chartReadsLn);
  const isChordstream=chartIsChordstream(4,patternScores.get("chordstream")??0,clusterShare(base,CHORDSTREAM_CLUSTERS));
  const patterns=[...patternScores.entries()].filter(([id,score])=>
      id==="tech"?isTech:id==="chordstream"?isChordstream:
      score>=patternTagMinScore(id)&&!(LN_PATTERN_IDS.has(id)&&!chartReadsLn)).map(([id])=>id);
  if(isTech&&!patterns.includes("tech")) patterns.push("tech");
  const chart={
    patterns,
    jackDemand:jackDemandStands(base.jackDemand,category,base.clusters,base.motion?.miniJack,base.motion?.roll4),
    clusterBpm:weightedMeanClusterBpm(base.clusters),jackShare,
    streamShare:clusterShare(base,STREAM_CLUSTERS),techCategory,riceTiles:null,
    clusterTrill:hasCategory?TRILL_CLUSTER_CATEGORY.test(category):null,
    handstreamCluster:hasCategory?HANDSTREAM_CLUSTER_CATEGORY.test(category):null,
    jumpstreamCluster:hasCategory?JUMPSTREAM_CLUSTER_CATEGORY.test(category):null,
    handstreamEndurance:!chartReadsLn&&hasHandstreamEndurance(played.base),
    msdValues:chartReadsLn?null:played.base,
    techScore:vetoesTech?0:(patternScores.get("tech")??0),chordjackScore,
    motion:readMotionFeatures(base.motion),
    lengthSeconds:readLengthSeconds(length)
  };
  return {tiles:danSkillsetBucketsForValues(4,"rc",played.rate,chart.lengthSeconds,rate,chart),
    evidence:{patterns,jack_demand:chart.jackDemand,jack_share:jackShare,
      cluster_bpm:chart.clusterBpm,tech_score:chart.techScore,cluster_category:category??null,
      dominant_skillset:dominantSkillset(played.rate),length_seconds:chart.lengthSeconds}};
}
`;

const skillsets=["Overall","Stream","Jumpstream","Handstream","Stamina","JackSpeed","Chordjack","Technical"];
function checkedValues(v) {
  if (!v || skillsets.some(k=>typeof v[k]!=="number" || !Number.isFinite(v[k]) || v[k]<0)
      || !skillsets.slice(1).some(k=>v[k]>0)) throw Error("unresolved MinaCalc tile values");
  return v;
}

export async function loadRiceTiles(root) {
  const src=slices.map(([path,ranges])=>{
    const lines=execFileSync("git",["-C",root,"show",REV+":"+path],
      {encoding:"utf8",maxBuffer:4*1024*1024}).split(/\r?\n/);
    return ranges.map(([a,b])=>lines.slice(a-1,b).join("\n")).join("\n");
  }).join("\n")+adapter;
  const upstream=await import("data:text/javascript;base64,"+
    Buffer.from(stripTypeScriptTypes(src,{mode:"strip"})).toString("base64"));
  return (r)=>{
    const base=r.base,played=r.played;
    if(!base||!played||base.upstream_revision!==REV||played.upstream_revision!==REV||
       base.rate!==1||base.od!==played.od||!Number.isFinite(played.rate)||played.rate<=0||
       base.msd?.etternaVersion!=="0.72.3"||played.msd?.etternaVersion!=="0.72.3"||
       base.tile_base?.policy!=="upstream_lean_base_v1") throw Error("unverified tile analysis inputs");
    const evidence=base.tile_base,p=evidence.classification;
    if(p?.keyCount!==4||!Array.isArray(p.patterns)||!Array.isArray(p.clusters)||
       typeof p.jackDemand?.detected!=="boolean"||!Number.isFinite(p.lnRatio)||
       !Number.isFinite(evidence.length_seconds)||evidence.length_seconds<=0)
      throw Error("incomplete structural tile evidence");
    // Hybrid Rice-side requests are made only after the separate validated
    // target policy selects that side. Etterna has no calibrated osu SSR
    // for the hypothetical play: use exact-rate chart MSD explicitly.
    const hybridRice=r.hybrid_rice_side===true && played.category==="hybrid" &&
      played.hybrid===true && base.hybrid===true && played.rice?.family==="rice";
    if(played.primary?.family!=="rice"&&!hybridRice) throw Error("Rice-primary tile assignment required");
    const values={base:checkedValues(base.msd.values),rate:checkedValues(played.msd.values)};
    const out=upstream.riceTiles(p,values,played.rate,evidence.length_seconds);
    if(!Array.isArray(out.tiles)||!out.tiles.length||new Set(out.tiles).size!==out.tiles.length||
        out.tiles.some(t=>!["jack","tech","speed","stamina"].includes(t))) throw Error("unresolved Rice tiles");
    return {policy:TILE_POLICY,upstream_revision:REV,rate:played.rate,od:played.od,
      primary_tile:out.tiles[0],secondary_tiles:out.tiles.slice(1),
      jack_damping:out.tiles[0]==="jack",evidence:out.evidence,
      values_policy:"etterna_chart_msd_at_exact_rate_v1",
      player_dan_credit:null,credit_eligible:false};
  };
}

export function selfTestRiceTiles(classify) {
  const values=Object.fromEntries(skillsets.map(k=>[k,10]));
  const base={rate:1,od:8,upstream_revision:REV,primary:{family:"rice"},
    msd:{etternaVersion:"0.72.3",values:{...values,Stream:25}},
    tile_base:{policy:"upstream_lean_base_v1",length_seconds:120,
      classification:{keyCount:4,lnRatio:0,lnEffectiveRatio:0,patterns:[],clusters:[],
        jackDemand:{detected:false,reasons:[]}}}};
  assert.equal(classify({base,played:base}).primary_tile,"speed");
  const jack={...base,tile_base:{...base.tile_base,classification:{...base.tile_base.classification,
    jackDemand:{detected:true,reasons:["dense_chords"]}}}};
  const result=classify({base:jack,played:jack});
  assert.equal(result.primary_tile,"jack");
  assert.equal(result.jack_damping,true);
  assert.equal(result.player_dan_credit,null);
  const speedjack={...base,tile_base:{...base.tile_base,classification:{...base.tile_base.classification,
    patterns:[{id:"speedjack",score:.8}]}}};
  assert.equal(classify({base:speedjack,played:speedjack}).primary_tile,"jack");
  const played={...base,rate:1.5,msd:{...base.msd,values:{...values,Technical:25}}};
  assert.equal(classify({base,played}).primary_tile,"tech");
  const stamina={...base,msd:{...base.msd,values:{...values,Handstream:24,Stamina:25}}};
  assert.equal(classify({base:stamina,played:stamina}).primary_tile,"stamina");
  assert.throws(()=>classify({base:{...base,tile_base:null},played:base}),/unverified/);
  assert.throws(()=>classify({base,played:{...played,od:9}}),/unverified/);
  assert.throws(()=>classify({base,played:{...played,primary:{family:"ln"}}}),/Rice-primary/);
}
