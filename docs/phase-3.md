# Phase 3 — chart Dans, LN skill and reference OD

Draft, first implementation slice. Phase 2 remains intact. No player Dan,
replay recalibration, or final rating certification yet.

## Source and scope

Pinned upstream: aleju03/mania-hub, revision
ed96e5341fa5d73d13dbccbb2556c1aedee14a68 (same as phase 2).
The native chart-pipeline crate runs the LeoBlack mixed/Sunny/Companella
paths, native LN skill v16, effective LN identity and hybrid logic.
The separate dan-engine follows the public dan-calc::estimate entrypoint
and retains its full chart classification evidence, including structural
eligibility, raw Dan and boundaries, LN rating/work shares, vibro, and
the raw and published LN MSD. Its tests compare against that public
entrypoint on synthetic charts/rates. This is an adapter comparison
against the same upstream algorithm, not an independent TS-vs-Rust
parity certification or validation of production player ratings.

For 4K the MinaCalc version must be 0.72.3. Phase 2 uses its own binary
and cache and is not modified. Chart-level MSD is not play-level SSR.

## Reference OD (local policy)

Original osu files: retain original OD and timing points. The engine verifies
the imported note geometry against upstream parsing. No title or declared
difficulty is used to select an OD. Ambiguous source/OD remains unresolved.

SM/SSC: build an in-memory osu representation with normalized notes and
effective BPM points derived from the same beat clock as the importer.
The conversion represents stops and warps in elapsed note timing; it is
not a full osu file exporter (SV, audio and visual metadata are not
recreated). Positive BPM is not guessed when missing. Warps, split timing,
and equivalent osu/SM pairs need explicit real-chart validation.

| Rice ladder | OD |
| --- | ---: |
| 1–3 | 7.5 |
| 4–6 | 8 |
| 7–10 | 8.5 |
| Alpha–Zeta | 9 |
| Eta–Iota | 9.2 |
| Kappa | 9.4 |

| LN ladder | OD |
| --- | ---: |
| 1–13 | 8 |
| 14–17 | 8.5 |

Classify at 1.0x/OD9, assign the reference OD from the bootstrap Dan,
recalculate at that OD once, freeze it for every played rate. This is not
an iterative fixed-point solver; the report retains both verdicts.
For a hybrid choose the higher raw Dan (equal Dan: higher OD). If the
selected verdict is outside the supported ladder or unresolved, use OD9
when a verdict is available; do not grant out-of-range Dan credit.
Original osu OD always wins. The full hybrid verdict is retained, both
sides are candidate sides only when individually supported. Structural
ineligibility and excluded vibro prevent candidate credit. A failed
source or engine check returns unresolved, not a fabricated Dan.

## Run a first smoke test (Windows PowerShell)

From the repository root:

```powershell
git fetch origin
git switch phase-3-dan-od
git pull --ff-only origin phase-3-dan-od
cargo test --release --manifest-path dan-engine/Cargo.toml
cargo build --release --manifest-path dan-engine/Cargo.toml
python -m unittest discover -s tests -v
python -m tracker.dan --etterna "C:\Games\Etterna" --output dan-report-smoke.json --limit-charts 24 --played-rates
```

Use --profile when more than one profile exists. Close Etterna during the
read. --limit-charts 24 selects a deterministic sample across file formats
and raw hold shares; omit it to analyze all resolved charts.
--played-rates adds observed finite rates strictly greater than 0.4 and
strictly less than 2.5 to the 1.0x rating. This matches upstream
rate_or_one in dan-core/src/labels.rs. Out-of-range values are rejected
instead of silently substituting 1.0x; this avoids mixing MSD and Dan
results from different speeds. This change does not alter phase 2 SSR.
Companella retains its original 0.5 floor for its auxiliary lower-rate
comparisons. After rebuilding the Dan engine, the old Dan cache namespace
is invalidated automatically; chart-normalization entries are reusable.
An output file must not already exist and must be outside Etterna.
No original file is written. Reports remain local and ignored by Git.
An exit code of zero means at least one chart was processed; inspect the
unresolved statuses and rate errors, not just the process exit code.

## Persistent Dan cache (experimental)

Add --state-cache tracker-state-dan.sqlite3 to the CLI. The separate
Dan cache namespace includes the engine binary hash, pinned upstream
revision, adapter implementation hash, OD policy, exact source text or
normalized notes and BPM timing, OD and rate. Original chart metadata
is checked again before every evaluation. The existing chart cache is
also used; no player credit or failures are cached. Pending or unsupported
verdicts are retried, and valid low-end readings remain cacheable.
The summary includes state_cache and dan_engine_runs. Run the same
command twice with the same cache and different report filenames;
compare the charts objects exactly and check warm dan_engine_runs = 0
for a fully cacheable sample. Then extend to the full profile. There
is no automatic eviction yet; the worker still starts even on a warm run.

## Vibro presentation

Raw vibro_status, vibro and ln_vibro are unchanged. The report adds
vibro_detection_method (sectional, alternative, unknown) and
vibro_display_status (clean, adjusted, excluded, unknown). For the pinned
4K worker, the presence of MSD vibroAnalysis identifies the sectional
branch, rather than guessing from the mixed classifier's LN ratio.
The absence of that block is expected for the alternative branch.
A positive detector takes priority, and incomplete evidence or an
alternative pattern clustering failure is not displayed as clean.
Clean means no vibro detected by the applicable algorithm, not proof
that vibro cannot exist. The summary counts final rate verdicts, not
bootstrap calculations. Eligibility and raw calculator values are
unchanged. Presentation annotations are generated after cache access;
they are not persisted in the raw verdict cache. The one-time integration
edit to dan.py changes its existing adapter hash, but subsequent edits
limited to tracker/vibro.py do not invalidate raw Dan entries.

## Replay inventory (phase 3.7, initial diagnostic)

Etterna source reference:
https://github.com/etternagame/etterna/blob/2d706147cc4bcf95a8ceb24dc4f4129be207f803/src/Etterna/Models/HighScore/Replay.cpp

Run from the repository root with Etterna closed:

```powershell
python -m tracker.replay_audit --etterna "C:\Games\Etterna" --profile "C:\Games\Etterna\Save\LocalProfiles\00000002\Etterna.xml" --output replay-audit.json
```

The read-only audit recognizes InputData version 3, normally gzip-compressed
with a trailing z on the score key, ReplaysV2 (rows, offsets, columns and
hold drops), and legacy Replays (rows and offsets only). InputData carries
press and release events, chart/score identity, rate, song/global offsets,
modifiers and RNG seed. The audit validates the structure and checks
chart key, score key and rate against the profile. It does not yet
validate the complete timeline, modifiers, timing alignment, chart
geometry or release ownership. Legacy replay headers cannot verify identity
independently. A parsed replay is not a verified score. No ScoreV2 or
player Dan credit is generated. Files are decompressed only in memory;
nothing is written inside Etterna. The report includes counts, not raw
keyboard events. Use a new output name outside Etterna.

## Replay clock audit (SM/SSC, experimental)

```powershell
python -m tracker.replay_clock --etterna "C:\Games\Etterna" --profile "C:\Games\Etterna\Save\LocalProfiles\00000002\Etterna.xml" --state-cache tracker-state-dan.sqlite3 --output replay-clock-audit.json
```

Player::Step records offset = (event_song_seconds - step_song_seconds) /
music_rate. Recover the observed note time by subtracting offset * rate
from the event time. TimingData::GetTimeFromRowFast applies the global
offset as -global_offset * rate. Compare original row-clock timestamps
with both raw and header-global-corrected observations; report residuals
without fitting a new offset or generating judgments. Header offsets
are snapshots, not evidence they were constant throughout a play.
Measured means anchors were found, not that alignment passed. Source
ambiguity, missing charts and unsupported sources remain unresolved.
The v2 audit adds an OSU single-file clock candidate, based on Etterna's
NotesLoaderOSU.cpp at 2d706147cc4bcf95a8ceb24dc4f4129be207f803.
It models the first-tap origin, row rounding and inherited timing points
as Etterna BPM segments, not osu! SV semantics. Same-time timing point
ordering, shared song timing across multiple .osu files, native float
precision, hold/lift behavior and historical changes are not certified.
The result labels this as osu_single_file_candidate. Row collisions
are unresolved. No fitted correction is applied. v2 includes replay
header modifiers and RNG seed for later eligibility validation.
Timeline diagnostics retain unbalanced input, invalid columns and
out-of-order events without repairing them. No ScoreV2 or Dan credit.

### Real profile v1 findings

3666 scores, 2283 measured (1045 distinct charts), 1383 unresolved.
4805675 compared press references; 4795587 within 1 ms and 4795611
within 3 ms after the recorded global offset correction. 2269 scores
have all compared references within 1 ms, versus 1455 uncorrected.
14 scores across 8 charts exceed 1 ms; do not fit away these errors.
1029 scores (398 charts) await the OSU-specific clock, 189 have
ambiguous source/OD, and 165 have no resolved chart. These numbers
describe the submitted real-profile audit, not a universal test result.

### Real profile v2 findings

3196 measured, 470 unresolved. The 2283 SM/SSC measurements retain
the v1 aggregate counts. The new OSU candidate measured 913 scores
across 346 charts; 893 have all compared references within 1 ms.
Across both formats 3162 scores meet that diagnostic threshold, with
6875224 of 6890222 matched references within 1 ms. 158 measured
scores have unmatched press references (63285 references in total);
3033 measured scores meet the 1 ms threshold with no unmatched
press references. These are not eligibility or complete geometry tests.

Remaining OSU candidate errors: 30 scores have fractional integer
fields, 85 have nonpositive BPM, and one has a row collision.
Follow-up changes implement native stoi integer-prefix semantics
and validate nonpositive BPM after coalescing clamped offsets.
A surviving nonpositive BPM remains unresolved; no invented fallback
or fitted correction. Same-time native sort ordering remains unverified.
The report also contains 6 scores with Left, 1 Right, 1 NoHolds, and
1 NoMines. Their effects require validation before rejudging.
Use a new output filename (e.g. replay-clock-audit-v3.json);
the report structure remains replay-clock-audit-v2.

### Replay diagnostic worker (ScoreV1/ScoreV2)

Ordinary 4K Dan credit uses the upstream Rice 96% stable / LN 97% V2
bars, with reduced credit down to 91% in either currency. Credit is
not yet implemented; these are the intended unmodified upstream rules.

The worker scripts/replay-judge.mjs loads the original MIT-licensed
mania-replay-judgement.ts from the pinned upstream Git object, strips
only TypeScript types with Node >=22.13, and calls the upstream
getManiaReplayRuleset, getManiaReplayHitWindows, buildReplaySegments,
simulateManiaReplayJudgements and calculateReplayAccuracy functions.
No npm installation, production endpoint or upstream runtime change.

The Python adapter tracker/replay_judge.py requires a passing clock
diagnostic and exact unshifted song-clock notes provided by the caller.
It preserves raw event seconds; the worker adds global_offset * rate
then converts to milliseconds, with upstream rate-scaled hit windows
and category-selected mechanics. The user-approved Etterna policy uses
the verified Dan verdict category at the played rate: rice -> stable
(ScoreV1), ln/hybrid -> stable-scorev2. Unrated or missing categories
are rejected, never guessed from hold ratio or accuracy. This is our
Etterna adaptation, not upstream's original client/mod detection.
The worker returns both stable and ScoreV2 accuracy currencies from
the selected counts; no second simulation or best-of-mode selection.
Hybrid secondary credit, if eligible under upstream rules, uses the
appropriate currency. Expected judgment count is one per object in
stable, one per tap and two per hold in ScoreV2. Protocol v2.
No rate division, invented release, legacy
frame rounding or simulated sampling. Nonmonotonic or unbalanced
input, forbidden modifiers, ambiguous lane overlaps and missing
judgment components are rejected. Exact simultaneous input order
is retained. Only candidate simulations; no player Dan credit.
The caller must still validate complete played geometry and chart
time coordinates (including SM/SSC normalization shifts and original
OSU vs Etterna quantized timestamps), tail ownership, native score
validity and modifier evidence before real-profile rejudging.
The 1 ms audit threshold is diagnostic, not proof of exact judgments.

Run synthetic reference tests with the pinned commit available in
a local mania-hub checkout:

```powershell
node scripts/replay-judge.mjs reference-mania-hub --self-test
$env:ETTERNA_REPLAY_REFERENCE = "reference-mania-hub"
python -m unittest discover -s tests -v
```

Phase 3 CI runs the reference self-test and Python bridge test in
the existing Python job. These tests exercise taps, misses, rate,
global offset, separate hold judgments, broken holds, invalid input
and a known upstream ScoreV2 accuracy fixture. This is integration
validation against the upstream implementation, not independent
validation against the osu! client.

## Remaining phase 3

- CI builds/tests on Windows and Linux, followed by smoke test on actual profile.
- Test reference OD boundary changes, hybrid cases and independent numerical
  validation including SM/SSC timing representation.
- Validate persistent Dan chart/rate cache with cold/warm real-profile imports.
- Read and validate actual Etterna replay formats, associate each replay with
  the exact played source, reconstruct hit judgements and LN releases at the
  frozen OD. Never equate Wife3 or SSRNormPercent with ScoreV2.
- Implement player credit per ladder, family deduplication, clear windows,
  skill tiles, verified course/practice evidence (only verified fingerprints),
  and player Dan aggregation. Keep unresolved replays uncredited.
- Benchmark and regressions. Do not merge until validated.

### Real-profile Rice pilot

Run the read-only diagnostic with the existing native Dan engine, pinned
Mania Hub checkout and separate Tracker state cache. For initial manual
comparison to the user's custom windows, use `--reference-only` (1x,
OD8/8.5/9 without rolls). Omit that switch for eligible Rice rates,
including validated roll heads. Optional
`--limit 12` limits successful simulations, not attempted scores;
`--score-key` selects specific profile entries. The first sample is in
profile order, not a stratified or statistically representative sample.

```powershell
python -m tracker.replay_rice_pilot --etterna "$Etterna" --upstream "$ManiaHub" --state-cache tracker-state.sqlite3 --reference-only --output replay-rice-pilot.json
```

The pilot freshly imports the profile, checks all current-source heads
against the independent row clock (<=1 ms), checks replay identity and
clock residuals, checks native validity and sequence, and obtains the
played-rate Dan verdict from the existing engine/cache. It intentionally
excludes normal holds, ambiguous sources and adjusted/unknown vibro.
See the current mine/roll policy below.
SM/SSC uses unrounded row-clock heads; OSU uses original hit-object
milliseconds only when the candidate row clock agrees. This does not
prove historical chart identity, exact Etterna OSU loader parity or
release reconstruction. The report contains score keys, windows,
counts and both accuracy currencies, no credit. Compare 1x reference
scores against Etterna Custom Windows manually. LN/Hybrid integration
requires a separate head/tail geometry gate.

### Mine and roll conversion policy (user-approved)

Mine objects and mine-hit markers do not contribute to osu!mania
accuracy. Pilot v2 permits SM/SSC taps with mines; the mine row must be
present in the selected source to accept a mine marker, and only a
recorded mine-type press reference at that row may be omitted from the
clock residual check. Every physical key event still reaches the replay
simulator, including mine hits. Under the revised user-approved policy,
NoMines is allowed: it removes only objects already excluded from the
osu!mania scoring model. NoMines is not a geometry blocker for Dan
rejudging. Other eligibility and native validity checks still apply.
A score with NoMines is not automatically valid or credited. Mines
remain part of the original Etterna score and source identity.
This relaxes the earlier pure-tap pilot restriction on mines only.
The existing phase 1 normalizer already pairs roll heads (4) with hold
ends (3) exactly like holds (2) for chart difficulty. Under the revised
user-approved accuracy policy, a roll becomes one tap at its head.
No body or tail judgment, no extra judgments for repulses, no synthesized
events. All actual inputs remain available to judge other nearby notes.
Pilot v3 verifies source roll pairing and head type correspondence
against normalized notes, accepts only roll-subtype drop markers inside
the matching source span, and reports converted roll counts separately.
Original chart difficulty and OD remain unchanged (rolls as LN geometry).
Roll-containing scores are not reference comparisons to Custom Windows,
whose hold weights differ; omit --reference-only to simulate eligible
Rice charts containing rolls. Real normal holds, LN and Hybrid still
require a separate integration. All simulated credit remains null.
Lifts remain unsupported by this pilot.

### Phase 3.7: full-profile pilot

```powershell
python -m tracker.replay_profile --etterna "$Etterna" --profile "$Profile" --upstream reference-mania-hub --state-cache tracker-state.sqlite3 --output replay-profile-pilot.json
```

No rate filter unless explicitly requested. The previous Rice CLI remains
available. The new geometry gate compares every playable source head and
normal hold/roll tail with the imported chart (<=1 ms), retaining
unrounded SM/SSC row times or original OSU object times. OSU holds need
explicit current Save/Preferences.ini LiftsOnOsuHolds=0/false and the
native candidate row clock must agree on heads AND tails; this is not
proof of historical preferences or shared OSU song timing. Warps/fakes
intersecting holds, malformed or overlapping geometry, lifts, unresolved
native markers, and failed clock/sequence/eligibility gates stay pending.
Fake objects and mines are ignored; roll heads are taps for scoring only.
Native hold-drop markers are checked for ownership, never substituted
for key releases. All original events reach the upstream judge. Mode
comes from played-rate Dan verdict: Rice V1, LN/Hybrid V2. Chart geometry
for difficulty/OD remains unchanged. Report includes per-score source
hold/roll counts, tail delta, metadata, categories and judgment totals.
No player credit or rating. Passing the gate is provisional, not proof
of osu client parity or historical chart/tail identity.

### Lift policy (full-profile pilot v2)

Ignore independent SM/SSC lifts as scoring objects. For OSU imports,
Etterna's optional LiftsOnOsuHolds creates a lift at the original LN end
and shortens its native hold by one row. Restore the original OSU LN
geometry for rejudging, irrespective of the current setting; do not
score a separate lift or synthesize a release. Source lift references
and misses must match a known lift row or possible generated OSU tail.
One-row OSU holds remain pending because native conversion can collapse
them into taps. Keep all physical presses/releases; native drop markers
remain diagnostic only. Historical settings remain unknown; the preference
is reported for context, not used as an eligibility gate.

### Full-profile pilot v3: implicit normal-hold markers and geometry diagnostics

Native Etterna Replay.cpp (2d706147cc4bcf95a8ceb24dc4f4129be207f803)
serializes ordinary hold drops as H row column; omitted subtype is 0.
The decoder now matches this rule, retains explicit subtype 1 for rolls,
and leaves unknown explicit values for the existing rejection gate.
No change to judging, replay input or marker ownership rules.

For measurable endpoint mismatches the report now includes signed
candidate-minus-imported deltas, counts over 1 ms, max/median and the
worst endpoint for heads AND tails, even when the gate rejects the chart.
OSU reports a local half-row rounding diagnostic; consistency with that
bound is not proof of exact native timing. Rejected geometry also gets a
separate replay clock diagnostic, without granting credit. The 1 ms gate
is unchanged. Summary counts simulated ordinary hold drops and geometry
rejections by source format. A fresh real-profile run is required to
measure recovery; the previous 271 unknown-subtype failures are not
assumed to all be valid.

### Full-profile pilot v4: bounded OSU row quantization

The v3 report confirmed 345 of 426 rejected OSU scores had all endpoints
within their local nearest-row bounds and a clean <=1 ms replay clock.
User-supplied real files nano love (2145 heads) and Gensou no Satellite
(1598 heads, 610 tails) independently reproduced the measurements.

Full OSU geometry may now exceed the fixed 1 ms endpoint tolerance only
if every head and tail has a complete local-row measurement and none
exceed half the adjacent row interval in the direction of the source
(+0.001 ms numerical allowance). Existing strict successes remain
unchanged; SM/SSC still use strict 1 ms. Source identity, object count,
lane/type, nonoverlap, duration, marker ownership, timeline, modifiers,
OD, and the independent replay clock gate remain required. Original OSU
milliseconds and raw physical inputs are unchanged. A new geometry policy
field distinguishes strict and local-quantization candidates; only
completed simulations count toward coverage. Unowned hold markers remain
pending but now include row/subtype and nearest same-lane spans. This is
not an automatic minihold exception. Player credit remains null.


### Parallel execution and replay response cache

The v4 real-profile baseline is 2849/3666 simulated (2832 Rice, 6 LN,
11 Hybrid), including 307 local-quantization recoveries and no change to
2542 previous simulations. Keep all scoring and eligibility policies unchanged.

Use `--workers auto` (up to eight, leaving one logical CPU), or specify
1..32. Default remains one. Each spawn worker processes a balanced shard
of whole ChartKeys, preserving every played rate and using its own Rust
and Node pipes. The parent restores the original score order and summarizes
once. Nonzero `--limit` stays serial. With `--state-cache`, connections
use WAL for parallel execution and SQLite serializes short writes with
a 60-second busy timeout. Use a local disk, not a network share.

Successful replay judge responses are cached by the exact prepared request
(notes, events, rate, OD, category, offsets, mods) plus the pinned reference,
worker source, adapter and Node executable/version. Every run still
performs fresh geometry, marker, clock, timeline and Dan eligibility checks.
Cached responses pass the same response validator. Use
`--no-replay-cache` to benchmark cold simulation without clearing chart
or Dan caches. The first run fills the replay cache; old JSON reports
are not imported as cache entries. The report's scoring schema is still
v4; a separate performance field records actual workers, cache counters
and timings. Compare summary/scores, excluding performance, for parity.


### v5 recovery

Replay-only candidate retention preserves all normalized copies of a ChartKey
when every cache candidate was readable. Select a unique candidate by the
unfitted <=1ms replay clock; ties require identical scoring geometry and
exact Dan input. Failed candidate parsing cannot prove another candidate
was played. Classify by selected source, not just ChartKey.

Native Player.cpp SetHoldJudgment records the current song row for
miniholds, potentially outside the span. Unowned H markers are advisory
only, require plausible lane/subtype/count/chart extent, and still require
independent clock and input validation. They never assign a hold judgment.
Explicit invalid or malformed native validity may be simulated for
diagnosis only (diagnostic_simulated, credit_eligible false); genuinely
absent XML EtternaValid follows HighScore.cpp default true. Failed grades
remain excluded. Stable cross-lane timestamp merge is permitted only
if every lane is chronological and all transitions remain balanced;
no synthetic events or deletion. Record diagnostics for other inputs,
missing chart resolution, and unmatched markers. Plain InputData is a
fallback only when compressed input is absent. Auto uses up to four
workers, half of logical CPUs; explicit worker counts remain available.


### v6: evidence-based H/X association

SYSTEM ERROR (file SHA256 c5e350a3fee5ad9c6ef8be8ef947654315efef8579af64b788b5d3ef7ee24150)
at 200 BPM and 1x has 12 H markers and 12 missed hold heads (X).
Eleven H rows are 187.5ms after their respective heads; the remaining
H is at the end of a longer hold. Four H rows lie inside a different
subsequent hold, so interval ownership alone is insufficient.

Replace the v5 advisory acceptance with a one-to-one association.
A delayed H requires a valid X on the same lane and subtype, no
press reference to that head, and a row time compatible with
max(head + 180ms * rate, tail). The 30ms real-time processing allowance
plus a capped adjacent-row allowance (20ms real time maximum) is a
conservative audit policy, not a native guarantee. Reject multiple
candidates, reused owners, contradictory evidence and unexplained
out-of-span markers; do not apply the delayed model across special
timing discontinuities. Ordinary in-span markers remain supported.
All X records are validated before H association. Record every H
association, including competing interval owners and expiry residuals.
Never use the marker to substitute for raw inputs or judge notes.
The reduced row fixture captures all twelve associations without
redistributing the uploaded map or replay. No change to score formulas,
request preparation or Dan eligibility. Coverage may drop intentionally
when provisional v5 recoveries lack evidence; compare retained simulation
objects to v5, not raw marker counts.


### v7: historical OSU row origin diagnostic

Frontier Explorer (SHA256 2d05f5fb7584e6fa6219e8d5ddc1cb04647db053ee2b9a1918d843dd4c73f668),
score Sf20a29b15df4e6007f7e6abd3f060c03b487bf6a, has 2101 press
references to 2098 unique heads and 12 distinct X markers. Their typed
union exactly matches all 2110 source heads with row shift +192.
The recorded header offset -1.309s and constant 100 BPM give a
historical first head at 3709ms, versus original OSU 3632ms.
Residual max is 0.0188ms. The origin of the historical change is unknown.

For already verified, unambiguous OSU source geometry only, after base
clock failure, attempt an integer row translation. Require constant
positive row interval, no special timing segments, complete and disjoint
typed press/miss inventory, exact translated equality, and <=1ms
header-based clock residual without fitting. Revalidate all markers.
Use header-derived uniform note translation (retain raw OSU durations
and sub-row intervals); inputs and original source untouched.
No shared geometry cache mutation; no changes to Dan classification
or scoring formulas. Historical simulations are diagnostic-only and
explicitly ineligible for credit. No recovery of ambiguous sources or
geometry parser failures, no general variable-BPM recovery. Historical
tails and origin are not independently proven. Reduced test fixture
models the measured shift without publishing user replay/chart.


### v8: deterministic MSVC timing-point tie-order candidate

Unravel (SHA256 4cd29d4ca6ffb47bdafe8fdf5e6a1b40752ed3bc9f4383d7206d0db5f1b486f8)
has 118 timing points, 3623 heads, 117 holds and 53 X markers.
The stable lexical sort candidate matches 28 typed head rows; the
MSVC-style partition order matches all 3623. Observed residual max
0.036375ms; original OSU endpoints remain within half a local row.
This is evidence for an alternative loader ordering, not proof of
the historical build's compiler version.

Pin Microsoft STL revision 0cabaf3c7e0a73fe3040aabce40cd8833e80392b. The
behavioral port supports the median/ninther partition and insertion
ranges; unsupported heap fallback rejects. Only attempt after a failed
v7 base clock/marker/geometry gate on an unambiguous OSU source.
Keep historical v7 diagnostic successes. Alternate must pass all
original geometry gates, exact complete typed head inventory,
header offset consistency, 1ms clock gate, marker validation and
ordinary request/eligibility gates. No change to original OSU note
times, rate, input events or Dan classification. Native-invalid scores
remain diagnostic-only. Do not use alternate to resolve ambiguous
source identity. Tests use generated tie points rather than publishing
the user's chart/replay; real unravel audited separately.


### v9: isolated pre-roll and post-roll input projection

Angel's Ladder exposes two same-lane timestamp reversals within ten
unreferenced pre-game input events. The complete prefix ends with all
keys released, over 5708ms before the first head. Do not change the
original replay or infer when those transitions really occurred.

After the ordinary cross-lane merge and all geometry/marker/clock gates,
try excluding only contiguous unreferenced edges more than one real
second (scaled by rate, after recorded global offset) outside the
first head / last endpoint. This is a conservative policy, not a native
timing constant. Require alternating transitions in the excluded prefix,
all keys up at each cut, strictly separated times across the cut, and
no referenced events removed. A trailing unreleased key may be excluded
only when its entire press belongs to the isolated suffix; never close
a hold or invent a release. Reject malformed state, gameplay anomalies
or incompatible remaining sequence. Select the smallest successful
edge exclusion, not a score-maximizing variant. Recheck the complete
clock evidence and markers. Record counts, boundary times and before/after
state. For unresolved input sequences report bounded local anomaly details.
No changes to worker, cache namespace, scoring formula or Dan credit.
The pinned worker test compares valid chronological irrelevant edges
with their exclusion for Rice/LN/Hybrid, multiple OD/rate/offset values.
The invalid original itself cannot be scored by the strict worker.


### v10: unknown initial key state in isolated pre-roll

Moon-gate starts with an unreferenced release in column 3 at
-4523.721ms on the raw clock, -4524.721ms after global offset,
approximately 6004ms before the first head. The complete isolated
prefix ends with all keys up. ScreenGameplay::Input forwards first
presses and releases to Player::Step; it does not require a prior
recorded press. The physical state before the recording is unknown.

Preserve the v9 projection and its audit exactly on success. Only after
v9 rejects a timeline with orphan releases, audit the contiguous,
unreferenced, time-isolated pre-roll with unknown initial state.
A first recorded release in a lane resolves that lane to up for audit
purposes only; every subsequent transition must alternate normally.
Reject duplicate presses, subsequent orphan releases, held keys at the
boundary, referenced edges and insufficient time separation. The
existing rate-scaled one-second guard, full clock/marker checks and
strict gameplay sequence gate remain unchanged. Allow a separately
validated post-roll only from an all-up boundary. Never send an
inferred press to the scoring engine. Record first-release lanes,
event indices, timestamps and counts in a separate policy audit.
No modification of original inputs, scoring engine, cache or Dan
credit. Reduced synthetic tests cover initial release(s), combined
backward pre-roll and trailing isolated press, guard failures and
contradictions. Pinned-worker equivalence tests use the retained
sequence, not the invalid original.


### v11: absent OSU keys, native failed scores, precision and source ties

Only full replay import scans packs of keys absent from the native cache.
Stable-order OSU candidates in single-OSU directories reproduce native
SHA1 over row types and integer BPM, with and without generated lifts.
Exact key match is necessary but insufficient; all discovered replays
must pass complete typed inventory, header offset, geometry, clock and
marker validation. No cache writes to Etterna, no title-based identity,
no stale-path bypass or multi-file shared-timing inference. The three
real Dan Speed keys were reproduced experimentally: Oh Curry!,
Reflec Streamz and Makiba. Their 25 scores still require individual gates.

Explicit native Failed is terminal (credit ineligible), not a pending
technical problem. Existing blocked-modifier policy takes precedence.
SM/SSC decimal truncation fallback only after the existing geometry
gate fails: normal positive BPM timing, independently reconstruct every
legacy integer endpoint from the raw decimal beat clock, verify every
native row endpoint within 0.01ms before truncation, then reapply the
original 1ms gate to the row-based integer endpoints. Preserve original
Dan source and use the same unrounded row times for judging. Confessions
of a Rotten Girl motivates this conservative exception.

Existing source resolution successes take precedence. For distinct
clock-passing candidates, validate markers; if still ambiguous and all
remaining simfile candidates have ordinary timing and identical row
inventories, require a unique six-decimal header offset match with
recorded pack corroboration. No residual ranking or accuracy fitting.
Airborne Robots' remaining native float rounding, stale cache paths,
shared directory timing and unresolved identity are not repaired here.


### v12: native song timing cached at three decimal places

The schema-248 timing audit of Airborne Robots shows that using the
cache's serialized BPMs with float32 row conversion reproduces all 3814
heads and validates all 37 Miss and 3 Hold Drop records. The serialized
NoteInfo head rows instead correspond to a pre-cache reconstruction.
The exact historical loading sequence is not established.

This fallback runs only after existing OSU geometry/clock/marker
recovery fails, and only for unambiguous sources. Read cache.db in
read-only mode. Require a unique cache row for the exact key/path,
song-level BPM-only timing, strictly ordered three-decimal segments,
and a unique source-derived stable or MSVC timing after coalescing
redundant BPS segments. Validate the native serialized BPM precision.
Reconstruct raw-source and cached-timing row inventories independently,
require matching native ChartKey and lift setting, and corroborate the
raw-source heads against the stored NoteInfo masks and relative times
within 1ms on the cache clock. The blob does not establish tail identity.

For each cached endpoint compute the native float32 round-to-row and
compare the unrounded result with an independent double inverse.
Require at most 0.125 rows of float error and 0.5 rows of rounding.
The former is a conservative audit threshold, not an Etterna constant.
Reject overlap, nonpositive durations, changed raw OSU notes or source
offset mismatch. Full typed press/Miss inventory, clock <=1ms and
marker ownership remain mandatory; preserve original OSU timestamps
and unchanged physical inputs for Mania Hub. Use native shortened hold
span only for marker checks if lifts are verified. No historical shift,
no changes to prior accepted geometry, cache writes, or Dan credit.
Other cache schemas, per-chart timing and ambiguous sources remain
pending; do not search other files or infer rows from the replay.
