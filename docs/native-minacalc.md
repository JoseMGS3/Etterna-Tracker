# 6O — Native MinaCalc candidate (not enabled in desktop)

## 6O.1 Reference audit

- Etterna v0.75.1, tag commit 2d706147cc4bcf95a8ceb24dc4f4129be207f803:
  https://github.com/etternagame/etterna/tree/2d706147cc4bcf95a8ceb24dc4f4129be207f803
- MinaCalc.cpp: GetCalcVersion returns 527; score mode caps goal at ssr_goal_cap,
  applies low-accuracy scaling, per-skillset cap 40 and grind scaling.
- NoteData::SerializeNoteData2 constructs bitmasks by *native row identity*,
  excludes non-judgable rows, subtracts elapsed time of first retained
  nonempty row (which can contain only non-note events). Native row times
  are float seconds. Do not group independent rows merely because
  their elapsed times are equal.
- Steps::CalcEtternaMetadata generates MSD with native serialization and
  standard rates 0.7–2.0x; SSR and MSD modes are not interchangeable.
- Wrapper inspected: minacalc-rs 527.1.0 at commit
  99a9d6a2995e57f9e134b2175aecc337fbb80efd:
  https://github.com/Glubus/minacalc-rs/tree/99a9d6a2995e57f9e134b2175aecc337fbb80efd
- Pin that Git revision, including its local minacalc-sys dependency.
  Vendored MinaCalc.cpp blob d5d7bf0751d33cad6dcfc0dc0e003ef3332bb3bc
  is not byte-identical to official v0.75.1 blob
  38b2c638110fff416c66b5afd2d29de9797984d8. Wrapper standalone mode
  and configurable-calc.patch modify the C++ API. Matching reported
  version and defaults does NOT demonstrate numerical parity.
- Reviewed wrapper CalcConfig and calc_at_rate_detailed; preserve goal cap
  .965, low accuracy cutoff .9, rating cap 40, grind scaling on,
  default goal .93, unit skillset scalers. No Mania Hub extrapolation.
- Full vendored-source comparison and license/distribution review remain
  required before adopting/distributing this candidate.

## 6O.2 Experimental isolated executable

native-engine is a separate Cargo project with no workspace relationship to
engine or dan-engine. Existing SSR and Dan executables, Python tracker,
rating policies, backend cache namespace and Library Analysis are unchanged.
This candidate is not invoked by the desktop, does not write user scores,
and is not yet part of the portable bundle. Build requires Rust stable,
Git, C++20 compiler, and libclang (bindgen); on Windows use MSVC and LLVM.
CI builds/tests on Windows and Linux and uploads smoke output and generated
Cargo.lock. The first build resolves transitive dependencies; the lockfile
must be retained and committed after a successful build before reproducible
release use.

Protocol: one JSON request/response per line, UTF-8. Only 4K, at most 250k
rows and 3600 seconds, rates 0.70–2.00, up to 64 goals/rates. Request rows
are [bitmask, elapsed seconds] at 1x, already serialized. Same-time native
rows are kept separate. No custom tuning. Commands:
- {"command":"info"}
- {"command":"ssr","rows":[[1,0],[2,0.1],[4,0.2]],"rate":1,"goals":[0.93,0.965,0.98]}
- {"command":"msd","rows":[[1,0],[2,0.1],[4,0.2]],"rates":[0.7,1,1.05,2]}

Use actual chart-length rows for meaningful difficulty. SSR response
reports requested goal and effective capped goal separately. Errors return
an error field; caller must enforce a subprocess deadline. No cache
implementation yet.

## 6O.3/4 — Initial diagnostic, not parity approval

The audit CLI supports synthetic smoke, independently prepared fixture JSON
with native rows/expected SSR, and a preliminary published-profile comparison.
The latter reuses the existing exact source resolver, filters to linked
nonfailed valid no-CC CalcVersion 527 scores and checks the exact variant.
Its integer-ms note heads lose native row identity, fractional time and
non-note origin events: grouping by time is explicitly diagnostic only.
Report deltas for all eight axes; failures remain visible. A successful
integer-ms comparison or a synthetic smoke result does not authorize
migration. Need a lossless native serializer/export and real fixture parity,
including stops, warps, fakes, holds, mines, chord rows and offset edge cases.

From repository root:
    cargo build --release --manifest-path native-engine/Cargo.toml
    python scripts/native_mina_audit.py --smoke --output pruebasgpt/native-mina-smoke.json
    python scripts/native_mina_audit.py --desktop-db pruebasgpt/cache/desktop-ui.db --limit 80 --output pruebasgpt/native-mina-profile.json

Existing reports are never overwritten. Nonzero exit status on numeric
mismatch is expected for diagnostics; inspect the report. No profile,
cache or library-analysis changes. The exact-row fixture form is documented
in the script. 6O.5 native rating parity, 6O.6 migration of SSR Gain,
6O.7 caching/performance, 6O.8 distribution/regression remain pending.


## 6O.3 — Controlled Lua export (diagnostic)

The new native_mina_export.py CLI isolates native calculation from
serialization and saved-score precision, using the **same** prior diagnostic
case IDs, rate, normalized Wife and saved SSR vectors. It refuses a changed
sample. Reference source: Steps.cpp GetNonEmptyNoteData/GetETANER/GetSSRs,
NoteData.cpp LogNonEmptyRows/SerializeNoteData, NoteTypes.h IsNote at the
pinned official revision. Lua exports each judgable nonempty row ID,
absolute float32 time (printed with 17 significant digits), tap/hold-head
mask, and live GetSSRs values. Python performs the float32 subtraction
from the first nonempty row (including non-note-only rows), preserves
same-time distinct native rows, and checks ChartKey, exact source path and
SHA256 against the prepared manifest. Duplicate keys resolving to a
different file are rejected. Source must not change during this experiment.
The desktop sample is read only. The native rows are ground truth for the
Lua GetSSRs path, not yet a standalone simfile parser.

Close Etterna. From the repository root (substitute active theme):
    python scripts/native_mina_export.py prepare --desktop-db pruebasgpt/cache/desktop-ui.db --previous-report pruebasgpt/native-mina-profile.json --folder pruebasgpt/mina-native-rows
    python scripts/native_mina_export.py install --folder pruebasgpt/mina-native-rows --theme Rebirth

Open Etterna and remain on the title menu until the export message.
The diagnostic is a temporary actor appended to the existing title-menu
overlay; it writes only a unique Save/native-mina-<token>.tsv. No scores or
cache are changed by the diagnostic. Theme wrapping is experimental:
if the title menu fails, close Etterna and restore immediately. Backups
are byte-identical; restore refuses to overwrite unrelated edits.
Close Etterna again and run:
    python scripts/native_mina_export.py restore --folder pruebasgpt/mina-native-rows
    python scripts/native_mina_export.py compare --folder pruebasgpt/mina-native-rows --output pruebasgpt/mina-native-compare.json

Five comparisons: live vs new engine with native rows (binding parity),
new native rows vs integer-ms rows (geometry effect), live vs integer-ms
rows (combined error), stored vs live (historical/live differences and
saved precision), stored vs new native rows. Use unchanged .01 tolerance.
Exported chart rows, IDs and local paths are kept locally; the comparison
report has only IDs, vectors and counts. No migration or Dan changes.
This workflow needs real Etterna execution; CI tests the Python protocol,
float subtraction and reversible file edits, not the Lua actor inside
the game.


## 6O.3 — Offline normalizer candidate v1

The exported 80-score experiment yielded 79 comparable charts and exact
live SSR parity (632/632 values), versus 4/79 within .01 with rounded
integer-ms geometry. The unresolved identity remains excluded. This
establishes engine parity for that sample, NOT offline parser parity.

scripts/native_mina_normalizer.py independently reproduces the 48-row
beat grid, per-operation float32 arithmetic, native single-BPM and
multi-BPM interpolation (including final segment based on last judgable
nonempty row), ordered stop/delay/warp events, fake/warp judgeability and
first nonempty row origin. Standard SM/SSC taps, hold/roll heads and
non-note-only events are retained appropriately. SSC chart-local timing
is selected as a whole, with inherited song offset. This is a candidate,
not a production parser. Negative/very high SM BPM, negative SM stops,
unusual or ambiguous syntax, duplicate timing rows, nonstandard SM
timing tags, SSC local timing without explicit BPM, and osu multi-file
shared timing, inherited/variable BPM and holds are unsupported rather
than approximated. osu single-file constant BPM taps are experimental.
No cache namespace or production tracker Python module was modified;
the candidate resides in scripts and is not invoked by the desktop.

Reuse the existing manifest and native TSV; no game startup or theme
installation is needed:
    python scripts/native_mina_normalizer_audit.py --folder pruebasgpt/mina-native-rows --output pruebasgpt/mina-offline-compare.json

Reports include exact row masks/IDs, absolute float32 times, relative
serialized rows, first difference, live and saved SSR comparisons and
per-format coverage; unresolved/unsupported/errors are separate.
Exit nonzero when any requested case cannot be validated or differs.
No existing report is overwritten. The earlier identity mismatch is
expected to keep the whole-batch passed flag false even if the comparable
charts all match. Do not migrate SSR Gain yet; inspect actual results,
extend parser coverage, validate MSD and rating aggregation. Unit tests
exercise synthetic timing/format paths; actual Windows profile remains
the acceptance reference.


## 6O.3.2–4 — OSU loader expansion and precision diagnostics

v1 user validation: 70/71 exact SSR, 64/71 exact serialized geometry,
7 unsupported, one parser error, one unresolved reference. v2 implements
std::stoi integer prefix, variable/inherited timing using native
GetBeatInternal conversion and stored BPS, sibling timing equivalence,
and non-overlapping hold heads with optional lifts (official preference
LiftsOnOsuHolds defaults false). Conflicting shared BPM sources, ambiguous
timing points and overlapping/adjacent holds fail closed. Native cache
timing can be tested separately to resolve shared song timing; this
does not count as standalone source parity.

SongCacheIndex.cpp v0.75.1 stores timing strings with six decimal places
and reloads them via SSC timing parsers; this is a plausible explanation
for residual float32 differences, not yet a confirmed cause. A separate
read-only --cache-timing diagnostic loads chart-local timing when present,
otherwise song timing, using schema version 248 and exact ChartKey/path.
No native cache is edited. Cache freshness is not proven by identity
alone. The native cache is not used automatically by the standalone path.
Run both modes against the same existing export:

    python scripts/native_mina_normalizer_audit.py --folder pruebasgpt/mina-native-rows --output pruebasgpt/mina-offline-v2.json
    python scripts/native_mina_normalizer_audit.py --folder pruebasgpt/mina-native-rows --cache-timing --output pruebasgpt/mina-cache-timing-v2.json

If Save/Preferences.ini has LiftsOnOsuHolds=1, add --osu-lifts to both.
Inspect both reports, especially X6115611993f682e7df5341c723585ae0e8829d68.
No change to SM float32 fast-path pending evidence; no fitted correction.
Legacy negative SM timing remains pending. No Dan or production migration.

## 6O.3 — v10-rc1 limited standalone candidate

This section supersedes earlier v1/v2 limitations where explicitly stated.
Pinned reference: Etterna 0.75.1 (2d706147cc4bcf95a8ceb24dc4f4129be207f803),
MinaCalc 527. No production integration, policy migration or cache writes.

User validation history (same 500-chart expanded native export):
- v6: 459/500 charts, 3213/3500 scenarios, all 25704 comparable SSR values
  exact; 25 unsupported osu charts, 16 unresolved source identities.
- v9: 464/500 charts, 3248/3500 scenarios, all 25984 comparable SSR values
  exact, no regression; 20 order-dependent osu timing charts and 16
  unresolved identities. Holds present in 120 identified source files,
  101 exact. Lifts disabled; no real negative SM timing or overlapping/
  touching osu holds found in the scanned sample. Historical scores are
  separate from live SSR and are not a substitute for live reference.
- v9 Phase 1, Phase 2 and Phase 6O CI all passed. RC validation pending.

Current supported subset: standard 4K SM and SSC, including finite legacy
SM negative BPM/stops converted to warps, explicit SSC chart timing,
and osu variable/inherited timing, hold merging and optional lifts
where deterministic. Emulated cached-load timing uses 3 decimals for
song timing and 6 for chart-local timing. Unsupported/ambiguous input
fails closed. Synthetic Python fixtures test finite warps, hold merges,
lift handling, source variants, tie rejection and acceptance logic; these
are not live-game evidence for every special case.

OSU loader sorts by integer offset with std::sort; equal-offset order
is not specified. The official CI workflow uses windows-2022 and
ilammy/msvc-dev-cmd, without an exact STL implementation pin in that
workflow. Do not substitute Python stable sorting or a guessed MSVC
version. Ties are accepted only when bounded permutations yield invariant
effective timing. Non-invariant or unbounded cases stay unsupported.
An optional native-cache diagnostic is separate and does not promote
the standalone case or certify cache freshness.

ChartKey alone is insufficient: the 16 mismatched source paths were not
byte-identical in v9. RC reports independent geometry for the manifest
variant and every enumerated native 4K variant (bounded at 128). Even a
unique exact native geometry match does not establish the requested
source's identity. No promotion, path rewriting or modification of
production library resolution. Native cache diagnostics require the exact
resolved path and key; no automatic fallback.

Run against the existing expanded export and v9 baseline:

    python scripts/native_mina_normalizer_audit.py --folder pruebasgpt/mina-native-expanded --emulate-cache-timing --baseline-report pruebasgpt/mina-expanded-v9.json --diagnose-exclusions --output pruebasgpt/mina-expanded-v10-rc1.json

The optional exclusion diagnostics read existing simfiles and native
cache.db without writing. All previous exact scenarios must survive.
candidate_acceptance.passed is a LIMITED acceptance of the supported
subset of the identical export, requiring identical inventory and timing
mode, exact comparable results, no regressions and no new exclusions
or errors. The strict top-level passed flag and process exit status
still require full inventory parity; native_parity_proven stays false.
A successful candidate gate cannot authorize a production migration or
generalize to unseen charts or other lift settings.

For real special-case coverage, prepare-targeted scans the existing
manifest for selected source features and creates a fresh native export;
the export records the actual LiftsOnOsuHolds preference. Run with the
matching --osu-lifts flag. The prior export does not record the preference
and cannot prove the alternate setting. If no suitable real charts are
present, record that coverage gap; do not claim live parity from unit tests.
MSD, overall rating, SSR Gain migration and release integration remain
separate subsequent phases.

### 6O.3 acceptance record — limited scope (2026-12-07)

Accepted implementation: 68b324ed146b887c7bef42e9157c542c86c04654
(policy native-simfile-527-v10-rc1). Phase 1, Phase 2 and Phase 6O CI
all completed successfully for that commit (runs 47960908350,
47960908387 and 47960908228 respectively).

User-supplied mina-expanded-v10-rc1.json SHA256:
90dcd0d29e7da53e5302938007e308a2e958ab1924fda9266b0e6ca6f5b270d5
Engine SHA256:
9b8ae618391c9247411cfbd12dc55a9c6aee3f0644f5f3f7015b7eb48a25ca28
Same 500-chart, 3500-scenario export as v9, emulated-cache timing,
osu lifts disabled. Direct comparison of all report rows with v9
found identical records. 464 charts and 3248 scenarios exact,
765140 unique-chart reference rows, 25984 exact live SSR values.
No regressions, unexpected exclusions or parser errors; candidate
acceptance passed. Strict full-inventory passed and native_parity_proven
remain false. The export predates live preference recording.

Excluded cases remain excluded:
- 20 osu charts (140 scenarios): all 20 match absolute geometry and
  serialized rows with separately read native cache timing. This is
  geometry evidence, not an independent normalization or additional SSR
  audit, and does not certify cache freshness.
- 16 source identity conflicts (112 scenarios): different source bytes;
  each native file has exactly one matching enumerated 4K variant.
  15 manifest variants differ in geometry, one matches. None promoted.
- Real-game lift-enabled, finite negative SM timing and overlapping/
  touching osu hold coverage remains unproven in this sample.

6O.3 is accepted as an experimental standalone normalizer with the above
bounded scope; no production adoption is authorized. Freeze this reference
before 6O.4 MSD/SSR verification. Keep the excluded cases visible; do not
silently use cache timing or substitute another source. Further live
special-case validation and independent coverage work remain follow-ups.

## 6O.4–6O.6 — Live validation and gain candidate (not enabled in desktop)

6O.4 matrix: 24 previously accepted charts (12 SM, 3 SSC, 9 OSU);
14 standard rates 0.7–2.0, goals .8/.8999/.9/.93/.95/.965/1.0,
plus SSR at .93 and MSD at rates 1.05 and 1.55. 2400 SSR and 384 MSD
vectors (22272 skillset values). Uses fresh native GetSSRs and GetMSD
with the same native executable hash and exact row/variant checks.
Steps::GetMSD interpolates the standard-rate grid; it is not direct
MinaCalc at arbitrary rates. NotesWriterSSC::MSDsAtRateToString
truncates std::to_string(float) to five characters. Compare both
full and cache representations; require one coherent representation
per chart, exact SSR and exact source geometry. Do not fit a correction.
Cached MSD calculated before timing cache reload may differ even with
the same source. Such differences remain unresolved rather than passed.

6O.5: export the loaded 4K score inventory from ScoreManager's actual
PB pointers (SortSSRs/GetTopSSRHighScore), GetScoresByKey and per-rate
GetScores, plus Profile:GetPlayerRating/GetPlayerSkillsetRating.
Requires SortBySSRNormPercent enabled because HighScore:GetWifeScore
otherwise returns unnormalized Wife. No preference writes. Export
rejects missing PBs, colliding identities, incomplete score lists,
and caps inventory at 200000. Python implements native RateToKey
(10000 units), observed PB identity, eligible non-CC PB first,
CC top-slot fallback, two Overall-SSR top slots per ChartKey,
and final non-CC PB filter. Equal-accuracy non-CC PB ambiguity and
ties at the top-two cutoff fail closed. Aggregate uses float32
search variables, double erfc/pow, 11 steps, 1.05 multiplier, clamp
0..100; Overall averages seven axes. MSVC std::reduce order and
libm differences may affect final float bits; require abs error <=1e-5
on all eight axes, report exact separately. Historical stale TopScore
flags are not exposed by Lua; mismatch blocks gain instead of inventing
a correction. Profile GUID and score-level snapshot remain only in the
local native TSV; the matrix report only includes rating summary and
snapshot availability. Matrix, rating and gain reports bind the exact
native TSV SHA256, not merely the manifest token.

6O.6: experimental CLI native_mina_gain.py, not invoked by desktop.
Requires accepted matrix and a recomputed matching live-rating report,
same export, manifest and engine hash. Re-normalize each candidate and
verify exact source identity/geometry against live rows; no fallback,
no extrapolation above native goal cap. Evaluate strictly improved
normalized Wife against current rate PB, reapply native selection and
aggregate seven axes. Return all eight before/after/delta values, note
no-PB-improvement, rejected cases and cap. A positive projected gain is
hypothetical, not a score or guarantee of real future rating. No changes
to Dan, Ethan, legacy SSR Gain, Library Analysis, desktop DB, or caches.

Commands from repo root with Etterna closed; replace python with local
interpreter. Ensure LiftsOnOsuHolds=0 and SortBySSRNormPercent=1 for
the native snapshot; restore preference afterwards if changed manually.

    python scripts/native_mina_matrix.py prepare --previous-folder pruebasgpt/mina-native-expanded --baseline-report pruebasgpt/mina-expanded-v10-rc1.json --folder pruebasgpt/mina-6o4-matrix
    python scripts/native_mina_export.py install --folder pruebasgpt/mina-6o4-matrix --theme Rebirth

Open Etterna to title menu; allow export to finish, close Etterna.

    python scripts/native_mina_export.py restore --folder pruebasgpt/mina-6o4-matrix
    python scripts/native_mina_matrix.py audit --folder pruebasgpt/mina-6o4-matrix --output pruebasgpt/mina-6o4-matrix.json
    python scripts/native_mina_rating.py --folder pruebasgpt/mina-6o4-matrix --output pruebasgpt/mina-6o5-rating.json
    python scripts/native_mina_gain.py --folder pruebasgpt/mina-6o4-matrix --matrix-report pruebasgpt/mina-6o4-matrix.json --rating-report pruebasgpt/mina-6o5-rating.json --output pruebasgpt/mina-6o6-gain.json

Default gain audit: first six matrix charts, rates 1.2/1.5 and
goals .95/.98, 24 projections at most. Optional --chart-key, --rates,
--goals, --limit. Reports never overwritten. Any nonzero exit can
indicate a refused gate or diagnostic discrepancy; inspect JSON.
CI covers protocol, synthetic rating rules, interpolation/truncation
and counterfactual logic; actual game execution still required.
Production migration remains blocked until live validation and an
explicit opt-in integration with regression and performance checks.

### 6O.5 live-export correction

The first live snapshot returned "No loaded 4K scores". The Lua filter
used the C++ spelling StepsType_dance_single, while the pinned reference's
GameConstantsAndTypes.cpp StepsTypeToString capitalizes both words and
EnumHelper.h LuaXType adds the prefix. Use StepsType_Dance_Single.
The error now reports total PBs, loaded PBs and matching dance-single
PBs; progress is announced at start and every 200 matrix requests.
This fixes the proven enum mismatch, not yet live rating parity.

After restoring the previous overlay with the folder actually used to
install it, regenerate the same matrix with a fresh token and current
actor (do not copy the old actor.lua):

    python scripts/native_mina_matrix.py retry --previous-folder pruebasgpt/mina-6o4-matrix --folder pruebasgpt/mina-6o4-fixed

Install/restore with mina-6o4-fixed and audit that folder. Prior JSON
reports refer to the old export; use new report filenames for all three
phases. The engine and frozen matrix source inventory are unchanged.

### 6O.5 profile activation correction and rating-only retry

The corrected enum snapshot still returned PB total=0 at ScreenTitleMenu.
Rebirth's profileSelect.lua calls PROFILEMAN:SetProfileIDToUse only when
the user selects a profile and enters song selection. The ScoreManager
Lua queries default to the active profile ID. Capture ratings/PBs from
ScreenSelectMusic decorations instead; defer the actor until the screen
has initialized. Do not programmatically select or alter profiles.

The matrix export is independent of profile rating. Reuse the completed
mina-6o4-fixed TSV and report rather than running the 2400 native cases
again. Prepare a separate rating-only export with zero chart cases:

    python scripts/native_mina_rating.py --prepare-rating --folder pruebasgpt/mina-6o4-fixed --rating-folder pruebasgpt/mina-6o5-profile --desktop-db pruebasgpt/cache/desktop-ui.db
    python scripts/native_mina_export.py install --folder pruebasgpt/mina-6o5-profile --theme Rebirth

Select the same published profile in Etterna and enter song selection.
Do not play a chart. Wait for the export notification; close Etterna.

    python scripts/native_mina_export.py restore --folder pruebasgpt/mina-6o5-profile
    python scripts/native_mina_rating.py --folder pruebasgpt/mina-6o4-fixed --rating-folder pruebasgpt/mina-6o5-profile --output pruebasgpt/mina-6o5-profile.json
    python scripts/native_mina_gain.py --folder pruebasgpt/mina-6o4-fixed --rating-folder pruebasgpt/mina-6o5-profile --matrix-report pruebasgpt/mina-6o4-fixed.json --rating-report pruebasgpt/mina-6o5-profile.json --output pruebasgpt/mina-6o6-profile.json

The separate export binds the original matrix token and exact TSV hash,
checks the published profile GUID and matching lift preference, and
records its own token/manifest/TSV hashes in rating and gain reports.
No prior report or export is overwritten. A missing or inconsistent
live snapshot remains a blocker; no approximation from saved profile
ratings is substituted. No production integration.

### 6O.5 failed title-menu profile binding

The title-menu capture may contain an A (GUID/rating) record followed
by B unavailable (zero PBs). That GUID is not authoritative for the
profile-independent 6O.4 matrix. Only B ok binds the original matrix
to a profile; a successful mismatching snapshot still fails closed.
For an unavailable/absent snapshot, use the published desktop profile
GUID and verify the new song-selection snapshot against it. Preserve
the exact original matrix TSV hash, token, root and lift setting.
The rating-only manifest records matrix_profile_binding. No new matrix
export or engine build is needed; rerun the same prepare-rating command.

### 6O.4–6O.5 live results and invariant tie diagnostics

The user supplied matrix for token 0e7895d987ee4a93829fa1d73b095309:
2400/2400 exact SSR vectors (19200 values), all 24 source geometries
and serialized rows exact. MSD cache representation 374/384 exact;
22/24 charts fully match. Two unresolved charts:
X6115611993f682e7df5341c723585ae0e8829d68 (SM, 5 rates, max .12000274658203125)
and Xacd718816d6acf5c2a0de89d21f4b397903c93a9 (OSU, 5 rates, max .07999992370605469).
Original strict matrix acceptance is false. The optional --diagnose-msd
runs the independent unrounded simfile timing hypothesis only on charts
not matching either coherent MSD representation. It reports geometry
and raw/cache-truncated MSD comparison separately, never promotes it.
No native cache, profile or simfile writes. No new game export.

The subsequent active-profile capture succeeded (3597 scores) but
selection rejected an Overall SSR tie at the top-two cutoff. The new
selection accepts a cutoff tie only if all possible tied candidates
contribute the same exact seven-axis vector or all contribute nothing
under the existing selection rules. Non-CC PB accuracy ties are
equivalent only if their eligibility and eligible Overall rank match
when none is the overall PB. Canonical representatives are not evidence
of native score identity. Unequal contributions still fail closed.
Report all blocked charts and tie diagnostics without score keys, and
include expected profile rating even on selection failure. Gain target
selection remains strict about identity; strict full matrix and rating
gates are unchanged. Reuse the existing rating-only export.

    python scripts/native_mina_rating.py --folder pruebasgpt/mina-6o4-fixed --rating-folder pruebasgpt/mina-6o5-profile --output pruebasgpt/mina-6o5-ties.json
    python scripts/native_mina_matrix.py audit --folder pruebasgpt/mina-6o4-fixed --diagnose-msd --output pruebasgpt/mina-6o4-diagnostics.json

### 6O.4–6O.6 observed reproduction and selection-invariance gate

Both previously unresolved charts reproduce all 16 MSD vectors exactly
using original simfile timing plus native MSD cache precision. The
24-chart matrix has 2400 exact live SSR vectors and 384 reproducible
MSD vectors across 22 cache and 2 raw-cache charts. This establishes
observational reproduction, not the actual provenance of each stored
MSD or an automatic rule for unseen songs. Strict passed remains
unchanged. The separate reproduction_acceptance checks every complete
chart against one coherent representation, exact native SSR and
geometry, and matching raw row masks/expected vectors.

The 3597-score, 1525-chart profile has one non-equivalent cutoff tie:
X1f4f3b7a40b28689b7a267187d061e40f65e183a, rates 1.0 and 1.1,
Overall 24.690000534057617. Enumerate every possible cutoff subset,
bounded at 64 total pools. Accept an aggregate only when every pool
gives exactly the same eight ratings before consulting the native
expected rating. Other unresolved PB ambiguity remains blocked. No
claim of exact score identity. Gain checks every possible baseline
pool again for each counterfactual, and still rejects ambiguous target
identity. Gain can use the distinct verified observational matrix
gate, with scope recorded, not a manually changed passed field.
Production remains disabled.

    python scripts/native_mina_rating.py --folder pruebasgpt/mina-6o4-fixed --rating-folder pruebasgpt/mina-6o5-profile --output pruebasgpt/mina-6o5-invariance.json
    python scripts/native_mina_matrix.py audit --folder pruebasgpt/mina-6o4-fixed --diagnose-msd --output pruebasgpt/mina-6o4-reproduction.json
    python scripts/native_mina_gain.py --folder pruebasgpt/mina-6o4-fixed --rating-folder pruebasgpt/mina-6o5-profile --matrix-report pruebasgpt/mina-6o4-reproduction.json --rating-report pruebasgpt/mina-6o5-invariance.json --output pruebasgpt/mina-6o6-invariance.json

The matrix command retains the strict exit status even when the
separate reproduction gate passes. No additional Etterna export.

### 6O.4–6O.6 experimental acceptance checkpoint

Implementation revision: `d6f8bb2441cc24b9abf15bc92e79f291f256e28c`.
All three user-run reports were inspected, including the complete matrix
and every projection. Report SHA-256 fingerprints (reports remain local):

| Report | SHA-256 |
| --- | --- |
| mina-6o4-reproduction.json | `0cb2f3100428a08ddcd060424b4c57480f35fa51e1e55a8ddaada4726f70d917` |
| mina-6o5-invariance.json | `9e56a9e6f42d12f80216bbc96d7c987b260d35d7bbfe71e69c616c26baed88f6` |
| mina-6o6-invariance.json | `5d15517f8a32ba1b03fd412a1e239932eed7ccbde2beb137a937e60927bc4866` |

- 6O.4: 24 charts (12 SM, 3 SSC, 9 OSU), all native row geometry
  and serialized rows exact in cache-emulation mode; 2400/2400 SSR
  vectors (19200 values) exactly match. All 384 MSD vectors (3072
  values) reproduce under the observed dual-representation gate,
  with 22 cache and 2 raw-cache charts, no unresolved charts.
  Strict passed remains false; cache provenance is not proven.
- 6O.5: 3597 scores across 1525 charts; 1859 selected contributions
  in the canonical pool. Both possible cutoff selections produce
  the identical eight ratings, exactly matching the active game
  profile (maximum absolute error 0). Exact native score identity
  remains unproven.
- 6O.6: 24/24 independent projections across 6 charts, rates 1.2
  and 1.5, goals .95 and .98; 21 positive Overall deltas, 3 zero.
  Every one of the 24 SSR vectors equals the corresponding native
  matrix vector (using .965 for .98 effective goal); all baselines
  match the game and every reported delta equals after minus before.
  Both baseline variants were checked by the candidate. Every
  scenario was a new rate PB, all selected, so real replacement,
  nonselected, and no-improvement paths are not covered by this
  live-profile batch. Counterfactual ratings are not independently
  verified by actual gameplay.
- Shared matrix token/export hash and rating token/export/manifest
  hashes match across the applicable reports; engine hash agrees
  between matrix and gain. No production activation.
- CI on the implementation revision: Phase 6O candidate run
  47967933583 and Phase 1 import run 47967933000 succeeded.
  Phase 2 SSR run 47967933283 was still in progress at review.

Close these phases for the observed experimental scope only. Retain
the strict acceptance flags and unsupported 6O.3 cases. Before any
production migration, extend gain coverage to existing PB replacement,
non-improvement, nonselection and ambiguous target cases; independently
validate counterfactual aggregate behavior. 6O.7 should measure runtime,
memory and cache correctness with explicit engine/policy/source/timing
and profile dependencies. 6O.8 should remain opt-in until the remaining
gates and rollback path are verified. No changes to Dan, Ethan, legacy
SSR Gain, production caches or UI are made by this checkpoint.

## 6O.7 — isolated performance candidate

Do not rebuild the accepted native executable. The existing NDJSON
worker already accepts finite batches; matrix audit can opt into
bounded groups of at most eight commands and 32 MiB, with 180 s
timeout per launch. The default unbatched audit path is retained.
The benchmark creates a new dedicated SQLite database (application
ID, schema version, integrity check), with 10000 entries/64 MiB
payload limits. Keys hash the entire exact serialized command plus
engine SHA256, engine path, protocol, normalizer policy and local
runtime/host fingerprint. The cache contains only engine results,
not source paths, notes, profile scores or ratings. Every hit checks
checksum, response schema, argument echoes and finite vectors. Each
run checks actual engine info at least once; no error responses are
cached. No portability or protection against malicious local edits
is claimed. Changes in timing/rows/rate/goals create misses; source
normalization and live identity/geometry checks are repeated even
on warm runs (including shared osu timing). No persistent profile
cache. Engine changes fail closed.

PreparedGain indexes scores by ChartKey, precomputes per-variant
sorted axis pools and invariant baseline; replaces only the target
chart contributions, retaining identical sorted float32 inputs and
the original aggregate_skill implementation. Memoization is
bounded and snapshot-local. All possible baseline variants still
must agree for each projection; target selection rules unchanged.
Baseline must match the separately accepted live audit exactly.
No changes to native executable, production DB, UI, Dan, Ethan or
production Gain.

Run from repo root with the accepted exports, using a new output
folder. The benchmark runs uncached, cold batched and warm reopened
cache, compares every JSON field of each matrix and gain report to
the accepted references, measures normalization/engine request and
total wall/Python CPU time, and checks cache hits/misses/processes.
Also audits existing PB scenarios using native SSR matrix vectors,
comparing the old and prepared counterfactual algorithms. These
are hypothetical regression cases, not independent gameplay.
Optional --trace-memory measures Python traced allocations only,
not native worker RSS; it changes timing. CI includes synthetic
cache invalidation/corruption, prepared gain and actual worker
batch/cache exactness tests. Live Windows performance is pending.

    python scripts/native_mina_benchmark.py --folder pruebasgpt/mina-6o4-fixed --rating-folder pruebasgpt/mina-6o5-profile --matrix-report pruebasgpt/mina-6o4-reproduction.json --rating-report pruebasgpt/mina-6o5-invariance.json --gain-report pruebasgpt/mina-6o6-invariance.json --output-folder pruebasgpt/mina-6o7-benchmark

Inspect benchmark.json; other output files and SQLite remain local.
No production migration. No additional native export required.

Benchmark acceptance additionally requires at least one observed projected
replacement of an existing rate PB and one observed no-improvement
rejection, with exact optimized/reference outcomes for all sampled paths.
Nonselection and ambiguous target rejection are explicitly asserted in
synthetic tests; live-profile coverage is reported separately and is not
assumed. The report includes cold/warm wall-time speedup ratios and
prepared axis calculation time. No minimum speedup is asserted before
measurement on the user's machine.

### 6O.7 observed performance acceptance checkpoint

Implementation revision: `6d25cc93b933f79f3ffae878dd3cce3c1200eaa1`.
User-run benchmark.json SHA-256:
`bf33e4231049e3af9294d9993450c73e56ea4c47f1097169e68a3214208715e9`.
The full report was inspected. Its engine and three reference report
hashes match the preceding acceptance checkpoint; passed is true.

| Measurement | Uncached | Cold batched | Warm reopened |
| --- | ---: | ---: | ---: |
| Matrix wall seconds | 7.1396663 | 5.4219998 | 0.7068702 |
| Gain wall seconds | 1.5930060 | 0.9953599 | 0.8246766 |
| Combined seconds | 8.7326723 | 6.4173597 | 1.5315468 |
| Native process launches | 422 | 86 | 1 |

All six matrix/gain report equality checks and the independent rating
reference check passed. Rating absolute error was zero. The matrix
alone launched 410, 74 and 1 processes, respectively. Warm cache
had 422/422 hits, no misses, 422 entries, 961487 payload bytes and
1540096 file bytes. The one process only verifies engine info.
Measured warm speedups: matrix 10.1004x, gain 1.9317x, combined 5.70x.
All 48 extra hypothetical live-profile scenarios matched reference
exactly: 24 PB replacements (including two nonselected), 24
no-improvement rejections. No ambiguous/invalid case was observed
in that batch; synthetic coverage is separate.

All three CI workflows passed for this implementation revision:
Phase 1 import tests 47969236435, Phase 6O candidate 47969236401,
Phase 2 SSR 47969236420.

Close 6O.7 within the measured experimental scope. This was a single
local benchmark, not a full-library scalability or memory/RSS study.
No independent gameplay validation of counterfactual rating, general
MSD provenance rule, or universal simfile parity has been demonstrated.
Keep production_enabled and native_parity_proven false. Proceed to
6O.8 only with explicit opt-in, isolated caches, source/engine/profile
identity and fail-closed handling, bounded work, rollback to existing
behavior, and separate verification before any default migration.
No algorithms or production settings changed in this checkpoint.

## 6O.8.1, 6O.8.2, initial 6O.8.6 — desktop infrastructure

The development runtime now exposes an isolated NativeMinaService
(scripts/native_mina_service.py). It accepts bounded exact row commands
for MSD and SSR, checks input masks/times/rates/goals and response
identity, uses the unchanged 527 executable, and can normalize an
explicit current source variant with an explicit simfile/emulated-cache
timing choice. Optional supplied native rows must match exactly; this
does not certify their provenance. OSU lifts disabled and bounded
sibling timing fingerprints are checked before and after calculation.
Unverified normalized geometry is marked candidate_only. No integer-ms
legacy conversion, no auto timing selection or silent fallback.

Settings defaults to legacy, with an opt-in experimental selection,
explicit trusted binary SHA-256, and native cache toggle. The status
action does not launch the executable. Test MinaCalc 527 invokes a
fixed synthetic MSD/SSR probe only, with an OS-held update lock and
bounded subprocess timeout. No webview-controlled executable or
arbitrary calculation inputs. A changed binary is refused until
explicitly pinned. Packaged runtime reports unavailable until 6O.8.7.
Existing production engine paths and Reload command are unchanged.

Dedicated native cache: alongside the desktop DB, under
native-mina-527-v1/engine-results.sqlite3, isolated from inventory,
state, desktop and benchmark databases. Reuses 6O.7 EngineCache
with schema/checksum/echo validation, exact row identity, 10000
entries/64 MiB payload bounds and OS-held session lock. Cache disabled
uses direct validated execution; corrupt/full cache fails explicitly,
no automatic deletion/fallback. Cache key is the exact computation,
so identical rows may share outputs regardless of profile or source;
source identity and timing dependencies are checked independently.
A future full-library policy must add safe retention/eviction and
cancellation, not silently increase bounds. Existing 6O.7 reports
and engine hash remain unchanged.

No production feature calls this service yet. Library Analysis,
SSR Gain, rating, Dan, Ethan and Reload use their current paths.
The selector is a diagnostics opt-in only, not a live engine migration.
The runtime orchestration file is intentionally in the existing
conservative backend namespace; expect a one-time cold Reload after
this code update. No need to Reload merely to test the new settings.
Unit and native-engine integration tests are added; actual desktop
validation is pending. Packaging, independent gameplay validation,
universal geometry/MSD provenance, and production migration remain
separate gates.

An explicit Clear native cache action validates the dedicated database
application/schema ID and integrity before deleting only its results,
then vacuums it under the OS lock. Unknown/corrupt databases are not
deleted. Settings and other databases are unaffected.

After saving the validated development engine pin and enabling the
native experimental selector, run the integrated service audit against
the already accepted full 6O.4 matrix:

    python -m scripts.native_mina_service_audit --db pruebasgpt/cache/desktop-ui.db --folder pruebasgpt/mina-6o4-fixed --reference pruebasgpt/mina-6o4-reproduction.json --output-folder pruebasgpt/mina-6o8-service-audit

It uses the desktop settings/cache, splits the existing per-chart
matrix into bounded service calls, and requires full report equality
with the frozen accepted reference. The strict matrix exit status is
not relaxed. service-audit.json is the compact report. No profile
update or game export. Repeat with a new output folder for a warm
cache audit. Source provenance limitations remain.

### 6O.8 infrastructure acceptance checkpoint — cold service audit

Implementation revision: `45580a8309b40f6de1fe6006f1c6738c8037b0f0`.
User-run service-audit.json SHA-256:
`ae36d902804653596eea3778f727e1f12b6f443eb4fb96bae42d39e1f9560e44`.
The uploaded compact report was inspected. Its reference SHA-256
`0cb2f3100428a08ddcd060424b4c57480f35fa51e1e55a8ddaada4726f70d917`
and engine SHA-256
`9b8ae618391c9247411cfbd12dc55a9c6aee3f0644f5f3f7015b7eb48a25ca28`
match the accepted earlier checkpoints. Report passed and exact_reference
are true. The unchanged dual-representation acceptance reports 2400 SSR
vectors, 384 MSD vectors, 22 cache/2 raw_cache charts, no unresolved charts,
and cache_origin_proven false. The service handled 410 requests, 410
misses, zero hits, 74 processes, and 7.5029218 wall seconds.

This is the real-matrix cold regression through the integrated
calculate_rows adapter using desktop settings and the dedicated cache,
not independent validation of the full calculate_chart source-resolution
route, live game results, general MSD provenance or production readiness.
The compact report declares full reference equality; the generated
matrix itself was not supplied for independent comparison this turn.

All five CI workflows passed on the implementation revision:
Phase 1 import tests 47980636578, Phase 2 SSR 47980636560,
Phase 6 desktop UI 47980636627, Phase 6M portable candidate 47980636634,
and Phase 6O native MinaCalc candidate 47980636651.

Cold service acceptance recorded. Repeat against the same reference,
same desktop settings, same executable and same cache, using a new
output folder (mina-6o8-service-audit-warm). Expected exact_reference
and passed true, 410 hits, zero misses and one native info process.
Do not clear cache or rebuild engine between runs. The Settings UI
synthetic probe and visual behavior have not been independently
confirmed in the uploaded report. Production remains disabled.
Automatic eviction, full-library scaling, packaging and feature
migration remain separate work. No code changes in this checkpoint.

### 6O.8 infrastructure acceptance checkpoint — warm service audit

Implementation revision remains `45580a8309b40f6de1fe6006f1c6738c8037b0f0`.
The uploaded warm service-audit(1).json was read directly and its SHA-256
computed as `cfd439110878a6757b1d16bce111cadd10c6cecb1f2d2fc53d567f0979e397b7`.
The cold report hash was also rechecked and matches the preceding record.
Engine and reference hashes are unchanged. Both exact_reference and
passed are true; all reproduction_acceptance fields agree with cold.
All 410 requests hit the persisted cache, no misses, one native info
process, wall time 1.465126 s versus cold 7.5029218 s (5.121x speedup,
80.47% reduction). No unresolved charts in the observed reference scope.

Accept 6O.8.1 and the bounded 6O.8.2 infrastructure within the measured
development-service scope. Initial 6O.8.6 opt-in settings are implemented;
the compact report confirms use of the saved configuration but does
not independently verify Settings UI interaction or the synthetic probe.
The full matrix files were not uploaded for independent comparison.
Retain production_enabled false, cache_origin_proven false, and no
universal native parity claim. Before full-library operation, implement
safe bounded cache retention and cancellation, source identity checks
and explicit provenance/compatibility handling. Next planned integration:
6O.8.3 Library Analysis, retaining legacy defaults and isolated outputs.
No code or production behavior changes in this checkpoint.

## 6O.8.3 — experimental native Library Analysis

Explicit second Library Analysis engine (native527); existing Dan analysis
and native-cache Charts remain unchanged. No legacy prefilter: calculate
one 14-rate MSD command per installed source variant, then apply the
selected skill/MSD/rate range to completed grids. The 12-chart benchmark
samples across the entire installed inventory. One native worker/session
under the existing job/update locks and CPU resource policy. Pause and
cancel stop between charts; an active engine request is bounded to 90 s.
Completed chart results persist. No player score/rating/credit writes.

Fixed emulated-cache normalization and cache-format quantization,
Float32 native interpolation at 0.05-aligned rates. Store full precision
and cache-format vectors for all eight axes. Compare all 14 rows to the
stored Etterna cache as one coherent vector; report exact_cache_match,
differs_from_cache or missing_reference. Do not switch to raw timing to
improve a match. Current source candidate only, not proof of cache origin
or historical ChartKey; unverified, unsupported or stale maps have no
527 values, never legacy fallback. Exact installed path/unique cache
entry, selected source ordinal, file and OSU sibling hashes plus lifts
preference checked during run/resume. Chart query checks current inventory
identity and source metadata (not a fresh full cryptographic audit).
Full hashes rechecked on every analysis. Separate chart DB
library-native527-v1/charts.sqlite3, one result per current chart, bounded
25k entries/16 KiB per record, checksum and namespace. Only its absent
or outdated namespace rows are pruned after scan; legacy DB unaffected.
The disposable exact-command cache uses opt-in FIFO eviction within
existing 10k entry/64 MiB payload limits in library mode; benchmark
and other service defaults unchanged. Full-library timing not yet measured.
UI: Library Analysis engine selector and separate 527 MSD experimental
Charts view, with comparison state and provenance on map detail.
Recommended/Dan/Ethan/SSR Gain/general rating remain unchanged.
One-time legacy checkpoint invalidation possible due runtime orchestration.

Failed source/variant attempts are recorded separately from valid grids
with explicit unsupported/unresolved states and bounded diagnostic reason.
The view distinguishes stale and not-analyzed results, without substituting
saved game MSD. Failure reasons are labeled as last attempts, not fresh
proof. Diagnostics retry on resume. The frontend avoids requerying the
whole native library after every progress tick while a scan runs; final
and paused/cancelled states refresh the view.

### 6O.8.3 — initial installed-library benchmark checkpoint

User-uploaded status(1).json SHA-256 (computed from uploaded bytes):
`0e83cf7429dbe20a8f16bae08afa8a889f6b15ae87536fd29003278e90ce7e54`.
The report is complete, engine native527, sample_limit 12, Overall
0–1000, 0.70–2.00x step 0.05. All 12 charts calculated, zero reused,
zero failed; 12 exact_cache_match, zero differs_from_cache, zero
missing_reference. This corresponds to 168 grid vectors (1344 axis
values) and 324 matching chart/rate combinations including interpolation.
12 engine cache misses, zero hits. Elapsed 6.85 s, compute 1.2 s,
139.612 grid vectors/s. CPU 3.125 s, average 3.806%, configured cap 25%,
peak committed memory 67.23 MiB, 25 total processes, no resource warning.
The report does not include chart-level grid values, source identities
or executable hash, so the reported comparison is not an independent
per-vector audit. Exact cache matching is not proof of original timing
provenance. No production parity or compatibility claim beyond the sample.

CI: native and desktop UI passed on both d6f5e97 and 8883546;
native workflow 48163727265 and import workflow 48163727409 passed on
b721d1c, SSR workflow still running when checked. Next: resume the same
12-chart sample without changing settings, engine, files or cache;
expect cached 12, calculated 0, failed 0, exact_cache_match 12. Then run
full inventory with the same range, validate coverage, failure states,
comparison rates, resource use, and pause/resume. No code changes here.

## 6O.8.4 — desktop SSR Gain candidate

Selecting native527 in Settings now routes SSR Gain exclusively to the
527 service. Legacy is still the explicitly selected default until
promotion; no fallback when native527 is selected. Training, Improve
PB, historical progression, published rating, Dan and Ethan unchanged.
Primary-engine target: promote MinaCalc 527 across native MSD/SSR
features after validation, packaging and rollback gates.

The new candidate route reads the exact current published profile
(hash and all ScoreKeys checked), current installed 4K cache membership,
explicit SortBySSRNormPercent=true, and all saved PB competitors.
It rejects incomplete fields and non-equivalent overall PB ties;
equivalent ties may use a canonical representative. Native 6O.5
selection variants and 6O.7 PreparedGain reconstruct all eight axes;
require invariant ratings and max absolute difference <=0.0001 from
saved GeneralData. This is a saved-profile reconstruction, not
independently verified live SCOREMAN PB or TopScore identity.
No calibration to the saved rating. Baseline failure blocks projections.

Only current native library grids with exact stored MSD match and a
unique installed ChartKey are admitted. Historical accuracy model
uses valid NC 527 scores with matching source variants and native MSD
grids; no legacy MSD/SSR strength substitution. Strict source and
sibling hashes plus exact serialized-row identity are rechecked
before accepting target SSR. Fixed emulated-cache timing policy;
MSD agreement is not proof of native SSR geometry. Native Float32
PB improvement, top-two selection, all-axis gain and SSR values;
goal cap reported independently from hypothetical achieved goal.
Bounded 24-candidate/45-second shortlist, max 3 per ChartKey;
engine request up to 12 seconds, cache FIFO only for disposable outputs.
OS update lock, no persisted ratings, no score writes.
Full-library validation of 6O.8.3 still pending. The 12-chart benchmark
does not establish sufficient historical model coverage. Audit CLI
supports baseline-only and full recommended gain. Actual user-profile
baseline, projections, UI and gameplay remain unvalidated.

Saved XML baseline tests cover complete score inventory, stale profile
rejection, and exact eight-axis comparison on a synthetic profile.
Projection tests reject a changed serialized row identity. Float32
0.70x historical rates are accepted; returned source grids are
strictly revalidated before results leave the backend. None of these
checks replaces real user-profile and gameplay validation.

Development validation commands (new output filenames; never overwrite):
    python -m scripts.native_mina_desktop_gain --db pruebasgpt/cache/desktop-ui.db --baseline-only --output pruebasgpt/mina-6o8-gain-baseline.json
    python -m scripts.native_mina_desktop_gain --db pruebasgpt/cache/desktop-ui.db --min-rate 95 --max-rate 105 --skill Overall --output pruebasgpt/mina-6o8-gain-desktop.json

Use current published profile, native527 selected and pinned, and
a sufficiently analyzed native library. Baseline-only does not require
library grids. If it blocks, inspect the report before relaxing any
selection or eligibility rule. No Reload is required just to install
these presentation/experimental script changes; Reload only if the
saved profile is newer than publication.

### 6O.8.4 — profile parser diagnostic classification

The original saved-baseline gate rejected every importer diagnostic.
Allow only the existing in-memory XML character-recovery warning when
the recovered XML has no replacement characters in structural rating
names, score keys/rates, eligibility, normalized accuracy, skill SSR
vectors or saved rating fields. All other parser diagnostics remain
blocking, with up to three actual reasons in the report. The accepted
recovery warnings are retained in successful baseline proof. Existing
full ScoreKey inventory, file SHA, selection ambiguity, and eight-axis
rating checks remain mandatory. No profile file writes and no change
to the global importer. The user's specific diagnostic has not yet
been inspected; this does not guarantee that their next audit passes.
The SortBySSRNormPercent gate is unchanged pending independent
verification of PB behavior with that preference disabled.

### 6O.8.4 — published inventory scope

The desktop make_rows() deliberately skips ignored_non_4k scores,
whereas read_profile() returns all saved scores. The previous strict
set equality was therefore too broad. For omissions only, require the
configured last_report to match the published timestamp, profile
SHA-256 and calculated/final ratings, and its full score identities
and rates to match the saved profile. Require every omitted score
(and only omitted scores) to have ignored_non_4k status with scope
evidence, and no omitted score to belong to current installed 4K
ChartKeys. Extra desktop scores, undocumented omissions and stale
reports fail with counts. No change to rating inputs or publication.
Report the accepted exclusion count as published_non4k_exclusions.
The specific user's missing score identities remain unobserved.

### 6O.8.4 — native saved SSR omission and normalized PB preference

Verified upstream Etterna revision 2d706147cc4bcf95a8ceb24dc4f4129be207f803:
src/Etterna/Models/HighScore/HighScore.cpp, HighScoreImpl constructor,
CreateEttNode and LoadFromEttNode (lines 119–145, 220–225, 343–349).
The writer omits the complete SkillsetSSRs block unless Wife and Overall
are positive and the grade is not failed. The reader starts with an
all-zero array and leaves it unchanged when the block is absent.
For an empty saved vector, reconstruct these loader defaults, mark
ssr_source=xml_loader_default_zero, retain PB competitors, exclude
defaulted rows from the historical accuracy model, and report counts
and up to ten affected ScoreKeys. Nonempty partial/malformed vectors
still block with field-specific diagnostics. These are not live
calculated SSRs. All eight baseline axes must still match within
0.0001; no tolerance relaxation or XML changes.

Also verified src/Etterna/Singletons/ScoreManager.cpp, AddScore
(lines 70–96), HandleNoCCPB (490–508), LoadFromNode (1281–1348).
Internal overall and no-CC PB comparisons use GetSSRNormPercent
regardless of m_bSortBySSRNorm, which affects bestWifeScore/display
ordering. Remove the display-preference gate from the saved-XML
desktop candidate route; the prior live Lua export preference gate
remains because its accessor semantics differ. Preferences.ini is
still observed for concurrent changes. The exact user's score
contents are not available; the new audit will determine whether
the failure was a normal omitted block or a partial vector.

### 6O.8.4 — real saved-profile baseline acceptance

User-provided mina-6o8-gain-baseline-v6.json was inspected directly.
SHA-256 of uploaded bytes:
`62561a2e0fe236e506a947693f5629004a77ffc39bdb0875e13fecc71b90792a`.
Report passed=true, production_rating_changed=false.
Engine SHA-256 matches prior accepted binary
`9b8ae618391c9247411cfbd12dc55a9c6aee3f0644f5f3f7015b7eb48a25ca28`.
Saved profile SHA-256
`a4f11d1300d315fa34e0252f687e7764e55567e0375ef415f4b837d895b77079`.
Repository head when checked: 074b64c6c5056efcacb0859202b8476104947f02;
the report itself does not bind a source revision.

All eight reconstructed ratings equal saved GeneralData at its
six-decimal precision. Overall 26.42549705505371 vs 26.425497,
maximum absolute error 4.975585952138317e-7 (Stamina), tolerance 1e-4.
3719 saved scores; 3611 within current installed 4K cache membership;
108 excluded from that membership, including one documented desktop
non-4K omission. 75 empty SSR vectors were reconstructed as native
loader defaults; 57 failed, 70 invalid, 24 other-version, zero eligible
under current selection rules (counts overlap). The previously
blocking ScoreKey appears in the defaulted sample. Four invalid UTF-8
bytes recovered in memory, with no rating-relevant replacement
characters under the gate. Two top-two selection variants yielded
invariant ratings; zero equivalent overall-PB ties. Normalized
PB accuracy field is SSRNormPercent, regardless of display sorting.

Accept the saved-profile baseline checkpoint only. No independent
proof of live PB identity, no direct full-precision live comparison
for this newer profile, no new SSR projections in this report. The
full Library Analysis and actual desktop SSR Gain recommendation
audit remain pending. The native primary-engine promotion remains
gated on integration and validation.

CI on 074b64c: Phase 1 run 48169391010 and native Phase 6O run
48169390981 failed on the same synthetic null-vector test, due to
struct.pack raising struct.error for None before validation.
This commit validates numeric saved inputs before Float32 conversion
and retains the existing bounds and diagnostic rejection, without
changing valid-input rating math. New CI must confirm the fix.

### 6O.8.3 / 6O.8.4 — full-library and desktop gain evidence (2026-12-08)

Uploaded report bytes verified with SHA-256:
- status(2).json: d8d50b74729f05fc4d18df02a457718016cd4cbc7c2dee1ccecc75d1d8e3f9c0
- mina-6o8-gain-desktop.json: a23075125f3ac16b3141eb2b5f031f49cd280eb996b92e160ec8d7c1db48bba5

Previously recorded benchmark.json, service-audit.json, service-audit(1).json,
status(1).json and mina-6o8-gain-baseline-v6.json SHA-256 values were also
rechecked against the mounted original bytes; all five match.

Full native527 library job: complete, sample_limit=0, Overall 0..1000,
70..200 step 5. All 9983 charts attempted; 9732 newly calculated, 12
reused, 239 failed. 9744 valid calculated/reused grids (97.6059%);
9279 exact stored-MSD matches (92.9480% of inventory, 95.2278% of
successful grids); 465 differences, no missing reference among
successful grids. 136416 grid vectors, 1091328 skillset components
represented by successful grids; 263088 matching interpolated/anchor
rates. Last failure "Order-dependent osu timing points" is only
the final error, not a classification of all 239 failures.
No independent full-library live SSR or timing origin evidence.
Elapsed 1306.61s, compute 1305.08s, 104.398 newly calculated
vectors/s, 81 engine cache hits / 9651 misses, CPU average 7.612%
(cap 25%), peak commit 173.676 MiB, 19303 recorded processes,
no resource warning. Full warm/resume and pause/cancel tests pending.

Desktop gain: passed=true, production_rating_changed=false;
Overall, rates 95/100/105, 9026 admitted grids of 9983 inventory.
Current-grids code requires unique ChartKey, exact cache match and
current source stat validation; the 253 difference between exact
grid count and admitted count is not attributed to specific causes
without per-chart diagnostics. 21331 candidates, 547 non-PB
improvements rejected before evaluation, 24 evaluated, 24 returned,
0 skipped, capped/truncated=true. 11.5807722s elapsed. All 24
distinct ChartKeys report exact MSD agreement; all 24 target 0.9034
(normalized), moderate model confidence with six local sample maps.
All 24 reported before/after/delta vectors are internally
arithmetically consistent on all eight axes, as checked directly
against JSON. Baseline 26.42549705505371, saved 26.425497,
max error 4.975585952138317e-7, same profile SHA as v6 baseline.
Best evaluated: Chordjack Joker Dan 1.05x, projected Overall SSR
28.0539493560791, gain 0.02249908447265625, resulting Overall
26.447996139526367, Chordjack +0.13650131225585938,
Stamina +0.020999908447265625. No evaluated recommendation
replaces an existing rate PB (previous_goal=null on all 24).
These are separate counterfactuals, not additive gains. Search
truncation precludes global optimum claims. Report does not bind
engine SHA or source revision independently; no new live game SSR
or exact PB identity proof.

Accept 6O.8.3 full-run execution evidence and 6O.8.4 real desktop
candidate route checkpoint, NOT universal parity or production
promotion. Outstanding: classify 465 mismatches and 239 failures,
explain 253 additional grid exclusions, verify live SSR projections
and rate-PB replacement, improve shortlist diversity/latency,
warm/resume and full end-to-end checks. Do not require a new full
library run just for documentation or frontend changes. Continue
6O.8.5 integration behind explicit native candidate mode while
preserving validated legacy rollback and unchanged Dan/Ethan paths.

CI checked: 3dfe4d7 Phase 1 48169898149 and native 48169898138
success; d236956 Phase 6 desktop 48170991698, portable
48170991539, Phase 1 48170991622 success. ETA is a frontend-only
rolling observed-throughput estimate; these workflows do not prove
real-world prediction accuracy.

### 6O.8.3/4 — diagnostic follow-up, without cache invalidation

Do not modify native_mina_library.py, normalizer, matrix, service, perf
or other library namespace inputs for the initial triage. The new
native_mina_library_triage module reads existing chart results/issues
and current inventory under the update lock. Counts admission reasons
in the same priority as current_grids, source metadata staleness,
failure reasons by format, mismatch magnitude/axes from stored grids
and whether full-precision values already match the cache. No
calculation, cache eviction, source writes or admission-policy changes.
Metadata validity is not a new full source hash or live parity proof.
The report may differ from previous status.json if the inventory changed.

Native desktop gain now reports observed configuration, baseline,
grid scan, model, shortlist, projection batch and final validation
durations, plus projection call count and time. No rating math or
shortlist change. Use these measurements before optimizing. Candidate
shortlisting currently favors difficulty over actual projected gain;
the 24-projection cap is not an exhaustive optimum search.

Next: use triage to select small stratified cases for independent live
row export / raw-vs-emulated timing comparison. Order-dependent osu
timing needs native cached timing provenance, not an arbitrary sort
tie-break. Duplicate keys require proof of equivalent geometry across
variants before loosening exclusion. Future namespace migration must
preserve unchanged proven grids only with explicit dependency proof,
not blindly reuse prior results. No universal parity claim.

### 6O.8.4a — measured triage and bounded recovery candidate

Verified uploaded original bytes SHA-256:
- mina-library-triage.json: 3ace5c319de353c968a7e5e3eb8d04fe0e8bd33bafeef300742344ac6396650f
- mina-gain-performance.json: 08000a796b95c84e43c054f33ac4ea6d1bd55c3c707380ed883aaada83b1a344

9983 inventory, 9026 admitted, 465 mismatches, 253 exact grids excluded
only by duplicate key, 239 failures. No stale/orphan records reported.
Failures: 145 order-dependent osu timing (67 same-offset, 78 state
bound), 55 UTF-8, 12 variant identity, 7 orphan hold tails, 7 4K loader
rejections, 6 duplicate BPM rows, 4 legacy warp initial BPM, 3 collapsed
note rows. Of 465 differences, 338 <=0.1, 114 >0.1 through 1, 13 >1;
median 0.07999992370605469, maximum 2.8600006103515625; 146 round to
0.08; 56 single components, 134 Overall exact, zero full precision
exact. Duplicate variants represent 130 ChartKeys, 117 groups (239
files) have every variant reported exact, but geometry not proven
by triage alone.

Gain passed, 24 recommendations, 21331 candidates, same baseline and
top gain. 9.991503s total; grid_scan 4.945484, baseline 1.714558,
projection_batch 2.662407 (24 calls 2.585616), shortlist .468706,
personal_model .160352, configuration .007542, final .032424.
6.660042s in baseline + grid scan; prioritize snapshot/index reuse
before persistent Rust or batching. Current one-shot backend requires
a safe session invalidation design; no speedup claim yet.
CI on e915aa8: Phase 1 48184882937, native 48184882811,
Phase 2 48184882804 success.

Allow equivalent duplicate candidates only when every installed member
has current exact grid, same serialized rows hash/count, timing, engine
and full/quantized grid. Strict source hash checks at admission and
final validation of all admitted duplicate members. Keep variant links
for historical observations; candidate scan deduplicates equivalent
ChartKeys after filtering, so no alias crowds the shortlist. Native
rating still groups by ChartKey. No duplicate live identity claim.
Reports include admitted/blocked duplicate groups and unique grid keys.

Add native_mina_timing_probe: bounded 24 mismatch/16 osu-failure sample
stratified by format/error or recorded failure reason; compare independent
simfile and actual native cache timing hypotheses to stored MSD, never
promote one based on agreement. Reuse verified variant/source proof
for mismatches; resolve failed osu variant as in existing library path.
No library or engine cache writes; same namespace. No live SSR or
geometry parity claim. UTF-8 and other loader changes pending targeted
evidence and safe namespace migration. No full library recalculation.

## 6O.8.4f/g/h — Bounded gain optimization checkpoint

Share one read-only native metadata snapshot between the saved baseline and
library scan, retaining inventory-token checks and strict final source checks.
Group up to three SSR commands for an identical chart variant; use the same
individual request keys, source proofs, engine and rating counterfactual.
Default budget remains 24. CLI-only --candidate-budget (24..192) and
--diverse-shortlist explore alternative skill/rate/integer-MSD strata, with
half the budget retaining original priority and the existing 45-second
budget. Compare original and wider modes before changing desktop defaults.
No persistent session index, baseline cache, library namespace change,
production migration, or automatic admission of timing discrepancies.
Native-cache audit: 3388/3388 comparable scenarios exact; 112 unresolved.
Raw simfile: 2723/3213 exact geometry, maximum SSR error 0.589998.
MSD agreement alone is insufficient to select runtime timing.

## 6O.8.4f/g/h — Multichart and impact candidate

CLI-only --multichart shares up to eight independent SSR commands per
transport, with exact per-variant source snapshots and individual cache
keys. --impact-shortlist ranks by positive MSD headroom relative to the
saved rating axes; it is a heuristic, not SSR, an upper bound or parity.
The final ranking still uses exact-command counterfactuals. Saved baseline
is reused within the same process only after profile hash, inventory token,
installation, engine and publication checks. The library scan remains fresh.
Desktop shortlist defaults and production rating are unchanged pending real
benchmarks. No change to the existing library namespace.

## 6O.8.4e/f/h — Session records and dominant skill accuracy

Legacy SM geometry-only recovery permits MUSIC and BANNER values with the
same delimiter restrictions; paths are never resolved or opened. Recovered
records are not automatically admitted. The session cache retains only
checksum-verified decoded library records under database/WAL/journal stat
tokens and namespace; every request rebuilds current path identity and
checks source dependencies, with strict duplicate/returned source checks.
Impact v2 uses only the dominant-skill observed accuracy cell and allows
one projected rate per ChartKey. No Overall fallback for sparse samples.
This is a best-performance envelope, not a calibrated success probability.

## 6O.8.4e/f/h — Isolated recovery overlay, incremental scan, model evaluation

The explicit --admit recovery flag writes only exact MSD candidates to a
separate namespace derived from the existing library and recovery code.
SSR Gain merges only missing primary records, rechecks source identity and
duplicate equivalence, and reconstructs recovered geometry with the same
repair policy before executing exact SSR commands. BACKGROUND is allowed
under the existing delimiter constraints. No original files are edited.
Session scans reuse unchanged SM/SSC stat digests after fresh lstat and
path resolution, sharing osu sibling snapshots per directory per request.
Strict selected/duplicate source hashing remains. This is not a filesystem
watcher or proof of historical cache origin. UI offers both accuracy models;
selected remains the default pending disjoint chronological holdout results.
The holdout measures historical best accuracy, not first-attempt probability.

## 6O.8.4f — Logical SQLite guard and controlled A/B

The primary library retains physical-token invalidation, with exact
checksum-verified record comparison on token changes. The recovery overlay
is compared logically before/after projection to tolerate WAL housekeeping
without accepting changed records. The previous source scan is the default
pending A/B evidence. --ab warms both scan modes then executes ABBA in one
process, compares complete admitted record fingerprints and recommendations,
and retains every result and diagnostic. Fingerprint time is reported separately.

## 6O.8.4h — Experimental hybrid accuracy

Impact v3 is CLI-only, Overall-only, with fixed regularization k=12.
Dominant evidence is required; blend with supported Overall estimates or
retain dominant-only evidence. Blended quantiles are descriptive, not
calibrated prediction intervals. The chronological backtest evaluates
three windows (60–70%, 70–80%, 80–100%), removes held-out ChartKeys from
training within each fold, and reports actual capped/rounded target errors
and paired comparisons by dominant skill. Folds may overlap in ChartKeys;
no pooled independent-sample or untouched validation claim.

## 6O.8.4b/c/e — Fixed timing provider and remaining metadata

LYRICSPATH follows the metadata path rules; BGCHANGES recovery is confined
to the first filename field of conventional comma-separated entries with a
finite beat and no ambiguous delimiters. New recovery code changes only the
isolated overlay namespace: rerun --admit, never delete the main library.
The fixed native-cache provider snapshots source and timing dependencies,
verifies ordinal and optional supplied native rows, and can report separate
reference and computed MSD grids via timing_probe --native-only.
Neither MSD equality nor cache timing identity establishes historical cache
origin. Native timing candidates remain diagnostic; no automatic promotion.

## 6O.8.5 — Saved and live rating shadow

The read-only rating_shadow CLI reconstructs the current saved-profile
baseline and reports the selected score counts. An optional existing
rating-only export is bound to the same profile/root and compared by
ScoreKey, all eligibility fields, Float32 SSR values, and PB flags.
Matching aggregate ratings alone are insufficient for PB identity.
No publication or production admission is performed.

## 6O.8.4f/h — Incremental default and hybrid UI

The ABBA benchmark demonstrated equal admitted-record fingerprints and
recommendations on the tested installation. Incremental is the default;
--scan-mode legacy remains available. A bounded one-entry model and decoded
library session cache compares the actual SQL rows and linked grid inputs
on each call, with no stale source verdict reuse. Impact v3 is exposed for
Overall only; v1 remains default. Hybrid component medians, weights and
sample sizes are shown explicitly. Benchmark supports --impact-v3.

## 6O.8.4b/c — Independent live geometry overlay

Run timing_probe --all to examine the entire current mismatch and ambiguous
osu timing populations. live_geometry prepare consumes the diagnostic probe
only as a shortlist, excludes ambiguous ChartKeys, and binds each capture
case to current source/ordinal/inventory. Audit demands exact raw row IDs,
masks, absolute times, serialized geometry and exact eight-axis live SSR
at two fixed scenarios. The stored MSD reference and computed native grid
remain separate even if they disagree. Explicit --admit writes a separate
namespace; SSR Gain --live-geometry opts in, with strict re-normalization
and timing binding on projection. Existing exact records take precedence.
A changed cache binding excludes the overlay; no promotion into production.

## 6O.8.5 — Permanent diagnostic shadow

Development native527 Reload runs a read-only saved rating reconstruction
only after successful production publication, under the existing update lock.
Its report and elapsed time are separate from the publication verdict;
shadow failures never replace the published rating. Settings also provides
an explicit check. Standalone rating_shadow --prepare-live FOLDER creates a
rating-only capture bound to the currently published profile and root, without
requiring an older matrix. Install/restore through native_mina_export and
capture in song selection with SortBySSRNormPercent enabled. Then audit
with --live-folder. The live comparison remains a separate evidence gate.

## 6O.8.6 — Verified geometry UI and rating preview

Native SSR Gain uses the verified overlay by default; exact-only remains
selectable. The UI reports missing/stale overlays and actual admitted count.
The original overlay namespace and strict timing binding are unchanged.
Re-run the original live geometry audit with --admit after a cache change;
only current, independently reverified records can be republished. Do not
delete the capture. Estimated PB accuracy and effective SSR calculation
accuracy are distinct (the native engine caps the latter at 0.965).
The profile rating selector is a read-only preview: the saved rating remains
default and is the explicit fallback for failed or mismatched publication
validation. No production admission is implied. Benchmark accepts
--live-geometry and --ab-rounds, reporting engine cache hits and processes.

Geometry preparation now reuses request-local resolved paths and bounded
normalized rows, but checks source bytes, geometry digest and current timing
binding on every projection. SSR diagnostic module
native_mina_live_ssr_diagnostics replays only blocked charts and reports
per-scenario per-axis deltas and Float32 ULP distances, without admission.
Optional portable builder flags --mina527, --mina527-sha256 and
--mina527-notices stage pinned binary, scripts and reviewed license notices
for a candidate. Packaged execution remains disabled pending smoke and
runtime migration; existing portable build path is unchanged.

## 6O.8.6 follow-up — projection profiling and selective revalidation

Benchmarks report nested geometry preparation, pre/post source checks,
batch serialization, engine/cache transport and exact counterfactual times.
The bounded rating memo is scoped to the validated PreparedGain instance,
full chart/rate/target/SSR vector, and invalidated on baseline change;
--no-projection-memo provides the control. It never bypasses source checks.
The blocked SSR diagnostic now compares forward, reversed, isolated and
repeated uncached engine requests. No tolerances are changed.

native_mina_geometry_revalidate uses the existing overlay namespace. It
retains unchanged records, and rebinds a record after a timing token change
only if the captured absolute geometry and exact serialized rows are
reproduced with the same source bytes, engine and MSD reference. Previously
blocked records require fresh exact SSR checks. Use --admit only after
reviewing the report; the original full audit remains available.

native_mina_offset_coverage is a read-only coverage study, not a predictor.
InputData v3 validates score identity/rate and contains recorded song/global
offsets; historical visual delay is not present. V2 offset summaries require
matching judgment totals; centered Wife3 is a descriptive sensitivity
estimate, not a replacement for SSRNormPercent. Portable smoke now checks
the optional staged native executable under embedded Python; runtime
activation and license review remain gated.

native_mina_rating_transition compares two rating-only live captures of
the same profile and pinned engine, with a successful prior audit and a
fresh current audit. It requires at least one newly observed eligible
ScoreKey and exact current live rating equality. PB changes and removed
keys are reported; no production rating is written or admitted.

## 6O.8.4i — Replay evidence correction

At pinned upstream 2d706147cc4bcf95a8ceb24dc4f4129be207f803,
GameConstantsAndTypes.cpp:147–153 serializes HNS_Missed as MissedHold;
HighScore.cpp:195–214 writes that enum string in HoldNoteScores.
The old reader looked for Missed. Offset coverage v2 re-reads the
hash-bound XML to avoid relying on an old publication summary, reports
per-category mismatches and keeps the complete-totals gate. J4 classification
matches the Float32 multiplication in NormalizeJudgments (1385–1485);
near-boundary text rounding is reported, not silently tolerated.
Replay.cpp:455–463 writes the global offset preference at InputData save
time (seconds), not independent proof of the setting at every input event.
The song offset is replay timing data, not player bias. Historical visual
delay is still unknown. Centered Wife3 remains descriptive only.

SSR Gain reports scan substage timings for path resolution, primary records,
overlays, duplicate verification and stat digests (nested group timings
are not additive). Planned interpolation uses the same exact Float32
operation order as the existing matrix; reference grids remain preferred.
--ab-interpolation compares planned and legacy interpolation with identical
admitted-grid fingerprints and recommendations. No source verdict is cached.

Experimental native_mina_offset_backtest consumes a full v2 coverage report
bound to the same profile. Lagged context uses the last five valid training
replays, at least three, within 14 days and one recorded global-offset
regime; compare median and dispersion within fixed 5 ms radii. The context
is calculated before each training score and at each chronological cutoff;
held-out replays never supply features. A locally supported hybrid estimate
is shrunk toward v3; otherwise v3 is unchanged. Report active-only and
all-paired errors separately. This is exploratory, not production enabled,
and does not estimate calibrated probability of a PB.

### Replay evidence v3 (opt-in --reconcile)

Six-decimal boundary feasibility and unique mine-coordinate agreement with
identity-checked InputData markers are separately labeled compatible,
not exact native totals. Incompatible rows remain excluded. The existing
exact-only v2 audit remains the default. Wife3 J4 reconstruction follows
HighScore::RescoreToWife3 and RageUtil.h at the pinned revision, including
saved mine and hold penalties. The denominator is inferred from recorded
head totals, not independently verified NoteData::WifeTotalScoreCalc;
report error against SSRNormPercent and centered sensitivity, never write
score or claim bit-identical native math. Compatible rows are not used
by the exact-only training policy.

DirectoryResolver is opt-in through --ab-resolver. It shares one canonical
parent resolution and directory enumeration per request; exact names and
regular non-reparse files only. Other paths use legacy resolution. Parent
identity and containment are rechecked after the scan, and every normal
source digest / strict selected-source check remains. No directory verdict
persists across requests. Do not enable by default before local A/B parity.
Group commands share validated rows and chunk sizing uses exact canonical
JSON component lengths; the engine cache still computes full command keys.

### Residual accuracy experiment and verified timing display

native_mina_residual_backtest trains regularized residual corrections on
rolling inner held-out ChartKeys from outer training data only. Fixed
features, scaling, ridge penalty and 1 pp cap; compare intercept-only,
map-only, timing-only, map+timing, and map+timing+recorded global offset.
All ablations share the same outer paired scores; fallback is v3. No
production model change and no independent untouched test set. Only exact
recorded-total offsets are used, not compatible-only v3 reconciliations.
Score detail additionally displays per-lane and full-replay timing summaries
only after matching recorded totals and a stable replay hash. It does not
infer historical visual delay or physical hardware latency.

### Replay evidence and sensitivity display
Shared tracker.replay_evidence supports exact/compatible/unavailable judgment
evidence independently from descriptive offsets and Wife3 agreement. The UI
uses the same Float32 count and reconciliation policies as the offline audit.
Reconciled events remain unchanged in the plot. Sensitivity is available only
for Wife3 reconstruction within 0.01 pp of saved normalized accuracy; search
-20 to +20 ms at 0.5 ms steps, with a separate median-centering result. It
anchors a double precision curve-difference estimate to the Float32 baseline,
keeps original misses and penalties fixed, and is not physical calibration.
No changes to scoring, eligibility, production ratings or native namespace.

The anomaly audit reports the inferred denominator, current source candidates,
head/lift counts, saved modifiers and peer scores without inferring historical
NoteData identity. The probability experiment uses first observed eligible
ChartKey/rate-band cells and rolling inner out-of-sample residuals, reports
CRPS, Brier and interval coverage, and generates five weighted accuracy
scenarios. It is not a calibrated first-attempt or PB probability. Expected
rating gain requires independently validated per-scenario SSR projections;
the current backtest performs no such projections. Legacy resolver remains
default; directory resolver is diagnostic only. Impact v3 remains unchanged.

native_mina_sensitivity_audit uses the full v3 coverage report and checks
current replay SHA-256, profile and reconstructed baseline before computing
the same bounded grid as the UI. Default: 120 chronological stratum
midpoints; --limit 0 examines all eligible rows. The anomalous score is
excluded by the prior Wife3 agreement gate. Use smoke_portable.py
--require-native527 to prevent a standard portable smoke from being mistaken
for a staged native binary test. Runtime activation remains gated.

### Execution evidence and refined sensitivity
Opt-in offset coverage --reconcile --execution examines Wife3-discrepant
rows only. A unique current untransformed source, matching replay coordinates,
a strictly terminal missing suffix and compatible full-chart denominator
support incomplete execution. Historical cause and source identity are not
proven. Interior omissions remain unresolved; no official score is changed.
Rows not examined are explicitly labeled, not assumed complete. The desktop
shows this evidence on discrepant replays. Sensitivity retains the original
81-point slider, adds local 0.05 ms refinement and exact median if in bounds.

Probability v2 revalidates terminal-suffix exclusion evidence from a full
current execution audit, including profile, replay hash, saved counts and
current geometry. Exclusions affect only experimental history, not rating
or v3 production. The paired backtest compares unconditional historical
accuracy, global residuals, skill shrinkage, local MSD/rate shrinkage,
180-day half-life recency, combined local/recency, and logit residuals.
Sparse local support falls back to global/recency. Report CRPS, Brier,
interval coverage and grouped diagnostics; no automatic winner promotion.

Experimental Expected Gain CLI reranks a fixed positive Impact v3 shortlist
using real validated MinaCalc 527 multi-goal commands and independent PB
counterfactuals. Compare 5, 9 and 19 equal-mass strata with identical
candidate distributions. No below-domain mass discarded, no negative gains
clamped, no hypothetical PB applied cumulatively. Global residuals default;
other v2 distributions opt-in. Scope is not exhaustive search or calibrated
attempt/PB probability; 19 scenarios are a comparison, not an exact integral.

Explicit native_mina_rating_admission --admit authorizes only the current
profile's live-verified display, bound to exact live PB inventory and
all eight axes, current profile, executable hash, capture manifest and
export hash. The UI can select this source separately from saved and
shadow preview. Every selection/revalidation reruns live capture audit;
new publication resets to saved. No score, official rating or global
production engine setting is changed. Portable activation remains blocked.

Windows portable CI now builds the pinned native engine and stages a
separate test-only copy of the ordinary verified package after uploading
the ordinary artifact. The native test copy is never uploaded or distributed;
its manifest explicitly disables runtime and distribution. Embedded Python
with developer PATH removed runs actual native service multi-goal SSR, MSD,
and cold/warm exact-cache tests. The reviewed-notices production staging
path is unchanged. Pinned wrapper Cargo manifests declare MIT, but the
wrapper repository lacks a root LICENSE/NOTICE at the pinned revision;
full transitive and vendored C++ notices still require review.

### Experimental adaptive Expected Gain (SSR Gain only)
Independent bounded difficulty/tail proxy shortlist stratified by new chart,
new rate, point above PB, and point at/below PB. Actual candidate-specific
weighted distribution gives strict Float32 PB exceedance mass. No claim of
calibrated next-attempt probability. Five scenarios initially, refine a
bounded leading/near-boundary group to nine and nineteen; fixed heuristic,
not a guarantee of the global top candidates. Exact goal projections reused
across models/depths within a request with strict source checks retained.
CLI native_mina_expected_adaptive --reference compares adaptive estimates
against 19 on the same candidates, reports support gaps; desktop SSR Gain
Expected mode requires full current execution coverage copied explicitly to
native527-execution-coverage.json beside the desktop DB. Missing/stale data
fails closed. Production Impact v3 and Dan Gain unchanged. Portable CI now
creates a lockfile before the locked native build, matching native CI's
fresh resolution; distributable lockfile and licensing review remain open.

CLI reports freeze the full XML ScoreKey inventory, local wall-clock time,
profile path, engine and candidate source/geometry identities. Keep the
original report and its SHA-256 before playing. After Reload and a fresh
execution audit, native_mina_expected_prospective evaluates the first newly
observed eligible linked score per exact ChartKey/rate cell, requiring the
same variant and geometry. It measures CRPS, interval coverage and Brier
against the frozen PB threshold, not all gameplay attempts or actual rating
gain. Missing and ambiguous outcomes are counted. A local hash and clock
are not independently trusted timestamps. --reference also reports paired
19-scenario rankings across distribution models.
The reference experiment freezes adaptive choices first, then fills the
fixed 5/9/19 controls for all models and computes an actual native
single-point counterfactual on the same shortlist. It reports candidates
with positive 19-scenario expected gain but nonpositive point gain, not
just a tail heuristic. Reference stage times include reuse and are not
isolated cold benchmarks. The request-local row cache is bounded to
300,000 rows while retaining verified exact-goal results; evicted rows
are prepared again when needed. The PB category is explicitly named
point_at_or_below_pb, even when the distribution has no positive tail.

### Rating-first Expected Gain screening
Prioritize skill difficulty headroom before PB-tail proxy. Screen up to twice
the final budget using one real native projection at the highest represented
accuracy. Positive screens get priority; up to a quarter of the final budget
is reserved for nonpositive controls. This is not a monotone upper bound or
exhaustive search. Domain partition preserves exact no-PB-improvement zeros,
reports unresolved low-goal mass, and ranks by known weighted contribution
when the full expectation is unavailable. Conditional expectation and
scenario weights remain visible in reports. Best-rate grouping only compares
evaluated candidates. Revalidation refuses publication if any previously
admitted chart failed revalidation, not just if its capture case is absent.

The continuous estimator is an offline experiment using a 2.5 MSD local
kernel, minimum six distinct ChartKeys, same dominant skill and rate band,
and no extrapolation beyond observed local difficulty. Compare paired MAE
and newly supported cells separately before considering adoption. Expected
Gain caches calibration only when the complete historical model inputs match.
--point-control compares independent Impact v3 with equal final candidate
budget, not equal native command count. --recover-if-stale is an explicit
preflight for existing overlays: no write if timing binding is current,
otherwise revalidate and require every prior record to survive. It does not
identify the exact changed dependency from older aggregate hashes. Production
runtime and notices remain gated.
Independent point control requires an identical full grid fingerprint and profile. Partial-domain rows never display a full expected rating. The screening report includes candidate identity, MSD, native preliminary gain, and selection outcome.
