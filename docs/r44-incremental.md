# R44 development update reuse

- **R44A** reuses the exact previous publication only when the captured
  profile, supported local source inventory, replay inventory, dependencies
  and database/report bytes match a seal from a successful normal update.
  This is an opt-in metadata proof, not byte hashing of every chart.
  The seal expires after at most 15 minutes and is not refreshed on a hit.
  Custom sources, incomplete discovery, linked paths and unverified scopes
  fall back to the regular update.
- **R44B** reuses complete groups of explicitly corroborated deferred
  outcomes for up to 15 minutes. A changed score, source, replay or dependency
  invalidates their group signature. Ambiguous variant selection must still
  agree with the existing group selection policy. Ordinary unresolved errors
  without sufficient evidence are retried.
- **R44C** saves a whole-group checkpoint once all independent score results
  are already verified, avoiding individual lookups on the next update.
  Neither this promotion nor deferred caching changes rating formulas.

## Short benchmark

Close Tracker (including the tray), save the Etterna profile, and do not
play or change its files during the benchmark. Run from dev:

```powershell
& "C:\Python315\python.exe" -m scripts.benchmark_r43 --quick
```

The four automatic runs are T01 (regular update with R44A/B bypassed),
T02 (regular update with R44B/C enabled), T03 (same settings, warm
checkpoints), and T09 (R44A allowed). The first run after a source-code
change can invalidate old checkpoints. These runs do not require gameplay.
The output is in
`%LOCALAPPDATA%\Etterna-Tracker\dev-r40-recovered\r44-benchmark`.
Share `r43_benchmark.json` (the filename remains compatible with R43).
A matching publication is required for every unchanged-profile scenario.
A fallback in T09 is not a successful unchanged-input optimization.

The runtime's `--full` flag bypasses R44A/B but retains ordinary validated
checkpoints. It is not a forced cold-cache replay audit.
`--no-unchanged` bypasses only R44A.

## R44A.1 targeted validation

The native scope proof now covers all regular file metadata in Songs, including
unusual cached extensions, as well as exact cache-referenced local paths on the
installation volume. The latter are checked component by component, without
following links or scanning their siblings. Missing references are explicitly
bound to their absent state, so they invalidate the seal if recovered. Invalid
cache identification fields remain unresolved in scoring; their display paths
are covered for the library proof. Remote, ambiguous, linked and unverifiable
references still prevent the shortcut. The native cache/WAL is rechecked
after enumeration. The proof does not hash chart or audio file contents;
it remains the existing opt-in bounded metadata policy.

Close Tracker (including the tray), save the Etterna profile, and do not play
or change files during validation. From the dev repository run:

```powershell
& "C:\Python315\python.exe" -m scripts.validate_r44a
```

The script first diagnoses the scope without modifying game files. It stops
without updating if the proof is unavailable. Otherwise, it creates a new
seal with a regular update and attempts one unchanged update, comparing
published scores and ratings. The first update after changing the code may
invalidate old calculation checkpoints. A passing report requires the second
update to actually use the unchanged path with no backend or desktop rebuild.
The report is saved as `r44a1-validation-<timestamp>.json` inside
`%LOCALAPPDATA%\Etterna-Tracker\dev-r40-recovered`.

Use `--scope-only` to run the read-only preflight without any updates.
