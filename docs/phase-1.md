# Phase 1: local import prototype

Read-only import from Etterna XML (including gzip by magic bytes), native Cache/cache.db, and simfiles through Ethan 2.0-dev. No rating or eligibility policy yet. Python 3.10+ and standard library only; this is a prototype choice, not a commitment to the final stack.

The cache contains Etterna's ChartKey and step filename plus chart metadata. This avoids reimplementing native SHA1 ChartKey generation initially. The index retains collisions; 4K resolution uses cache stepstype and a unique matching chart difficulty/meter/name/description. It is cache-backed, not an independently verified ChartKey calculation; stale cache can misidentify changed files. Missing cache, moved files, unusual difficulty aliases and ambiguous keys need explicit handling or a future native verification/bridge. No silent title match. Cache schemas prior to the inspected version may differ.

Original .osu OD is read separately, since Ethan's osu parser sets OD=9. Native SM/SSC OD remains null until phase 3. Ethan notes are base 1.0x integer milliseconds, null tails for taps. Mines/lifts/fakes are not represented by this normalized note model; native SSR may require full-precision native serialized notes and additional validation. Do not feed historical stored SSR into the future recalculator as if it were 0.72.3.

All imported scores are retained for diagnosis, including unresolved/non-4K scores, but only resolved 4K charts are supplied for future processing. Replays are located, not rescored. Unknown fields are null. Score data remains local, and report may contain private profile history: do not commit it.

## Agreed future behavior

- 4K, local offline profile, MinaCalc 0.72.3, Mania Tracker SSR extrapolation/aggregation.
- Native normalized Wife3; replay rescoring for Dan preferred, subject to benchmarks.
- OD original for .osu; SM/SSC reference determined at 1.0x, fallback 9.
- Rice: 1st–3rd 7.5; 4th–6th 8; 7th–10th 8.5; Alpha–Zeta 9; Eta–Iota 9.2; Kappa 9.4. LN: 1st–13th 8; 14th–17th 8.5.
- Hybrid uses OD of higher Dan, hybrid credit retained; cross-ladder comparison still requires a rule.
- Fixed Dan ranges (Rice 1st–Kappa; LN 1st–17th); SSR independent of Dan range.
- Eligibility, UI, final architecture deferred.

## Sources

- Etterna v0.75.1: Profile.cpp, XMLProfile.cpp, ScoreManager.cpp, HighScore.cpp, SongCacheIndex.cpp.
- Ethan 2.0-dev pinned commit f4af1be340ca961e72d14bd953cc351c1f5db878: chart_loader.py, osu_file_parser.py, stepmania_timing.py, MIT license. Only local import paths changed to relative imports.

Malformed UTF-8/XML literal characters: strict parse first, then replace illegal characters/bytes with U+FFFD in memory for UTF-8 profiles only. Recovery is recorded in report issues and displayed by the CLI; damaged keys are not guessed. Structural XML errors remain fatal with a readable error. The original profile is never written.
