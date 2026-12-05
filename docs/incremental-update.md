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
