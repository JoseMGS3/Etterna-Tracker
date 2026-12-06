# Phase 4H — independent Verified Clears

This is a read-only audit, **not** part of the player Dan aggregation or
historical progression. No settings toggle is introduced.

Run in the repository with Python 3.10+ and Node 22:

```powershell
python -m tracker.verified_clears <Phase3-closure.zip> --root <Etterna> --profile <Etterna.xml> --references <reference-cache> --upstream <mania-hub-checkout> --download --discover-practice --output <new-report.json>
node scripts/verified-clears-reference.mjs <mania-hub-checkout>
```

- Catalog: 38 4K courses extracted from upstream revision
  ed96e5341fa5d73d13dbccbb2556c1aedee14a68, one documented Speed practice
  reference (Volcanic Delta), and Makiba Alpha as a public-pack candidate.
  The backend practice list and historical canonical note fingerprints are
  unavailable publicly. `--discover-practice` optionally reads the public
  osu! Reform Jack/Tech/Speed/Stamina beatmapset metadata, and only adds
  explicitly named 4K difficulties as **unconfirmed candidates**.
- `--download` obtains reference .osu files from the official endpoint,
  verifies the internal BeatmapID and locks current bytes in a SHA256
  manifest. Existing untracked files are rejected. A downloaded current
  canonical file is not evidence of the inaccessible historical checksum.
- Source scan: by default Etterna/Songs, or explicit repeatable
  `--source-dir` arguments. SHA256 must match Phase 3's selected file;
  no name matching. Relative heads/tails/lanes use microsecond precision,
  no rate normalization or approximate copies. SM/SSC use their effective
  timing and reject special notes. Local SM/SSC equivalents do not prove
  osu! HP equivalence. Ordinary replay evidence must be complete, passed,
  rate >=1 and <2.5, and match the profile and native input. Unknown mods
  and ambiguous source variants are excluded conservatively. Mirror is
  still not supported as a physical transform.
- Before evaluating the official OD, rejudge the raw input against the
  selected chart at its original Phase 3 OD and require identical judgments.
  Then separately rejudge at the official OD in V1 (Rice) or V2 (LN).
  Any failure stays pending. Existing ordinary simulations remain intact.
- Output contains all qualifying attempts and best per reference, raw
  course credit, played rate, source/reference OD, hashes, matching scope
  and pending/errors. Candidate clears cannot be called registered verified
  clears. Near clears are recorded but not merged into ratings.
- Numerical parity test uses the actual pinned TypeScript credit functions
  and public course registry. It does not claim parity for private practice
  membership, historical reference bytes, osu! mods mapped to native
  Etterna mods, or local SM/SSC equivalence.

The phase is incomplete for the unavailable private practice catalog and
real-profile matching until reference files and the user's local data
can be read. Phase 4A–G remains unchanged.

## Desktop local accreditation policy

Approved public Jack/Tech/Speed/Stamina practice pack references (and explicit
Makiba Alpha) can earn local practice clears at 96% V1 after the same locked
reference, complete source and raw replay validation. Exact local geometry
and the existing documented fixed-rate equivalences are eligible; no private
Mania Hub registration is inferred. Only full clears affect the corresponding
skillset floor. Near clears remain evidence. Old candidate reports are not
retroactively promoted; re-run the audit. The Reform V1/V2 archive continues
to validate complete original geometry at documented rates. Edited or cut
originals without an independently verified full source remain unresolved.
