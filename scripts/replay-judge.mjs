// Category-selected ScoreV1/ScoreV2 diagnostic worker. Node >=22.13; no npm dependencies.
// Upstream MIT: https://github.com/aleju03/mania-hub/blob/ed96e5341fa5d73d13dbccbb2556c1aedee14a68/LICENSE
// Execute the immutable reference source directly from its Git object.
// Notes must be on the unshifted 1x song clock, milliseconds.
// Events are raw Etterna InputData seconds. Apply global offset * rate once;
// let upstream scale the hit windows. This is not a played-geometry verifier.
import {referenceSource} from "./reference-source.mjs";
import { stripTypeScriptTypes } from "node:module";
import readline from "node:readline";
import assert from "node:assert/strict";
import {loadRiceTiles,selfTestRiceTiles} from "./dan-tiles.mjs";

const REV = "ed96e5341fa5d73d13dbccbb2556c1aedee14a68";
const VERSION = "replay-judge-v2";
const root = process.argv[2];
if (!root) throw Error("Usage: node scripts/replay-judge.mjs <mania-hub checkout> [--self-test]");
const src = referenceSource(root,REV,"algorithms/replay-judge/mania-replay-judgement.ts");
const upstream = await import("data:text/javascript;base64," +
  Buffer.from(stripTypeScriptTypes(src, {mode:"strip"})).toString("base64"));
const { getManiaReplayRuleset, getManiaReplayHitWindows, buildReplaySegments,
  simulateManiaReplayJudgements, calculateReplayAccuracy } = upstream;
const blocked = new Set("left right noholds failimmediatecontinue shuffle supershuffle softshuffle backwards leftright rightleft little wide big quick bmrize skippy echo stomp planted floored twister nohands noquads nojumps nostretch norolls nomines mines attackmines holdrolls holdstorolls nolifts nofakes invert".split(" "));
const modifierTokens = mods => mods.split(",").map(m => m.trim().toLowerCase().replace(/^100%\s+/, ""));

function finite(v) {
  if (!Number.isFinite(v)) throw Error("nonfinite number");
  return v;
}

function judge(r) {
  if (!r || r.clock !== "unshifted_song_ms" || r.key_count !== 4)
    throw Error("expected 4K unshifted song clock");
  const category = r.chart_category;
  if (!["rice", "ln", "hybrid"].includes(category))
    throw Error("missing or unsupported chart classification");
  const rate = finite(r.rate), od = finite(r.od), offset = finite(r.global_offset);
  const ordinaryRate = rate > 0.4 && rate < 2.5;
  const theoreticalRate = r.theoretical_rate === true;
  if ((!ordinaryRate && !(theoreticalRate && rate > 0)) ||
      (theoreticalRate && ordinaryRate) || od < 0 || od > 10)
    throw Error("unsupported rate or OD");
  if (typeof r.header_modifiers !== "string" ||
      (r.profile_modifiers != null && typeof r.profile_modifiers !== "string"))
    throw Error("missing or malformed modifier evidence");
  for (const mods of [r.header_modifiers, r.profile_modifiers ?? ""])
    if (modifierTokens(mods).some(m => blocked.has(m)))
      throw Error("invalid score modifier");
  if (modifierTokens(r.header_modifiers).includes("mirror") !== modifierTokens(r.profile_modifiers ?? "").includes("mirror"))
    throw Error("Mirror modifier differs between profile and replay");

  if (!Array.isArray(r.notes) || !r.notes.length || !Array.isArray(r.events) || !r.events.length)
    throw Error("missing chart notes or input events");
  const notes = r.notes.map(n => {
    if (!Array.isArray(n) || n.length !== 3 ||
        !Number.isInteger(n[0]) || n[0] < 0 || n[0] >= 4)
      throw Error("invalid chart note");
    const time = finite(n[1]), endTime = n[2] === null ? time : finite(n[2]);
    if (n[2] !== null && endTime <= time) throw Error("invalid hold duration");
    return {column:n[0], time, endTime, isHold:n[2] !== null};
  });
  // Reject ambiguous lane overlaps instead of silently changing geometry.
  const previous = new Array(4).fill(null);
  let lastNote = -Infinity;
  for (const n of notes) {
    if (n.time < lastNote) throw Error("chart notes not chronological");
    const p = previous[n.column];
    if (p && (p.time === n.time || p.endTime > n.time))
      throw Error("overlapping or duplicate chart notes");
    previous[n.column] = n;
    lastNote = n.time;
  }
  let state = 0, last = -Infinity;
  const frames = r.events.map(e => {
    if (!e || !Number.isInteger(e.column) || e.column < 0 || e.column >= 4 ||
        typeof e.is_press !== "boolean") throw Error("invalid key event");
    const time = finite((finite(e.song_seconds) + offset * rate) * 1000);
    if (time < last) throw Error("nonmonotonic input");
    const mask = 1 << e.column;
    if (Boolean(state & mask) === e.is_press) throw Error("duplicate press or orphan release");
    state = e.is_press ? state | mask : state & ~mask;
    last = time;
    return {time, keyState:state};
  });
  if (state !== 0) throw Error("unreleased key at end of recorded input");
  // No fabricated releases, sampled frames, sorting of input or rate division.
  const ruleset = getManiaReplayRuleset(false, category === "rice" ? [] : ["SV2"], false, rate);
  if (theoreticalRate && ruleset.speedMultiplier !== rate)
    throw Error("theoretical replay rate normalized unexpectedly");
  const windows = getManiaReplayHitWindows(od, ruleset);
  const partial = r.partial_note_indices;
  let selected = null;
  if (partial !== undefined) {
    if (!Array.isArray(partial) || !partial.length || partial.some((i,j) =>
        !Number.isInteger(i) || i < 0 || i >= notes.length || (j > 0 && i <= partial[j-1])))
      throw Error("invalid partial note indices");
    const guard = 2 * Math.max(windows.miss, windows.miss / rate);
    if (partial.some(i => notes[i].endTime + guard > last))
      throw Error("partial note not fully observable");
    selected = new Set(partial);
  }
  const end = notes.reduce((m,n) => Math.max(m,n.endTime), -Infinity);
  const segments = buildReplaySegments(frames, 4, Math.max(last,end + windows.miss * 1.5));
  const simulated = simulateManiaReplayJudgements(notes, segments, 4, windows,
    ruleset.accuracyMode, {speedMultiplier:rate, legacyReplayFrameRounding:false});
  const counts = [0,0,0,0,0,0,0];
  const signature = r.diagnostic_judgment_signature === true ? [] : null;
  if (signature && !selected) throw Error("diagnostic signature requires partial indices");
  for (const e of simulated.events) {
    if (selected && !selected.has(e.noteIndex)) continue;
    if (e.judgment != null && e.judgment > 0) {
      if (!Number.isInteger(e.judgment) || e.judgment > 6) throw Error("invalid judgment");
      counts[e.judgment]++;
      if (signature) signature.push([e.noteIndex,e.part,e.judgment]);
    }
  }
  const total = counts.reduce((a,b)=>a+b,0);
  const expected = notes.reduce((a,n,i)=>a+(!selected || selected.has(i) ? (n.isHold && category !== "rice" ? 2 : 1) : 0),0);
  if (total !== expected || simulated.noteStates.length !== notes.length)
    throw Error("judgment count does not cover all note components");
  return {version:VERSION, upstream_revision:REV, accuracy_mode:ruleset.accuracyMode,
    chart_category:category, rate, od, windows, counts, total_judgments:total,
    accuracy_percent:finite(calculateReplayAccuracy(counts,ruleset.accuracyMode)),
    // Both currencies from the selected mechanics, NOT two simulations.
    accuracy_v1_percent:finite(calculateReplayAccuracy(counts,"stable")),
    accuracy_v2_percent:finite(calculateReplayAccuracy(counts,"stable-scorev2")),
    ...(selected ? {partial_note_indices:partial,full_attempt:false} : {}),
    ...(signature ? {diagnostic_judgment_signature:signature.sort((a,b)=>a[0]-b[0] || a[1].localeCompare(b[1]) || a[2]-b[2])} : {}),
    ...(theoreticalRate ? {theoretical_rate:true} : {}),
    status:"simulated", player_dan_credit:null};
}

let tileClassifier;
async function dispatch(request) {
  if (request.operation === "health") {
    tileClassifier ??= await loadRiceTiles(root);
    return {version:VERSION,upstream_revision:REV,status:"ready"};
  }
  if (request.operation === "rice_tiles") {
    tileClassifier ??= await loadRiceTiles(root);
    return tileClassifier(request);
  }
  return judge(request);
}

if (process.argv.includes("--self-test")) {
  selfTestRiceTiles(await loadRiceTiles(root));
  const event = (column,is_press,ms)=>({column,is_press,song_seconds:ms/1000});
  const base = {clock:"unshifted_song_ms",key_count:4,chart_category:"rice",od:5,rate:1,
    global_offset:0,header_modifiers:"nomods",notes:[[0,1000,null]],
    events:[event(0,true,1000),event(0,false,1010)]};
  assert.equal(judge(base).accuracy_percent,100);
  // A converted roll head is one tap; additional real presses do not
  // generate another judgment or a hold-body/hold-tail penalty.
  const rollHead = {...base,events:[event(0,true,1000),event(0,false,1050),
    event(0,true,1100),event(0,false,1150)]};
  assert.deepEqual(judge(rollHead).counts,[0,1,0,0,0,0,0]);
  assert.deepEqual(judge({...rollHead,chart_category:"hybrid"}).counts,[0,1,0,0,0,0,0]);
  assert.deepEqual(judge({...base,events:[event(1,true,1000),event(1,false,1010)]}).counts,
    [0,0,0,0,0,0,1]);
  // Same 25 ms song-clock deviation is inside the 1.5x MAX window,
  // but outside the 1x MAX window. -200 ms global offset shifts by -300 ms.
  const fast = {...base,chart_category:"ln",rate:1.5,global_offset:-0.2,
    events:[event(0,true,1325),event(0,false,1340)]};
  assert.equal(judge(fast).windows.perfect,29.5);
  assert.equal(judge(fast).counts[1],1);
  const rice300 = judge({...base,events:[event(0,true,1025),event(0,false,1040)]});
  assert.equal(rice300.accuracy_mode,"stable");
  assert.equal(rice300.windows.perfect,16.5);
  assert.equal(rice300.counts[2],1);
  assert.equal(rice300.accuracy_percent,100);
  assert.equal(rice300.accuracy_v1_percent,100);
  assert.ok(Math.abs(rice300.accuracy_v2_percent - 300/305*100)<1e-9);
  assert.equal(judge({...base,chart_category:"hybrid"}).accuracy_mode,"stable-scorev2");
  assert.equal(judge({...base,rate:0.75,events:[event(0,true,1015),event(0,false,1030)]}).counts[2],1);
  // Separate head and tail, and upstream body-break cap.
  const hold = {...base,chart_category:"ln",notes:[[0,1000,2000]],
    events:[event(0,true,1030),event(0,false,2025)]};
  assert.deepEqual(judge(hold).counts,[0,1,1,0,0,0,0]);
  assert.equal(judge({...hold,chart_category:"hybrid"}).total_judgments,2);
  const riceHold = judge({...hold,chart_category:"rice"});
  assert.equal(riceHold.accuracy_mode,"stable");
  assert.equal(riceHold.total_judgments,1);
  assert.throws(()=>judge({...base,chart_category:"unrated"}),/classification/);
  assert.throws(()=>judge({...base,chart_category:undefined}),/classification/);
  const broken = {...hold,events:[event(0,true,1000),event(0,false,1200),
    event(0,true,1800),event(0,false,2000)]};
  assert.deepEqual(judge(broken).counts,[0,1,0,0,0,1,0]);
  assert.ok(Math.abs(calculateReplayAccuracy([0,2762,2746,1712,633,142,182],
    "stable-scorev2")-83.360966)<1e-6);
  assert.throws(()=>judge({...base,header_modifiers:"NoMines",profile_modifiers:"nomines"}),/invalid score modifier/);
  assert.throws(()=>judge({...base,header_modifiers:"NoMines, Left"}),/invalid score modifier/);
  assert.throws(()=>judge({...base,events:[event(0,true,1000)]}),/unreleased/);
  assert.throws(()=>judge({...base,events:[event(0,true,1000),event(0,true,1001)]}),/duplicate/);
  assert.throws(()=>judge({...base,events:[event(0,true,1000),event(0,false,999)]}),/nonmonotonic/);
  assert.throws(()=>judge({...base,rate:2.5}),/unsupported/);
  const partial = {...base,notes:[[0,1000,null],[1,5000,null]],
    events:[event(0,true,1000),event(0,false,1010),event(2,true,2500),event(2,false,2510)],
    partial_note_indices:[0]};
  assert.equal(judge(partial).total_judgments,1);
  assert.equal(judge(partial).accuracy_percent,100);
  assert.equal(judge(partial).full_attempt,false);
  assert.deepEqual(judge({...partial,diagnostic_judgment_signature:true}).diagnostic_judgment_signature,[[0,"note",1]]);
  assert.throws(()=>judge({...partial,partial_note_indices:[0,1]}),/not fully observable/);
  for (const rate of [0.39,0.4,2.5,3.0]) {
    const theoretical=judge({...base,rate,theoretical_rate:true});
    assert.equal(theoretical.rate,rate);
    assert.equal(theoretical.theoretical_rate,true);
    assert.equal(theoretical.player_dan_credit,null);
    assert.equal(theoretical.accuracy_percent,100);
    assert.throws(()=>judge({...base,rate}),/unsupported/);
  }
  console.log("Replay judge reference self-test passed");
} else {
  const rl = readline.createInterface({input:process.stdin,crlfDelay:Infinity});
  for await (const line of rl) {
    try {
      console.log(JSON.stringify(await dispatch(JSON.parse(line))));
    } catch (error) {
      console.log(JSON.stringify({version:VERSION,upstream_revision:REV,error:String(error.message ?? error),
        player_dan_credit:null}));
    }
  }
}
