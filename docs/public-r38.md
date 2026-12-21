# R38 — Windows x64 public portable candidate

The public branch reuses Phase 6M's Tauri build, portable runtime builder,
pinned Mania Hub reference, SSR/Dan executables, and portable smoke test.
No installer or second application is created. Do not move the executable
away from the runtime directory.

## CI

The existing portable-candidate workflow runs on push to release/public-r38.
Go to Actions > Public Windows x64 portable (R38) > successful run >
Artifacts > Etterna-Tracker-R38-windows-x64. Extract the archive and open
START-HERE.txt, then Etterna-Tracker.exe. Artifacts expire after 14 days.
No automatic release or tag is created. Candidate artifacts are not yet
the final public v1.0.0.

The workflow tests the public restrictions, first-start setup, diagnostics,
both engines, embedded Python/Node with developer PATH removed, public API
smoke, and verifies the executable/runtime manifest. It does not build or
stage native527, and does not fetch or redistribute Dan artwork.
Pinned Python/Node versions are inherited from the portable builder.
WebView2 is needed on target machines; clean-machine UI and real-profile
import remain manual release gates. Code signing, complete licensing
review, and final dependency lockfiles are not completed in R38.
