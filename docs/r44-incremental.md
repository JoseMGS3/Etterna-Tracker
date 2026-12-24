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
