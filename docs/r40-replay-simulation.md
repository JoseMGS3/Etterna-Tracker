# R40 — Replay simulation and Dan credit

Selected for the public edition after R42A independently reconstructed 3,928 historical scores with no detected regression in published credit, rating, progression or clear data. The Windows packaging checks run separately.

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

## R41 diagnostic evidence

When physical input ordering or hold marker ownership remains uncertain, Tracker can show verified recorded tap estimates and inventory coverage. These readings exclude hold judgments and unrecorded notes. They do not change pending status or count toward Dan. Historical validation compares credit and verified simulation evidence independently from these diagnostic messages.
