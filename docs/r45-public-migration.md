# R45 — public update performance

## R45A: branch audit

The migration starts from `main@b3711677` and takes only reviewed
changes from `dev@5976ac07`. The branches differ in 44 paths; dev is
17 commits ahead and three behind. Main's R42 replay fixes, Windows
SQLite cleanup and CI dependency changes are preserved.

| Change | Public decision |
| --- | --- |
| R40–R42 replay and Dan fixes | Already in main; retain |
| R43 group lookup before individual context | Include |
| R44A / R44A.1 unchanged publication proof | Include with bounded local scope |
| R44B deferred group reuse | Include with expiry and evidence checks |
| R44C group promotion from individual hits | Remains in dev pending real-profile evidence |
| Recommended, Personal Model, Sessions, experimental debug and native MinaCalc | Remain disabled in main |
| Local benchmark, recovery and experimental scripts | Do not migrate |

## R45B: selected implementation

No change to Dan credit policies, replay judgment formulas or rating
aggregation. Update uses the existing Fast metadata setting. If the
profile, supported local chart and replay inventory, dependencies and
published database/report match a previous successful update, the
publication is reused without evaluating scores. The seal cannot be
renewed by a hit and expires after at most 15 minutes.

This is a file-metadata proof, not a byte hash of every chart. Custom
source directories, external manifests, credential/reference audits,
linked or ambiguous source paths and incomplete discovery fall back
to the normal update. Previous audit obligations also prevent reuse.
The portable application uses its own bundled Node binary; it does
not require a developer Node or Git installation.

Deferred reuse is restricted to explicitly corroborated whole-group
outcomes and never grants extra credit. New or changed inputs invalidate
the checkpoint. Uncertain outcomes without the required evidence are
retried; deferred checkpoints expire after 15 minutes. R44C promotion
is deliberately absent. The first update with the new calculation
namespace may invalidate old checkpoints.

The runtime's administrative `--full` update flag bypasses the unchanged
publication and deferred group caches while retaining ordinary validated
checkpoints. `--no-unchanged` bypasses only the unchanged publication.
Neither flag is needed for normal app usage.

## Validation

The available local Python suite ran 395 tests: 390 passed and five
skipped. The unchanged-input, deferred reuse and public-boundary tests
passed, including invalidation on source/replay changes, expiry,
evidence requirements and selection of the packaged Node binary.
This is a partial source checkout and a Linux test environment; it is
not a complete Windows release build. The R44 real-profile performance
observed in dev is not a measurement of the public portable executable.

R45C remains the Windows portable build and clean-profile / existing-profile
smoke test. R45D is the later public beta release; no release is published
by this migration.
