# Phase 2 — Native SSR parity and incremental import

Experimental branch, not a completed parity certification. Upstream reference is pinned to
`ed96e5341fa5d73d13dbccbb2556c1aedee14a68` (aleju03/mania-hub).
The comparison targets eight native 4K SSRs; it does not validate the separate LN
skill, Dan estimates, eligibility, or osu! accuracy calibration.

## Run the numerical validation (Windows PowerShell)

From the tracker root, with Python >=3.10, Rust/Cargo and Node >=22.13:

```powershell
cargo build --release --manifest-path engine/Cargo.toml
python -m unittest discover -s tests -v
cargo test --release --manifest-path engine/Cargo.toml
git clone https://github.com/aleju03/mania-hub ../mania-hub-reference
git -C ../mania-hub-reference checkout --detach ed96e5341fa5d73d13dbccbb2556c1aedee14a68
node scripts/validate-ssr.mjs ../mania-hub-reference engine/target/release/etterna-ssr-engine.exe
```

If the reference checkout already exists, verify HEAD instead of cloning again.
On Linux/macOS omit the .exe suffix. No website account or production API needed.

The script independently hosts the pinned WASM in Node/V8, parses chart text
using upstream TypeScript and runs upstream vibro detection/section removal.
Prism is stubbed only because the public TypeScript file is a declaration and
4K does not use Prism. Extrapolation is reproduced from the pinned source;
the worker runs its separate Rust implementation. This is algorithmic parity,
not a comparison to live production score records.

Eleven synthetic fixtures, five rates, ten normalized goals: 550 calculations,
4,400 individual SSR comparisons. Includes rice, LN, hybrids, and dense/vibro
fixtures. Pass requires absolute error <=0.01 SSR, matching rounded goal and
vibro status, adjustment and judgement share. Failures are printed as JSON;
the process exits nonzero on discrepancies. All three vibro states (clean, adjusted, excluded) must occur among synthetic fixtures,
or the test fails. The localized burst fixture is designed to exercise adjusted.

To add up to eight real charts (sampled deterministically across chart formats and hold shares):

```powershell
python -m tracker --etterna "C:\Games\Etterna" --output import-report-parity.json
node scripts/validate-ssr.mjs ../mania-hub-reference engine/target/release/etterna-ssr-engine.exe import-report-parity.json
```

Use the full report WITHOUT --ssr or --diagnostics-only. Original .osu text is
used where available; SM/SSC comparisons use normalized synthetic .osu text
and therefore do not independently certify SM/SSC timing conversion.
The report and player data remain local.

## Families

Local conservative geometry-v1 policy: group matching per-lane head/hold
sequences under constant offsets or uniform rate scaling (0.5–2x).
For approximate scaling require >=32 notes and >=5s span and at most 3ms error
in both time domains. All members must agree, rather than chaining approximate
matches. Titles, pack, OD and difficulty are not evidence of identity.
The family identifier is deterministic for a fixed set of resolved charts;
it can change when new charts are added. Unresolved charts never gain rating.

Select maximum Overall SSR first, then goal, keeping one play per ChartKey/rate
and up to two per family. This is a local adaptation, not a proven port of
Mania Tracker's backend family database. No equivalent-rate slot merge across
ChartKeys yet. Family membership and aggregate ratings are recomputed each import.

## Persistent cache

```powershell
python -m tracker --etterna "C:\Games\Etterna" --ssr --state-cache tracker-state.sqlite3 --output ssr-report-first.json
python -m tracker --etterna "C:\Games\Etterna" --ssr --state-cache tracker-state.sqlite3 --output ssr-report-second.json
```

State cache is opt-in and separate from Etterna's Cache/cache.db (read-only).
Normalized chart entries are keyed by full file SHA-256, cache-row metadata
and the source hashes of the parser/adapter. SSR rows are keyed by worker binary
hash, upstream revision, notes, rate and normalized goal. Engine errors and
extrapolation fallbacks are not cached. The second import should reuse identical
successful entries; changed inputs are recomputed. The summary exposes hits and
misses. `calc_runs` counts actual work, not cache hits.

The XML and Etterna cache index are reread on every import; this is incremental
normalization/calculation, not a persistent profile index or XML delta reader.
There is no eviction policy yet. Do not commit local reports or SQLite files.
Remove the separate tracker-state.sqlite3 file while the program is closed to
reset the cache. No original Etterna files are changed.

## Automated real-profile acceptance

Close Etterna to avoid changes to the profile during validation.
Run from the tracker root after building the engine and checking out the
pinned reference:

```powershell
python -m tracker.validate_profile --etterna "C:\Games\Etterna" --reference ../mania-hub-reference --output-dir validation-real-01
```

Specify --profile when multiple profiles exist. Use a new output directory
outside the Etterna installation each time. The program uses an isolated
temporary SQLite cache (deleted afterward), compares all chart, score and
rating results excluding only timing/cache counters, verifies that the warm
run has zero engine calculations, and compares up to eight real charts to
the reference. It also audits family pairwise geometry and the top-two cap.
`summary.json` contains aggregate statistics suitable for sharing if desired;
`family-review.local.json` and `parity.local.json` are private local details.
The family audit checks the implemented invariants, not independent semantic
identity; manually inspect multi-chart families before accepting them.
A failed check causes a nonzero exit code; unresolved source charts are
reported separately and are not automatically treated as engine errors.

## Acceptance still required

Run the Python and Rust tests and numerical harness. Check real charts and
vibro coverage, verify warm-cache results equal cold-cache results, and inspect
any chart-family collisions on a real profile before merging or starting phase 3.
