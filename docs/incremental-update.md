# Phase 5 incremental update (5A–5I)

The validated Phase 3 cold baseline for the original 3666-record profile
was 206.146 s before report writing (15.594 s import, 190.552 s replay
pipeline, four workers, replay cache disabled). This is a historical
measurement, not an estimate of speed on another machine.

## Databases and safety

Use a separate local SQLite inventory DB (application ID and schema version
checked) and the existing Tracker state-cache DB. There is no destructive
migration: the existing raw cache schema is unchanged and reusable.
Never point either DB at Etterna's native cache.db. SQLite WAL is required
for the inventory and concurrent computation. A single coordinating process
publishes snapshots; do not run concurrent profile updates against the
same inventory DB.

The inventory records canonical paths, file size/mtime/ctime/device/inode,
content hashes, format, difficulty metadata, native cache hints and
independent OSU candidate keys. Warm scans reuse metadata fingerprints;
strict scans rehash. All selected source bytes and native input bytes are
verified again before scoring. Only complete scans prune missing entries.
Files outside requested roots, directory aliases and symlinks are excluded.
Errors and unsupported parser cases remain visible.

## CLI

```text
python -m tracker.incremental --root ETTERNA --profile ETTERNA_XML --engine ENGINE --upstream REFERENCE_CHECKOUT --index INDEX_DB --state STATE_DB --output NEW_REPORT_JSON --workers auto --discovery pack
```

* `--discovery legacy` (default) preserves Phase 3 discovery for regression.
  `pack` uses the indexed targeted packs; `deep` additionally scans Songs and
  explicit repeatable `--source-dir` roots. A full disk is never searched by
  default. Every matching candidate in the selected scope is retained.
  SM/SSC keys from native cache are searchable. Independent generation of
  uncached SM/SSC ChartKeys remains unsupported; the inventory does not
  invent them from a title or a geometry resemblance.
* `--inventory-only` inventories Songs and any extra roots, no replay work.
  Combine with `--force` to rehash every indexed file. Pass a fresh output
  file for every run. The CLI requires explicit engine/upstream paths or
  their configured defaults even for inventory-only.
* Existing exact Dan and replay-request caches are used in ordinary updates.
  Rice tile evidence has its own cache key. Full validation still runs.
  `--reuse-groups` opts into experimental whole-chart checkpoints; only
  complete ordinary groups may be reused. No ambiguous, failed, invalid
  or diagnostic group is skipped by this path. Cache key includes ordered
  score records, all played rates for the group, actual replay and chart
  bytes, source/candidate metadata, source cache and WAL, preferences,
  pinned reference tree, scripts/code, engine and runtime identity.
  Changes to the native cache conservatively invalidate whole-group reuse;
  exact per-request caches remain usable. `--force` bypasses group reuse;
  `--no-replay-cache` bypasses replay-request cache (not Dan cache).
* A full run still reads the profile and performs strict byte verification.
  Millisecond startup and no-change targets have not yet been measured.
  The report includes import, dependency and pilot timings, cache hits,
  misses, reused groups, and added/changed/removed score identities.
* Chart groups are processed in bounded batches, with existing spawn-safe
  native/Node workers. Completed ordinary groups checkpoint. Ctrl-C may
  wait for an already-running worker batch to finish; it is not immediate
  process termination. Cancelled updates leave the active profile snapshot
  unchanged and allow checkpoints to be reused on a subsequent run.
* Catalog matching and judging in `tracker.reform_archive` support optional
  `--inventory-db INDEX_DB --state-cache STATE_DB`. Correspondence keys
  include catalog SHA, matcher namespace and exact normalized source.
  Cached matches do not bypass source, replay, rate or OD validation;
  credit is derived again. V1/V2 unification stays unchanged. The Reform
  CLI still requires a validated Phase 3 closure ZIP; integration of a
  newly updated profile directly into that audit is not yet complete.

## Validation gates

Run `python -m unittest discover -s tests -p test_incremental.py -v`.
Compare a cold and warm full-profile run using the same native cache,
profile, manifest and engine with the frozen 3666 score records; compare
ordinary ratings, history and Reform evidence independently. Do not
activate group checkpoint reuse by default before the actual-profile
comparison succeeds. No change to player Dan aggregation, labels or
historical progression is intended by these modules.


## 5J advanced incremental path (validated on the reference profile, opt-in)

Pass `--reuse-scores --reuse-diagnostics --fast-metadata --reuse-groups --discovery pack`
to test the faster path. For a cryptographic audit omit `--fast-metadata`
and use `--force` if all checkpoints should be bypassed.

- Individual score keys include source/candidate evidence, the complete
  played-rate set, score metadata, all four input/replay paths and global
  engine/runtime/cache dependencies. Groups with candidate ambiguity are
  not reused individually. New plays at a new rate invalidate this
  context conservatively. Complete failed/diagnostic/theoretical results
  may be cached only as no-credit results. Pending, missing-source and
  ambiguous outcomes retry. The opt-in checkpoints are published after
  end-of-run dependency validation; a cancelled run retains the previous
  published profile and the raw engine/request caches.
- Fast metadata mode trusts unchanged file metadata as an optimization;
  it is not protection against deliberate modifications that preserve
  metadata. New scoring still performs the original replay gates. A
  completed inventory scope may skip enumeration only while its directory
  and file tokens, stored rows, parser and native hints agree.
- SM/SSC research keys use the native row/type/BPM hash definition for
  a conservative subset of timing and note types. Their matches against
  native-cache hints are reported during inventory; absent native keys
  are **unconfirmed candidates only**. No automatic scoring admission
  from this new key reconstruction until native parity is demonstrated.
- `python -m tracker.profile_view --index INDEX_DB --profile ETTERNA_XML`
  reads the last successfully published compact view without running the
  engines. The view has a publication timestamp and explicitly reports
  that its freshness has not been revalidated.
- Optional current-profile credential evaluation:
  `--reform-catalog CATALOG_ZIP --reform-sha256 TRUSTED_SHA`,
  and independently `--verified-references REFERENCE_DIR` (optionally
  `--verified-practice` for previously imported public candidate metadata).
  No implicit reference downloads. The current live audit runs only
  after the complete current report passes its input checks. The original
  standalone Reform CLI still requires its validated closure ZIP.
  Full clears only can raise the presentation rating; candidates and near
  clears do not. Each of Rice, LN, Jack, Tech, Speed and Stamina uses
  max(calculated, best full clear for that category). The original
  aggregation and history remain independent, and registry membership
  is never inferred from local Reform provenance.
- Each profile update emits a compact view; its SQLite publication is
  atomic with the active score snapshot. If an optional catalog is not
  supplied the view explicitly says that its audit was not evaluated.

The new unit tests in `tests/test_incremental_fast.py` cover a synthetic
new-score update, new-rate invalidation, metadata changes, missing input
arrival, unchanged scope reuse, SM/SSC candidate hashing and the Dan
presentation floor. Reference-profile seed/warm parity passed; see the functional closure below.


## Functional closure — 2026-12-05

Validated code revision: `5c5e4478729b5ea589a97134b7e12777de99db02`.
Local validation archive (not committed):
`ManiaHub_Fase5J_Validacion_20261205_005908_870815.zip`,
SHA-256 `784272910f49ccddab87afa128d410ba53a95c170455ff0a125202ac93800568`.
ZIP integrity and run metadata were inspected. Both seed and fast runs
matched all 3666 baseline score records, all 131 Reform evidence records,
and all 56 Mania Hub results (including candidates); no additions, removals
or changed records. Stored view matched, protected native inputs were
unchanged, and all six calculated ratings and their presentation floors
matched the expected values. Phase 1 import and Phase 3 Dan/OD CI succeeded
on the validated revision.

Measured with two workers, reusing the prior computational cache:

| Measure | Result |
|---|---:|
| Seed update including credentials, before report write | 247.209 s |
| Fast no-change update including credentials, before report write | 73.995 s |
| Fast replay stage | 9.082 s |
| Fast credential stage | 44.988 s |
| Fast direct score reuse | 3617 / 3666 |
| Fast metadata hash hits | 8847 |
| Stored view command (wall time) | 0.105 s |

Inventory completed with 8468 files, zero access errors, 25 parser
errors, 8480 native-confirmed SM/SSC key candidates out of 8668
reconstructed, 188 unconfirmed and 610 unsupported difficulties.
These counts are coverage observations, not a general proof of native
key equivalence. Independent SM/SSC candidate admission remains disabled.
Fast metadata trust remains optional; new real-profile changes beyond
the measured no-change case require ongoing regression coverage.
Credential audit latency remains a performance opportunity, not a
blocking prerequisite for UI development.

Phase 5 is functionally closed with those explicit limitations. No
change to scoring/aggregation policies or credit eligibility is implied.
The next phase is the local UI; preserve this revision as its backend
reference. Private validation inputs and reports stay outside Git.
