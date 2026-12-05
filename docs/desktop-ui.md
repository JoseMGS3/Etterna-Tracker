# Phase 6 desktop UI: initial 6A–6C vertical slice

Stable scoring backend: main, merge 2daaa0809e5939b9209b4e0cdbbbeb9736e86115.
Do not modify Dan, replay or credential eligibility to accommodate presentation.
Reference UI: Mania Hub My Stats at ed96e5341fa5d73d13dbccbb2556c1aedee14a68.
See frontend/THIRD_PARTY_NOTICES.md for the upstream MIT notice.

## Architecture

React + TypeScript / Vite, dark theme using the upstream palette and a 2:1
feed/sidebar layout, a Tauri 2 WebView2 shell, a persistent Python JSON-lines
worker (spawned once on demand, no HTTP data server), and a separate SQLite
desktop read model. Tauri exposes only profile, plays and score read commands,
with bounded pagination, whitelisted sorts and parameterized query inputs.
The Vite development server binds to loopback; production packaging is disabled.
Do not give the webview arbitrary shell, filesystem or network permissions.

The read model is prepared explicitly from a trusted, locally generated Phase 5
report (JSON or the validation ZIP containing profile-fast.json), the matching
published inventory view, and the exact native XML profile hash. It reuses
player_dan.aggregate and profile_view.compose to confirm the calculated values
and credential floor, but never starts Rust/Node scoring engines or writes to
Etterna. It is not a cryptographic attestation of an edited report. Publication
of the desktop data is transactional. It remains a last-published view until a
new prepare succeeds. Reading the UI does not revalidate native inputs.

Native stored SSR is separate from MSD. Display chart MSD comes from native
cache rows corroborated by source SHA and chart metadata; the pinned native
Steps::GetMSD rate interpolation/extrapolation is used on the serialized
14-by-8 MSD table (the cache itself truncates numbers). No missing values are
fabricated and unsupported or unmatched charts have null MSD. Native player
ratings come from saved GeneralData/PlayerSkillsets and PlayerRating, not
a new rating calculation. Native XML and cache are read-only. Chart metadata
may be incomplete where no exact cache row matches; current cache data is
presentation-only, not new proof of historical score eligibility.

## Initial My Stats

- Tracked: all 4K or unresolved-in-scope records (explicit non-4K excluded),
  search by title, artist/composer field and charter; date, MSD, Dan, Wife
  accuracy and both sort directions.
- Top: SSR or Dan contribution (not chart difficulty).
- Rated: Overall or dominant native chart skillset at played rate; sort
  by date or that skillset's recorded SSR.
- Dan: regular (RC) / LN selection, date or side-specific contribution.
  Complete validated simulated sides are separate from contribution and
  selected-side flags; below-bar plays can have no contribution.
- Unrated: no eligible complete Dan-side simulation; audit details remain
  inspectable. Native SSR availability is a separate fact.
- Initial profile and Skill Rating: native saved Overall and skillsets,
  best skillset, seven-axis radar, final Regular and LN Dan with direct filters.
- The feed sends 30 rows at a time (max 100 per request), not full score reports.
  Search uses case-folded substring tokens, including across the three
  metadata fields, with a debounce. No search-engine dependency yet.

These are preliminary components to validate in 6A–6C, not full 6D–6F completion.
No fonts or Dan artwork from third parties bundled yet. Actual song covers,
further visual fidelity, evidence windows, and other insight cards follow.

## Agreed remaining product scope

Play Diet: dominant skill distribution and most/least played text.
When You Play: hours and weekdays; Mods: exclude visual modifiers; Sessions:
duration, number of plays and longest session with documented inactivity rule.
Judgements: V1/V2 toggle, MAX:300, misses per 1000, aggregate accuracy.
Dan Progression is a separate page. Verified Clears is separate, not a sidebar
card; Reform V1/V2 unified, Mania Hub independently identified. Charts, replay
viewer, live incremental update, settings, packaging and end-to-end performance
benchmarks remain later work. API contracts for these additional pages will
be added along with their respective features.

## Windows development

Requirements: Python (existing installation), Node 22+, npm, Rust/Cargo,
MSVC C++ Build Tools and WebView2. The launcher reuses a single database and
Rust target directory in pruebasgpt/cache, plus frontend/node_modules.
First compilation may consume substantial disk space. No new scoring cache
copies are made.

From the repository root:

    git fetch origin
    git switch feat/desktop-ui
    git pull --ff-only origin feat/desktop-ui
    python scripts/desktop_dev.py --prepare-only
    python scripts/desktop_dev.py

The launcher defaults to the previously validated local Phase 5J inventory,
profile and report. Override --root, --profile, --index, --report or --db if
moved. It can read the validation ZIP directly without extracting it. On
subsequent starts the existing read model is reused. Use --refresh only when
a matching current Phase 5 report and published view are available. If the
native profile changed before the first prepare, the launcher rejects the
mismatch rather than blending old and new results. A normal incremental
backend update (not a full regression benchmark) can create the new report.
Do not delete the previous inventory until a new publication is confirmed.

Backend checks:

    python -m unittest discover -s tests -p test_desktop_api.py -v

Windows CI additionally builds the TypeScript/Vite frontend and cargo checks
the Tauri shell, using a generated original icon. A successful compile is not
proof that the window or the real profile works on the user's machine.
Dependency lockfiles and installer are not yet finalized.
