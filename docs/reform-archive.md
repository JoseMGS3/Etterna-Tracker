# Independent Reform archive audit (4H)
 
This module does not alter ordinary player Dan, profile data, history, or the
Mania Hub registry audit. It consumes the curated historical catalog ZIP
(schema reform-local-catalog-v2) and the validated Phase 3 closure ZIP. These
artifacts are supplied by the caller; the repository does not contain personal
profiles, replays, or redistributed map packs.
 
Run from a clean checkout with the pinned upstream reference available:
 
```powershell
python -m tracker.reform_archive --catalog <catalog.zip> --catalog-sha256 <trusted-sha256> --report <phase3-closure.zip> --root <Etterna> --profile <Etterna.xml> --upstream <reference-mania-hub> --baseline <previous-reform-audit.zip> --output <new-audit.zip>
```
 
- Catalog byte identity, per-chart note fingerprints, OD/HP and songlist hash
  are validated. The expected catalog hash must be supplied from a trusted
  provenance record, not guessed from a filename.
- Profile/cache hashes must match the supplied closure's before/after
  metadata. Input, source and ordinary judgment evidence must be reproduced.
- Full geometry only; mines may differ but native mine inventory is checked.
  No evaluation of sections, cut extraction or partial score extrapolation.
  Existing exact matches to already-cut reference files are allowed.
- V1/V2 local Reform evidence is grouped by category and level. A clear
  outranks a near clear at the same tier; best course credit, accuracy and
  stable identities resolve ties. A higher near clear is reported separately.
  The original rows and version provenance remain available. No inference
  of membership in Mania Hub's private practice registry is made.
- Fixed-rate direct rounding keeps the original 0.5ms common-offset bound.
  Integer-source-then-rate conversion models are reported as diagnostics
  only: compatibility does not prove the historical conversion algorithm.
  An undocumented rate, edit or cut is never silently admitted.
- Optional regression checks exact equality of all previous evidence rows
  by score key and reference ID (missing or changed is failure; additions
  are allowed). The baseline is a local artifact, not bundled profile data.
  The ZIP records the result, and the CLI returns nonzero on regression.
 
`--audit-only` disables replay judging and cannot be combined with
`--baseline`. Additional chart directories can be supplied with repeatable
`--source-dir`. Output creation fails if the target already exists.
