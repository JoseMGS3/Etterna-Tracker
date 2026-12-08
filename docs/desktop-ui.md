# Phase 6 desktop UI: initial 6A–6C vertical slice

Stable scoring backend: main, merge 2daaa0809e5939b9209b4e0cdbbbeb9736e86115.
Do not modify Dan, replay or credential eligibility to accommodate presentation.
Reference UI: Mania Hub My Stats at ed96e5341fa5d73d13dbccbb2556c1aedee14a68.
See frontend/THIRD_PARTY_NOTICES.md for the upstream MIT notice.

## Architecture

React + TypeScript / Vite, dark theme using the upstream palette and a 2:1
feed/sidebar layout, a Tauri 2 WebView2 shell, a persistent Python JSON-lines
worker (spawned once on demand, no HTTP data server), and a separate SQLite
desktop read model. Tauri exposes only profile, plays and score read commands,
with bounded pagination, whitelisted sorts and parameterized query inputs.
The Vite development server binds to loopback; production packaging is disabled.
Do not give the webview arbitrary shell, filesystem or network permissions.

The read model is prepared explicitly from a trusted, locally generated Phase 5
report (JSON or the validation ZIP containing profile-fast.json), the matching
published inventory view, and the exact native XML profile hash. It reuses
player_dan.aggregate and profile_view.compose to confirm the calculated values
and credential floor, but never starts Rust/Node scoring engines or writes to
Etterna. It is not a cryptographic attestation of an edited report. Publication
of the desktop data is transactional. It remains a last-published view until a
new prepare succeeds. Reading the UI does not revalidate native inputs.

Native stored SSR is separate from MSD. Display chart MSD comes from native
cache rows corroborated by source SHA and chart metadata; the pinned native
Steps::GetMSD rate interpolation/extrapolation is used on the serialized
14-by-8 MSD table (the cache itself truncates numbers). No missing values are
fabricated and unsupported or unmatched charts have null MSD. Native player
ratings come from saved GeneralData/PlayerSkillsets and PlayerRating, not
a new rating calculation. Native XML and cache are read-only. Chart metadata
may be incomplete where no exact cache row matches; current cache data is
presentation-only, not new proof of historical score eligibility.

## Initial My Stats

- Tracked: all 4K or unresolved-in-scope records (explicit non-4K excluded),
  search by title, artist/composer field and charter; date, MSD, Dan, Wife
  accuracy and both sort directions.
- Top: SSR or Dan contribution (not chart difficulty).
- Rated: Overall or dominant native chart skillset at played rate; sort
  by date or that skillset's recorded SSR.
- Dan: regular (RC) / LN selection, date or side-specific contribution.
  Complete validated simulated sides are separate from contribution and
  selected-side flags; below-bar plays can have no contribution.
- Unrated: no eligible complete Dan-side simulation; audit details remain
  inspectable. Native SSR availability is a separate fact.
- Initial profile and Skill Rating: native saved Overall and skillsets,
  best skillset, seven-axis radar, final Regular and LN Dan with direct filters.
- The feed sends 30 rows at a time (max 100 per request), not full score reports.
  Search uses case-folded substring tokens, including across the three
  metadata fields, with a debounce. No search-engine dependency yet.

These are preliminary components to validate in 6A–6C, not full 6D–6F completion.
No third-party fonts bundled; local Dan artwork is described below. Actual song covers,
further visual fidelity, evidence windows, and other insight cards follow.

## Agreed remaining product scope

### Phase 6F — My Stats insights (revised user specification)

- 6F.1 Skill Rating: already implemented; retain the existing native rating
  bars and Dan displays. No redesign requested.
- 6F.2 What you play: five most played skillsets, sorted by play count, with
  horizontal bars, percentage and count. Proposed Etterna adaptation: use
  the existing dominant native MSD skillset at played rate, count each
  tracked 4K score once (repeated chart plays count separately), use classified
  plays as denominator, and disclose coverage. Do not invent classifications
  or use the Dan rating as a proxy.
- 6F.3 When you play: match the pinned upstream RhythmChart, 24 vertical hourly
  bars with count/percentage on hover/focus and peak hour/weekday summary.
  Respect local recorded timestamps; exclude missing dates. Defer the heatmap
  to a later activity view.
- 6F.4 Mods: four most-used non-visual gameplay modifiers, with percentage of
  scores for each. Deduplicate a modifier within each score; exclude visual
  and scroll-speed settings. Use a documented native modifier allowlist and
  disclose unknown coverage; percentages can overlap. No extra No Mod row
  requested. Rate remains a separate score field.
- 6F.5 Sessions: average duration, average scores per session and longest
  session (duration, with score count and date if available), in compact
  stat columns as upstream. Proposed reconstruction: use native DateTime and
  PlayedSeconds after validating timestamp semantics, split sessions at a
  30-minute inactivity gap, distinguish elapsed session span from active
  playtime, and mark reconstructed durations as estimates. Missing duration
  must not silently become zero; disclose coverage.
- 6F.6 Judgements: only MAX:300 ratio, misses per 1,000 notes, and V1 and V2
  accuracy (both visible). Use verified osu!mania simulation judgement
  counts and version-specific scoring denominators where supported, not a
  direct equivalence with native Etterna W1/W2. Aggregate numerator and
  denominator over eligible available evidence; do not average ratios or
  fabricate unavailable judgements. Confirm coverage, exact note/hold
  semantics and whether version-specific counts differ before implementation.
  Undefined ratios or absent evidence display unavailable, not zero.

Implementation should compute compact aggregates in the desktop presentation
read model at publication, reuse existing validated evidence without rerunning
scoring, and avoid rescans on frontend render. Keep UI in the existing sidebar,
with responsive scrolling for tall cards. The proposed metric details above
are implementation defaults, not new scoring or eligibility rules.

Map art is deferred to 6I (chart library/details): shared on-demand compressed
thumbnail cache, lazy loading and bounded disk usage; evaluate performance in
6L. No art-cache implementation requested in 6F.
Dan Progression is a separate page. Verified Clears is separate, not a sidebar
card; Reform V1/V2 unified, Mania Hub independently identified. Charts, live incremental update, settings, packaging and end-to-end performance
benchmarks remain later work. API contracts for these additional pages will
be added along with their respective features.

## Windows development

Requirements: Python (existing installation), Node 22+, npm, Rust/Cargo,
MSVC C++ Build Tools and WebView2. The launcher reuses a single database and
Rust target directory in pruebasgpt/cache, plus frontend/node_modules.
First compilation may consume substantial disk space. No new scoring cache
copies are made.

From the repository root:

    git fetch origin
    git switch feat/desktop-ui
    git pull --ff-only origin feat/desktop-ui
    python scripts/desktop_dev.py --prepare-only
    python scripts/desktop_dev.py

The launcher defaults to the previously validated local Phase 5J inventory,
profile and report. Override --root, --profile, --index, --report or --db if
moved. It can read the validation ZIP directly without extracting it. On
subsequent starts the existing read model is reused. Use --refresh only when
a matching current Phase 5 report and published view are available. If the
native profile changed before the first prepare, the launcher rejects the
mismatch rather than blending old and new results. A normal incremental
backend update (not a full regression benchmark) can create the new report.
Do not delete the previous inventory until a new publication is confirmed.

Backend checks:

    python -m unittest discover -s tests -p test_desktop_api.py -v

Windows CI additionally builds the TypeScript/Vite frontend and cargo checks
the Tauri shell, using a generated original icon. A successful compile is not
proof that the window or the real profile works on the user's machine.
Dependency lockfiles and installer are not yet finalized.

## First real-window feedback

The first local desktop window opened successfully according to the user.
UI revision 2 uses the saved Wife3 SSRNormPercent (J4) for display, sort and
grade, not raw WifeScore at the played judge. Raw Wife and JudgeScale remain
in details. A Wife3 score played at J4 can use the original value if a usable
normalization is absent; failed scores do not have a comparable normalized
accuracy. Missing values stay null and sort last. Grade thresholds and all
intermediate tiers follow native Grade.cpp (midgrades enabled).
MSD/SSR colors follow Rebirth's native colorByMSD HSV formula, not a Dan palette.

The header counts dated local 4K plays by calendar day, with earliest date
as deterministic tie-break for peak day / longest consecutive-day streak.
Avatar lookup follows the pinned native AssetsConfig and settings system:
profile GUID in Save/<theme>_settings/assetsConfig.lua, parsed as text, never
executed; only local PNG/JPEG files inside Assets/Avatars up to 2 MiB, with
native fallback. The launcher passes the trusted native root for current
avatar refresh independently of the score snapshot. Other formats and
unusual custom theme paths are not supported yet.

The compact sorted skill bars use the upstream My Stats shape and colors.
Dan artwork is sourced locally or fetched from the pinned upstream on launch
using the manifest of 185 4K files (~1.3 MB) and exact Git blob SHA verification.
The files remain untracked locally; no claim is made about independent rights
to redistribute course art. Badge text is the fallback for missing files.
Artwork lookup preserves Tracker's existing integer-start labels without
upstream's numeric display offset. Rice skill tags use actual validated
tile evidence; 4K LN has only the LN family label, no invented subskill.
Unrated reasons distinguish native invalidation, failed attempts, missing
charts and no-credit diagnostics. The simplified footer shows local time of
last publication and keeps coverage/freshness in the tooltip.

The launcher detects an old desktop read model and rebuilds it once from
the same matching Phase 5 report, without starting scoring engines; if the
native profile changed, an incremental update is required first. All later
launches reuse the read model. A narrow window stacks the sidebar above
the feed, rather than letting it cover score metrics.

## Phase 6F implementation (desktop UI revision 3)

All five additional insight cards are derived once during desktop publication
and stored as a compact profile summary. No scoring engine is run. Dominant
MSD coverage and modifier sample size are shown; repeated scores count once
each. The mod allowlist is conservative and counts exact comma-delimited
tokens (including 100% enabled), excluding visual and scroll modifiers.
The session duration estimate treats recorded DateTime as completion time,
uses PlayedSeconds for the estimated start, splits at more than 30 minutes
of inactivity, and reports duration coverage (first score must have a known
start). Native timestamps are treated as local wall-clock values; the
completion-time assumption needs verification against actual native records.
Judgements uses only the validated primary side of each full simulation,
validates both stored accuracy fields against the same count vector, sums
counts once per score and applies V1/V2 weighting to that vector. Thus both
figures describe the same category-selected judging evidence, not a second
simulation under alternate rules. Misses are per 1,000 judgment events
(including separate LN releases when applicable); no secondary-side
duplication or diagnostic replay evidence. Undefined metrics remain null.
The launcher upgrades revision 2 once using the matching Phase 5 report.
Tall sidebars scroll naturally with the feed.

## Phase 6I — chart library, score details and local artwork (approved UI scope)

The user's three Mania Hub reference screenshots define the modal layout.
Use one shared score detail component, not three independent implementations.
Retain the large faded chart-art header, close control, chart metadata,
compact score summary, color-coded judgment row and tabs Score / Map info /
Scores. Preserve the originating list context, selected Rated skill and selected Dan family.

- Tracked: full-width score summary; no supplemental right-hand panel.
- Rated: same score summary plus a right-hand Skill Rating panel showing
  the selected score's native SSR by skillset. The large Skill Rating value
  and its label MUST follow the skill selected in the originating Rated plays
  filter (Overall, Stream, Jumpstream, Handstream, Stamina, JackSpeed,
  Chordjack or Technical): use play.ssrs[selectedSkill], exactly the same
  metric as the Rated list, never the highest/dominant skill as a substitute.
  Preserve the selected skill when opening a score, regardless of sort order.
  The seven individual skillset bars remain sorted descending, with the
  selected skill highlighted where present; Overall is a summary, not an
  eighth pattern bar. Missing selected SSR is unavailable, not zero or a
  fallback to Overall/MSD. Chart MSD is a separate difficulty metric.
- Dan: same score summary plus a right-hand Dan Credit panel comparing
  chart difficulty and actual credited contribution on the selected family,
  with the existing Dan labels/art and a local ladder/range marker. Do not
  substitute diagnostic-only simulations or infer credit.
- Score: native Wife J4, native Etterna grade, actual played rate, timestamp,
  gameplay mods, native max combo when available; MAX:300 and six judgment
  counts from validated replay evidence, labeled as simulated. No invented
  osu!mania score or ranked/loved status. Missing values stay unavailable.
- Map info: source-backed chart metadata, category, notes/holds, BPM/duration,
  native MSD and available chart Dan difficulty. Distinguish chart difficulty
  from score rating and contribution, and label rate-dependent fields.
- Scores: paginated personal history for the selected verified chart identity,
  including rates and sorting. Avoid conflating ambiguous source variants.
- Large header numeric value: proposed context-dependent MSD / SSR / Dan,
  always labeled. Final styling to be checked against reference screenshots.

6I.1 chart library; 6I.2 shared chart/score detail and context panels;
6I.3 safe local background/banner/jacket resolution; 6I.4 two on-demand
WebP derivative sizes; 6I.5 visual integration and acceptance checks.
Small artwork (initial width 360 px) is loaded lazily in all score feeds;
large artwork (initial width 960 px) only when opening details. These
dimensions are provisional, not upstream Mania Hub specifications. Reuse
the same derivatives across scores sharing a verified source image; key
cache entries by image identity/version and derivative parameters. No image
blobs in the score database, no original file copies, bounded external LRU
cache (provisional 250 MB), dark gradient for legibility, safe fallback.
Only access permitted local song assets, bound decoding resources, and
invalidate derivatives when the source changes. Measure disk/RAM/scrolling
in 6L. No changes to scoring or Dan eligibility.

The user reported that the 6F cards look good locally. 6G Dan Progression
and 6H Verified Clears remain next before 6I. 6J standalone replay viewer
is removed from current scope; replay processing and evidence remain
required for scoring. Preserve phase numbering. 6K integrates the existing
incremental backend, update status, configurable installation/profile and
cache settings without relying on hardcoded paths; 6L regression/performance,
6M Windows packaging. This section is a specification, not implementation.

### Phase 6I initial implementation (revision 4)

Added a cache-backed 4K Charts page, paginated search, dominant skill and
linked-play filters, and sorting by title, 1x MSD or linked score count.
Pack is searchable. Library entries are current native cache candidates,
not newly recalculated charts; history links require a unique source match
to existing report evidence. Ambiguous selected variants are not merged.
The common modal has Score / Map info / Scores and context-specific SSR
or Dan panels; selected Rated SSR is preserved. Native max combo and
validated judgment counts are available when present. BPM, exact chart
duration, per-chart Dan for unplayed maps and additional filters still
require reliable source metadata and are not synthesized. Unlinked plays show history unavailable; if the current native ChartKey
has exactly one resolvable cache identity, its current art may be used as
presentation-only fallback (not proof of historical source). Large and small WebP derivatives
are generated independently on request (Pillow optional, install locally
with python -m pip install Pillow). Artwork resolves explicit SM/SSC
background/banner/jacket or osu event background inside its own song
folder; unsupported formats, missing artwork or decoder failures use the
fallback. Cache lives beside the desktop DB, capped at 250 MiB with
best-effort mtime LRU. Only opaque chart IDs cross the IPC boundary;
bounded compressed data URIs are returned on demand, never persisted in
SQLite. No extra filesystem permissions. Local visual, coverage and
performance acceptance remain outstanding.

### Score-row artwork feedback

Small thumbnails replace the music-note icon immediately to the left of the
chart title in score feeds and the chart library, retaining the original
pink/plum row background and compact row dimensions. The fallback remains
the music-note icon. Large art continues to fill the detail header only.
No read-model migration or change to derivative sizes is required.

### Dan Credit rail feedback

The horizontal credit scale is replaced by a vertical rail adapted from the
pinned upstream DanProgressRail.tsx. It shows nearby course artwork, ranges,
map diamond, credited-play circle, change-only connector, tier colors and
hover labels. Tracker's integer-start Dan labels and unshifted native credit
values remain authoritative; the upstream centered axis/display offset is
not applied. No database migration or scoring changes.

## Phase 6G — historical progression (desktop revision 5)

A separate Progression page has Dan and native profile rating (MSD) modes,
current rating cards, selectable axes, 30/90/365-day/all ranges, daily
hover/keyboard slider, and links to changed selected scores. Uses compact
historical points published once in a separate SQLite meta record.
Dan uses player_dan.progression (all dated candidate clears, fixed final
source family policy, existing terminal parity assertion); current verified
course floors are deliberately not backdated. Daily changed selections are
not causal per-play rating deltas.

Native history is a retrospective estimate from dated, complete saved SSRs
for loaded 4K chart keys, with prefix PB selection and current-style top two
per chart, conservative explicit validity/non-CC, one inferred calc version
(latest eligible dated score), and Etterna's pinned MinaCalcHelpers
aggregate_skill (erfc, eleven iterations, 1.05 multiplier; float precision
approximation), then mean of seven axes. Source: pinned Etterna
ScoreManager.cpp CalcPlayerRating / SetTopScores / SortTopSSRPtrs and
MinaCalcHelpers.h. Unlike native GetPlayerRatingOverTime, it does not use
only present-day PBs to describe the past. It cannot recover deleted scores,
past calc versions, past installed chart inventory, native tie insertion
order or former validity flags. Stored GeneralData current rating remains
authoritative; terminal difference is reported rather than forced to agree.
No engine replay, no rating policy change. Actual historical snapshots and
runtime/performance validation remain future work.

## Phase 6H — independent Verified Clears (desktop revision 6)

The Clears page publishes a compact read-only projection of the matching
Phase 5 report's reform_audit and mania_hub_audit. No download, rejudge,
credential grant or change to ordinary ratings/history. Reform calls the
canonical unify function: one row per category/level, clear ahead of near,
best attempt plus all original V1/V2 evidence. Matched noncredit attempts
and pending reasons remain visible. Full historical catalog is not
embedded in the report; absent Reform tiers are not invented. Mania Hub
shows pinned known references and actual loaded reference metadata plus
qualifying/pending evidence, verifies presentation rows against existing
credit() and preserves local-equivalence and candidate provenance.
Candidate status never counts as verified; unavailable and no qualifying
evidence are distinct from failed. Public/private catalog coverage is
incomplete. Current calculated/floor/final values come from the published
profile, not recalculation in the UI. Category/status/search filters,
expandable references and attempts, official-reference accuracy/bar/OD/HP,
course credit, played and required rates, source labels, and score-modal
links. No exact visual parity claim; validate against the user's actual
Phase 5J report and local window.

### Progression selection feedback

Click locks an end-of-recorded-day point; pointer drag in either direction
selects a comparison interval, with highlighted extent and endpoint values
plus deltas for enabled axes. Date inputs snap to the next recorded point
(or the last available point); clear selection restores hover. Period events
cover (start day, end day] to match the difference between closing ratings.
Point events cover that day. Rename selected side clears to eligible chart
contributions and selected clear changes to new/improved Dan contributions;
these are family winners before the rating window, not official course clears
or attribution of rating gains. Frontend-only change, no cache revision.

### Progression top ten contributions (revision 7)

Replace selection counts/change list with the ten highest positive marginal
gains for the chosen visible axis. Clicking a date compares incorporation
of scores on that day; an interval includes scores after start-day close
through end-day close. The default is the latest recorded day. Hover and
drag preview do not issue calculation requests. Persist compact dated Dan
candidates (with existing family identity) and native PB competitors,
including invalid/other-version competitors, separately from history.
On request build the preceding selection, then apply each score in the
same chronological/tie order as the existing historical reconstruction.
Recompute the selected axis using aggregate_side or native_aggregate and
chart_selection. Rank positive two-decimal increments, exclude undefined
rating transitions, retain before/after values. This is order-dependent,
not a Shapley allocation, not individual raw credit and not an assertion
of historical native snapshots. Opening scores reuses existing detail.
No replay reprocessing or scoring-policy changes. Long interval latency
and profile-specific endpoint agreement need local acceptance.

## 6K — runtime update integration (initial development release)

Desktop runtime is a separate Python service and update child, with
OS-held controller/update locks, persisted JSON settings beside the
desktop DB, five-second profile polling and two stable observations.
The frontend polls runtime status independently of read queries. Reload
runs the actual existing Phase 5J incremental CLI; the old SQLite
publication remains readable until prepare commits the new transaction.
Known prior Reform, registry, manifest, and engine dependencies are
retained from the seed report; missing required paths block updates.
No automatic reference downloads. Use existing validated inventory/state
DBs; a code namespace change can invalidate score checkpoints once.
Settings support installation/profile, paths, optional strict mode,
workers, artwork toggles/cache limit and minimize to tray. Detection is
bounded to known locations and manually entered paths; not a disk crawl.
Tray Open/Quit; closing hides only when enabled. A launched update child
can finish publication after UI exit; no new automatic checks after exit.
Progress reports measured score counts when available, otherwise stage,
not fabricated percentages. Logs/reports under updates/ retained for
recovery and audit; retention/performance/packaging in 6L/6M. Automatic
watcher observes saved profile changes, not independent replay/map
arrivals (use Reload). Windows startup registration and packaged
runtime/dependency installation deferred to 6M. Real profile validation
and failure recovery testing remain required.

Migration guard: a previous desktop publication without matching seed report
requires explicit selection of that report and its matching inventory before
updates are enabled. Shared inventory/state caches also have independent
runtime locks. Do not run the standalone incremental CLI concurrently.

The incremental CLI emits explicit stage labels for Dan aggregation,
credential audit and backend publication (logging only). Development
launcher uses legacy paths only as migration hints and --refresh uses
the configured last report by default.

Automatic monitor status is separate from the last update result. A blocked
or failed pre-launch check does not consume the profile token; checks retry
with a 15-second cooldown, and saving settings resets the cooldown. A failed
full update is not relaunched repeatedly for the same saved profile; use Reload
or save settings to retry. Bootstrap also searches the repository root for
exact-hash external manifests.

Update strip shows seven reported pipeline stages. The stage count is not
a time-weighted completion estimate. Only measured score counts produce a
percentage; all other active stages use indeterminate activity. Frontend-only
presentation change, no scoring or checkpoint namespace changes.

Concurrent profile saves: known pipeline publication conflicts with a confirmed
changed profile hash are deferred, not reported as hard failures. The previous
desktop snapshot remains visible. The watcher rearms the profile token, waits
for stable metadata and a 15-second cooldown, then retries the latest saved
profile if automatic updates are enabled. Other errors remain explicit failures.
No change to credential or scoring rules; automatic convergence requires a
sufficient interval without further input changes.

Native judgments in score details: original TapNoteScores and HoldNoteScores
are separate from Dan simulation counts (available in an expandable section).
ReplaysV2 is loaded on demand, never rejudged for Dan. The plot uses native
beat rows, J4 offset windows, selected ranges and optional lane filtering.
Section Wife3 is reconstructed using the pinned native curve and V2 H/mine
penalties; coverage is compared to saved J4 totals. Missing or discrepant
replays are explicitly marked. Older desktop snapshots can read matching
score metadata from the saved XML. No change to scoring policies.

Dan Simulation mode: on-demand trace of the exact published variant using
physical InputData and the pinned Mania Hub rules. Requires ordinary strict
geometry and clock validation and exact per-side count/component parity.
Historical recovery/ambiguous sources may remain unavailable rather than
inventing a trace. Plot uses 1x song seconds, sectional V1/V2 accuracy, and
hold timeout/break details. The native plot remains independent.

### 6L.1 — immutable profile update input

The desktop updater captures a verified byte-for-byte copy of the selected
native XML (including gzip) in a private temporary directory under updates.
All backend and desktop profile reads use the copy, while inventory keys and
published native_profile retain the original path. Native saves during scoring
do not invalidate that copy; the monitor coalesces newer saves into a subsequent
stable update. Existing chart/replay/cache/credential validation remains in
force; a changed native cache or preferences also blocks desktop publication.
No installation files are written. Snapshot files are removed on normal exit;
an interrupted process may leave a private temporary directory. A capture race
retries after stabilization. Successful updates report stage timings and reuse
counts in the update strip for the 6L benchmark. The first update after code
changes may invalidate existing whole-score checkpoints; compare warm runs.

### 6L.2 — first credential audit optimization

When Fast metadata is enabled and --force is absent, Reform and registry
source lookup use the existing complete-scope inventory proof (all recorded
file and directory tokens). Changed scopes fall back to the normal scan;
selected source bytes are still rehashed and reference/geometry/replay gates
are unchanged. Strict mode retains full directory scanning. Update metrics
now include separate reform_seconds and registry_seconds (subtotals of
credential_seconds). Compare warm runs; the first run seeds scope proofs.

### 6L.2 — negative credential geometry evidence

Fast metadata mode now memoizes successful exhaustive non-matches only, keyed
by parser namespace/Python version, audit policy, verified source SHA, format,
variant selector and reference inventory (plus Reform source inventory checks).
Source bytes are still rehashed before lookup. Matching variants, invalid
sources and pending attempts are never skipped by this cache. Strict/force
runs bypass the new negative cache. No credential or rating is cached here.
The two no_match_hits counters count source-variant lookups, not scores.

### 6L.2 — differential desktop publication

The complete validated read model is still recomputed. SQLite compares exact
rows by primary key, inserts/updates only changed rows, and removes obsolete
rows inside one immediate transaction with foreign keys enabled. Global
selection changes can update old scores, so backend score deltas are not
used to skip presentation rows. No schema migration or rating change.
Timings separate row preparation, library, statistics and SQLite publication;
play/library delta counts expose unchanged versus written rows. This reduces
writes, not necessarily preparation CPU time. Existing UI databases are supported.

### 6L.2 — publication-scoped path and metadata memo

One resolver is shared between played rows, artwork identities and the library.
Root/Songs resolution and each distinct source path are checked once per
publication; identities are keyed by the original difficulty fields. Played
metadata lookups include source SHA, chart key, name and description; exact
native MSD interpolation results are memoized by input and rate. No path or
metadata memo survives an update. Native cache and source hash checks remain
in place. The new path counters count checks and reuse within a publication.

### 6L.2 — shared credential lookup and timing coverage

In fast metadata mode, when both audits are enabled, the first complete
source lookup can serve a subsequent request for a subset of the same hashes
and roots. Different roots or new requested hashes repeat the lookup. Both
audits still validate selected source bytes and their independent geometry,
reference and replay evidence. No sharing between updates or in strict mode.
New timings expose dependency checks, external source preparation, checkpoint
lookup and validation, final validation, subprocess duration and report load.
Credential source time is a subtotal of credential_seconds; backend duration
and elapsed-before-write also overlap other metrics and must not be summed.

### 6L.2 — signature path resolution and reuse diagnostics

Each signature pass resolves each original path once, including replay
containment checks, and passes canonical paths to FileProof. Each new pass
resolves independently; token checks, absent-file detection, strict hashing,
group identity comparison and final proof checks are retained. FileProof
uses one stat result for its regular-file check and metadata token.
New counts distinguish whole-group reuse, groups satisfied by individual
checkpoints, dirty groups and scores actually sent to the replay pipeline.
The backend report also records statuses of evaluated scores.

### Top SSR and simulated judgment plot

Top plays sorted by SSR choose the highest native Overall SSR for each
(ChartKey, exact rate) pair before pagination. Different rates remain visible. Ties prefer higher displayed Wife,
then newer date and stable ScoreKey. Other tabs, Dan sorting and history
are unchanged. The simulated judgment canvas and SVG now share the same
760x200 display aspect and coordinate space. Marker edges stay inside the
plot (including misses); actual timing and judgment values are unchanged.

### 6L.3.1 — isolate presentation-only changes from calculation caches

The new backend namespace excludes an explicit, reviewed list of desktop
presentation modules and the display-only trace script. All other Python
modules and scripts remain conservatively included, including runtime,
snapshot capture, scoring, aggregation and credential policy. The credential
namespace additionally binds the packaged reference catalog; existing exact
reference identity keys remain. Unknown modules are included by default.
The independent inventory namespace and engine request cache are untouched.
Expect a one-time checkpoint/credential matching cache rebuild on upgrading;
subsequent presentation-only changes do not invalidate these namespaces.
This is not yet independent invalidation of every calculation subsystem.

### 6L.3.2 — persistent replay workers

A single lazy ReplaySession owns the spawn pool (or serial engine pair) for
all dirty batches in an incremental update. Every worker owns its own engine
pair and SQLite connection. Per-batch cache counters are deltas, not cumulative.
Chunk input validation, deterministic ordering and publication checks remain.
The session closes before final validation and credential audits; no idle
workers are kept between updates. Real engine parity needs a configured pinned
reference checkout in addition to the mock lifetime tests.

### 6L.3.3–6L.3.6 — Windows resource controls

Settings presets: Low power (1 worker, 15% cap, idle); Balanced (2, 25%,
below normal); High performance (4, unlimited, normal). All controls can be
adjusted separately. Existing worker preferences survive; old settings default
to below-normal priority and no hard cap. The dedicated update process creates
an unnamed Windows Job Object before spawning descendants, with a hard cap
when requested. Failure to apply an explicit cap aborts the update without
publishing new results; unavailable uncapped accounting produces a warning.
The controller and game are not attached. Index workers are bounded to 1–2.
Update performance reports cumulative CPU time, average machine-wide CPU,
peak job committed memory (not resident RAM), total processes and cap. These
measurements do not include the separate UI, and do not measure temperature.
The cap and priority affect the next update after saving settings.

### 6L.3.7 — positive credential rejudge evidence

Fast metadata mode may reuse successful reference-OD rejudge evidence after
fresh source hashing, native identity/pass/modifier validation and input SHA,
reference correspondence and trial validation. Keys include exact ordinary
trial, score metadata, source geometry, source/replay identity, engine namespace,
reference OD/side and backend dependencies. Cache payload digest and judgment
response/clock validation guard accidental corruption. Recovery paths requiring
cached OSU timing or input edge recovery are deliberately excluded. Strict
mode and standalone audits do not use this cache. No eligibility, credential
status or rating is cached here; current credit rules run normally.

### Top/rated plays and saved list filters

Top SSR, Top Dan, Rated plays and Dan plays select one best row per exact
ChartKey/rate before pagination. Rated and Dan plays choose the best selected
skill SSR or family contribution even when displayed by date. Tracked and
history retain all scores. Each play tab and
the chart library persist validated search, sort direction and applicable
filters in local webview storage. Pagination resets to the first page when
switching tabs or filters; no score or calculation cache is modified.

### Regular Dan rating drill-down

Click Regular Dan in Skill rating to open a modal with the four Rice skillset
ratings and their counted windows. Each skill uses the actual published
calculated rating's window_score_keys (up to 20), not the general Dan feed,
chronological marginal gains, or a guessed tile filter. The query checks
selected-side membership and the calculated mean. Verified credential floors
remain separate and can link to the corresponding score. No replay processing
or publication changes; compatible with existing desktop UI revision 7.

### Back navigation in score details

Back (or Escape) returns to the previous view: a suspended Regular Dan
contribution dialog keeps its skill selection, loaded scores and scroll
position, and opening a score from map history pushes its preceding detail
view so Back restores the Scores tab. X or clicking outside the score details
closes the complete detail flow. The parent native dialog is closed while the
child is shown (not left in the browser top layer). No rating/cache changes.

### Debug mode / Windows developer console

Settings > Preferences > Debug mode opens a separate native Windows console
and reveals developer-only UI fields immediately (no Save or Reload). The
toggle persists in webview storage; the console closes on disabling, manual
window close (detected on the next check), or Tracker exit. The console is a
dedicated Python child with a fixed diagnostic script and piped input, not a
shell, updater, or simulation worker. No arbitrary commands can be passed.
The bounded frontend log and child queue record selected chart/score IDs,
published status, category and audit, navigation, query latency, Dan plot
mode and changed update status/timings. Successful artwork and raw replay
data are not logged. Score status, identifiers, internal audit details and
update timing details are hidden in normal mode; game metrics and functional
error messages remain visible. No rating or accreditation policy changes.
Native console appearance and lifecycle require Windows validation.

### 6L.4 — Desktop query and UI performance (first pass)

Ranked play pages count exact chart/rate groups without a window sort and
rank narrow keys before retrieving the page's JSON payloads. Existing ranking,
tie-breaks, filters, pagination and read transaction are retained. A bounded
frontend snapshot cache (64 entries, approximately 8 MiB UTF-16 serialized
size, 15-second TTL) coalesces identical concurrent read queries and discards
entries on publication identity changes, updates, failed status polling and
settings changes. Live judgments, artwork, profile/avatar and runtime commands
are excluded. It does not persist to disk. Polling retains the existing two-second
cadence; unchanged displayed status and artwork preferences retain identity.
Inactive score feeds do not fetch; library pagination no longer waits for a
search debounce when search is empty. Artwork memory has a 12 MiB approximate
encoded-string budget in addition to its existing 40-entry cap; decoded image
memory is not measured. Debug logs identify cache hits and joined requests.
No measured latency or resource improvement is claimed yet.

### 6L.5 — Worker and interrupted-update recovery (first pass)

The Rust bridge retries a disconnected or malformed worker response once for
read queries only. Runtime save and update are never automatically replayed.
Backend application errors remain visible, and a hanging worker is not yet
handled by a timeout. The controller persists an interrupted running status
only after obtaining the update lock; it does not delete locks, rebuild data,
or change the previous publication. Normal update policy remains in force.

### 6L.6 — Regression gates (first pass)

CI runs snapshot-cache invalidation, failure, eviction and in-flight tests;
ranked query equivalence against the original full-row SQL; locked interruption
recovery and existing desktop tests, plus Dan/player-Dan/hybrid-credit suites.
Full Windows/native engine parity and representative local performance
benchmarks remain required. Runtime changes may trigger the existing
conservative calculation namespace rebuild once on upgrade.

Use `python scripts/desktop_benchmark.py --samples 15` with the existing
published desktop database and no concurrent update. This reports first-call,
median and p95 backend dispatch time; it does not measure WebView rendering,
IPC, decoded image memory or end-to-end interactions. Compare the same
publication and hardware. Debug mode provides separate IPC observations.

### 6L.4.8–6L.4.11 — Library, artwork, plots and local measurement

Library sorting selects narrow IDs and sort values first; only the selected
page retrieves payloads and linked play counts (unless sorting by plays).
Existing filters, null order, case-insensitive title sort and stable ID tie
break remain unchanged. No schema migration. Artwork requests share a
bounded two-operation queue; unused queued work is removed, and detail
backgrounds have priority. Already-dispatched IPC cannot be cancelled and
may finish in the cache. Both plots use binary search on backend-sorted event
coordinates for inclusive range selection and nearest-event lookup, preserving
first tie, original order, all judgments, penalties and accuracy formulas.
No downsampling. Debug mode reports score list, library and native/Dan
judgment readiness (two animation-frame approximation), and canvas drawing
CPU elapsed time. These are not GPU or click-to-photon measurements.

Run scripts/desktop_resources.ps1 with Tracker running, once idle and once
while navigating; reports approximate machine-wide CPU percentage and
summed working/private memory of observed descendants. It can miss short-lived
or detached processes; shared pages can be double counted. Compare runs on
same hardware and profile. Use the existing desktop_benchmark.py for SQL
latency; first call depends on OS cache state.

### 6L.5.2 — Transport deadlines

Worker pipes are owned by a separate I/O thread with bounded request channel.
The waiting Rust command has a 15-second deadline (30 for artwork, native
judgments and save; 75 for Dan reconstruction, whose Node subprocess has its
own 45-second timeout). A transport timeout drops/kills the stuck Python
worker; read requests may be retried once, but save/update are not replayed.
Deadlines are per dispatched attempt, not queue-wide or whole-update limits.
The independent publication job may continue; runtime lock policy is intact.
Windows process-tree cleanup and forced-hang behavior need local validation.

### 6L.6.2–6L.7 — Validation and audit gate

CI adds library query equivalence, artwork cancellation/deduplication,
indexed plot equivalence, transport deadline and audit comparison tests.
The read-only desktop_audit.py checks database integrity and referential
integrity, row/payload identities and counts, and hashes exact table content
and canonical metadata (only top-level publication timestamps are ignored
for profile/clears). Save its JSON output before and after rebuilding the
same native profile with unchanged source/dependency files, then compare
using --compare. Different native profile hashes are not comparable. Any
other differences, even unrelated presentation metadata, are reported and
must be inspected; no database or reference is repaired automatically.
This checks desktop publication parity, not independent simulator parity.
A clean CI run, local UI/resource/timeout smoke tests and full pinned-engine
validation on the real profile are required before declaring 6L.7 closed.

### 6L.8 — Final stabilization and release gates

CPU sampling uses cumulative Win32_Process kernel/user time (100 ns units),
process creation identity, explicit missing counter reporting and elapsed-
weighted average. The bounded -SelfTest checks the counter responds to a
known CPU workload; 0 is not automatically assumed to be invalid.

Read workers are contained in a Windows kill-on-close Job Object, including
trace subprocesses. Assignment failure is reported, not silently ignored.
The runtime worker remains outside this job: an already-started independent
publication may finish after Tracker exits. Closing sets a cancellation flag
checked at most every 100 ms while awaiting a pipe response, and prevents new
worker retries. Diagnostics use a bounded nonblocking send queue; saturated
logs may be dropped. Rust integration tests exercise real isolated Python
children that hang, exit, and emit malformed responses, then replacement.
No production fault injection command. Normal controller EOF signals its
watcher and joins for up to one second. Existing on-disk caches persist.

Desktop audit now reports distinct publication and reproduction candidate;
--require-new-publication rejects a same-timestamp comparison. It accepts
UTF-8 and BOM-marked UTF-16 Windows PowerShell audit files. A timestamp alone
is not proof of independent scoring. Close Tracker and Etterna before running
scripts/desktop_reproduce.py --output-dir <new-directory>. It holds the live
update lock, verifies the same profile hash and trusted dependencies, uses
new inventory/state/read-model files, --force --no-replay-cache, no score or
metadata reuse, and checks required credential coverage. It records before,
after and result JSON without replacing the live DB. Results include whether
the live audit remained unchanged. Output is retained for diagnosis; no
old cache is deleted. This exercises the configured pinned engine, not a
separate independent implementation of its scoring algorithm.

Release gate: green CI, successful CPU self-test and local idle/navigation
measurements, Windows shutdown smoke check (including active update policy),
strict reproduction with matching hashes and original unchanged, then 6M.
Existing benchmark from the local 3,693-play/9,983-chart publication: charts
first call 34.896 ms, median 5.824 ms; all 11 warm query p95 below 50 ms.
The previous same-timestamp audit confirmed stored integrity, not reproduction.
Do not claim formal completion until the local evidence is available.

The strict audit uses the configured update CPU cap and priority on Windows;
it may be substantially more expensive than a normal cached update. The
isolated Rust fixture also exercises the actual Backend retry policy: timeout
on a read starts a replacement worker; an ambiguous save does not retry.

### Score analytics: Manip Factor and hand scopes

Native offset plot exposes Total / L (columns 1–2) / R (3–4), preserving
individual lane filters. Counts, reconstructed Wife3, mean, population SD,
MF and graph use the same hand and selected row range. Dan simulation uses
the same hand/lane filter for trace, counts and both accuracies; MF is native
recorded timing only, not a simulated Dan statistic.

MF is an independent display-only adaptation of the U1wknUzeU6 / OpakyL
method documented at https://community.etternaonline.com/t/manip-factor-metric-for-etterna/872
(reference inspected: MaidOfFire/ManipFactorEtterna, 1752cf172645d55aba0e5d4a3021b2fe4252e36c).
Convert verified source head rows to played-rate milliseconds, exclude mines,
hold drops, lifts and misses, use trimmed 5th–95th percentile mean intervals
per finger, half of the mean of both intervals, compare the latest strictly
previous other-finger note (0.1 ms tolerance), reject normalized deviations
above 1.5. Aggregate all retained comparisons by count, not the unweighted
mean of hands. Section samples belong to the later note and retain the full
replay baseline; no per-drag sorting or engine calls. A single lane has no
MF. Empty samples yield N/A. Current unique source is a diagnostic fallback
when no published variant exists; it does not prove historical identity.
Reject ambiguous variants and geometry-changing modifiers; unavailable MF
must not break native stats. Native replay coverage status remains visible.
MF is not literal manip-note fraction, eligibility or cheating evidence.
On-demand, no new publication fields, no scoring cache changes or rating
writes. Tests use synthetic timing, rate changes, simultaneous notes,
missing samples, hand weighting and failure isolation; exact addon parity
for unusual maps is not asserted (notably exclusion of misses and lifts).

Score detail layout: the overview and skill/Dan credit rail occupy the first
row only; native and Dan replay controls, plots and sectional analytics span
the entire detail grid below. Responsive statistic cards fill available width.
Narrow windows stack the overview and rail before the replay. No query or
calculation changes.

### Etterna-inspired visual identity

The attached Etterna icon's dominant purple (RGB 96,65,125 / #60417d)
informs the theme; lighter #b68ce1 and #d7b9f5 accents provide contrast on
violet-dark surfaces. Central CSS accent tokens replace the upstream pink
branding, including navigation, tabs, filters, selection overlays, progress
bars, cards, charts and the original four-bar Tracker executable icon.
Semantic judgment, MSD/SSR gradient, Dan tier and skillset colors remain
unchanged; red/pink-like error and Jack colors are not theme branding.

### 6N.1–6N.6 — Library Analysis (initial implementation)
Separate chart-only SQLite cache (library-analysis-v1), native MSD rows at 0.70–2.00x interpolated for filtering, integer hundredths, 0.05/0.10/0.25 intervals. Preview counts candidates and prior results matching current source hashes; final cache misses may differ if sources change. Optional deterministic 12-chart benchmark samples across candidate-rate counts and reports completed rates per second, not a guaranteed full-library ETA. Run scans current installed native cache, resolves exact library IDs, hashes source files, reuses successful results by source hash and engine policy, applies classify_one reference OD and pinned Rice tile functions. No scores or credit. Worker sessions inherit Settings resource limits via the existing Windows job; mutually exclusive with profile update. Pause/cancel stop taking new charts and preserve completed results; resume re-scans and reuses. Explicit analysis only; no automatic new-map analysis or game-process detection yet. Charts native mode remains fast; analyzed mode reads the separate snapshot and supports rate/category/tile/raw Dan sort, with current published library as display inventory (reload profile to expose newly installed charts). File metadata checked for stale display; full hashes on every analysis. No external catalog or Practice. Actual benchmark and Windows/manual validation pending.

Charts MSD sorting exposes optional inclusive min/max Overall MSD bounds (native 1x or selected analyzed rate), applied before pagination; switching sorting hides/disables the bounds without forgetting them during the view. This query-only feature preserves the previous library difficulty namespace for unchanged calculation code.


### 6N.6 / 6N.7 — Library audit and personal evidence model
Charts exposes a manual comparison of up to 80 overlapping distinct linked chart/rate pairs (current file SHA, published variant SHA, matching OD, resolved single-family simulated score). Raw Dan tolerance 1e-6 and ordered Rice tiles when both have evidence; missing tiles are raw-only, Hybrid is not compared. This is a concordance audit, not an independent upstream reimplementation or proof of replay geometry. Map Info identifies the rate and avoids duplicated Dan fields.

Personal model is derived read-only from the last published profile on demand. Source-linked, dated nonfailed observations only; explicit recognized gameplay transforms except Mirror are excluded. Native uses valid stored SSR plus normalized J4 Wife3, per dominant skill and Overall. Dan uses independently checked published side judgment counts (V1 RC/V2 LN), separating Hybrid sides and primary Rice tiles. No synthetic scores, no population, no rating mutation. Recent horizon 180 days relative to most recent eligible score; weight half-life 90 days. Distinct ChartKey PB per difficulty cell (native 2 MSD, Dan 1 Raw Dan) and rate band (below .95, .95–1.05, above 1.05); report Q25, median, Q75 only for >=5 maps, >=20 maps high support (not calibrated probability). Best-15 distinct-map anchor by stored skill SSR or actual credited Dan, at least five. Prediction helper returns a supported empirical cell only within observed difficulty range and requested rate band, no extrapolation. Exact chart/rate PB summary includes attempts, best Wife, best SSR, last play, available to later recommendation stages. Model is recomputed from published history, not a persistent second score store. UI manual audit and model tables, real dataset validation and predictive holdout pending. No change to library analysis namespace or scoring code.


### 6N.8 / 6N.9 — First Recommended page
Charts' Library validation and Personal Performance Model are visible only with Debug mode; Library Analysis remains visible. Recommended offers Skill Training and Improve PB; no Practice or community data. One selected exact grid rate (0.70–2.00x). Native difficulty uses the existing native MSD inventory (1x published fallback); Dan uses current successful cached verdicts and exact source hashes. Training filters by dominant native skill or single-family/primary tile/Hybrid primary chart difficulty. Comfortable, progressive and challenge bounds relative to personal anchor: native [-1.5,-.5], [.1,1.2], [1.25,2] MSD; Dan [-1.5,-1], [.1,.5], [.75,1] Raw. Both endpoints inclusive, gaps intentional. Sort by distance to band midpoint; no invented accuracy if model cell is sparse or outside observed range. Hybrid primary training is heuristic only, no accuracy estimate; Hybrid PB excluded until side-specific parity. PB requires linked current source hash, an empirical same-band median at candidate difficulty, and valid history. Same rate: median beats best observed comparable Wife/side accuracy by >=0.5 percentage points. Higher rate: no linked score at target on the chart key, lower rate 0.05–0.15x below with prior comparable accuracy >=96% Native Wife3 J4, >=98% Regular/primary Rice tile ScoreV1, or >=97% LN ScoreV2; target median >=95% for all. These initial heuristic thresholds are not calibrated predictions. Rank by estimated margin, evidence support and age, then stable ID. Max 200 unique ChartKeys, 20/page, no ratings/engine writes. Filters and on-demand refresh; library analysis does not automatically expand. No SSR/Dan gain forecasts yet. Future 6N.14 holdout and 6N.15 performance validation remain needed.

Recommended rate intervals: inclusive 0.70–2.00x endpoints at 0.05x increments; default 0.95–1.05x in the UI; legacy single-rate API requests still work. Same-rate PB requires a matching existing score at each candidate rate. Higher rate uses the selected target interval AND a relative increase interval bounded to +0.05–0.15x (default full range), with metric-specific previous accuracy (Native 96%, ScoreV1 98%, ScoreV2 97%) and >=95% target criteria. Rank across the whole interval before global ChartKey deduplication, cap and pagination. Ties prefer closeness to 1x, then lower rate. The native MSD grid is parsed once per chart and Dan cache is read once per request; missing rates are not computed automatically. Available-rate count describes inventory/cache coverage, not complete chart coverage at those rates.

### Dan Simulation — release evidence and plot interaction

The display worker previously printed release_time minus tail_time even
for an initialized/unverified timestamp of zero. Examples: -64023 ms
and -128797.27 ms on missed holds. The exact pinned upstream source could
not be retrieved remotely during this investigation; no universal zero
sentinel assumption is made. The display-only Python adapter checks the
reported timestamp against a physical key-up on the same lane in the
same song clock (rate/global-offset conversion identical to the trace
worker), rejecting timestamps preceding the possible head window or
without a matching input within 1e-6 ms. This corroborates the timestamp
of the simulator association, not independent proof of note ownership.
A genuine zero can be displayed if supported. Unverified release offsets
are hidden with an explicit reason; debug shows the raw timestamp.
Scored head/tail offsets, published counts, replay scoring and ratings
are unchanged. No calculation namespace change.

Dan plot now supports Clear selection, click-to-clear, and Escape while
the plot has focus; Reset still resets filters as well. Cancel/lost
pointer capture removes transient drag state. Canvas backing resolution
tracks actual CSS dimensions and device pixel ratio, with a bounded
8 Mi-pixel/4096-axis buffer, pixel-aligned markers and unchanged SVG
geometry. Resize/DPI changes trigger redraw. No native plot changes.
Synthetic tests cover the reported zero-timestamp cases, genuine zero,
early/late releases, wrong lane, missing release, clock conversion,
selection semantics and physical pixel geometry. User replay and
visual WebView validation remain pending.

### Native Etterna judgment plot — HiDPI

The native J4 offset plot now uses the same adaptive physical-pixel
canvas sizing as the Dan plot, via a shared frontend raster observer.
Resize and monitor DPI updates are coalesced to animation frames;
pending callbacks and listeners are removed on unmount. Native marker
logical coordinates, 2.5-unit size, opacity, colors, beat axis,
selection, judgment counts and Wife3/MF statistics remain unchanged.
Both plots retain the bounded backing buffer; no backend or scoring
cache changes. Frontend tests check native marker pixel alignment at
multiple densities. Actual WebView appearance remains a manual check.
