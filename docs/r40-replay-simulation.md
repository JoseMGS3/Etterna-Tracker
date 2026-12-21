# R40 — Replay simulation and Dan credit

Development only until real-profile and frontend validation is complete.

## R40A — Geometry policy

Mirror is the only accepted lane/geometry transformation. Other known
geometry-changing modifiers (including NoMines) exclude the score from Dan.
Cosmetic modifiers still do not affect eligibility. Existing explicitly
invalid modifier policies (including FailImmediateContinue) remain in place.

Mirror must be independently present in the profile and InputData header.
The ordinary full 4K path reflects every lane-bearing chart object using
`lane = 3 - lane`; rows, times, hold tails, original chart identity, and
physical inputs are preserved. The reflected geometry must pass marker,
clock and input validation. Ambiguous sources and historical Mirror
recovery are deliberately pending rather than guessed. The judgment trace
uses the same reflection and compares reconstructed counts to saved evidence.
The legacy geometry diagnostics do not infer Mirror ownership.

## R40B–D — Display and rating

`side_judgments`, Dan credit, aggregates, and the ranking selection remain
unchanged. The desktop read model separately publishes
`display_simulations`, with scopes:

- `verified`: validated side-specific judgments (credit is independent).
- `simulation_only`: verified full replay simulation, but not a verified
  creditable side (e.g. a Hybrid base ScoreV2 result without secondary LN
  eligibility).
- `diagnostic`: internally consistent full simulation without Dan eligibility.

Each display result must pass the pinned worker, mode, accuracy and judgment
inventory checks. No estimated, partial or theoretical simulation is promoted
to a full simulation. A diagnostic plot is available only if strict ordinary
reconstruction reproduces its published counts; otherwise the displayed
aggregate counts remain available with a specific reconstruction error.
No diagnostic fields enter rating, progression, clears, or insight aggregates.

Updating a profile after calculation-source changes may require a one-time
cache rebuild under the existing source-binding policy. Do not bypass source
validation or edit published ratings.
