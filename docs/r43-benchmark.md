# R43B incremental update benchmark

Run from the dev repository on Windows after preparing the recovered R43 workspace.
Close Tracker completely (including the tray), and keep its automatic updates
from running during this session. The benchmark invokes the normal manual update
against the existing recovered dev database. It does not reset caches, edit
Etterna, or update the public database.

```powershell
& "C:\Python315\python.exe" -m scripts.benchmark_r43
```

Follow the nine prompts. Save the Etterna profile before confirming gameplay
steps. Enter **s** to skip a scenario or **q** to pause. Run the same command to
resume. Failed and interrupted attempts remain in the report. T08 requires
opening and closing the dev app without playing or updating.

Reports are written after every attempt to
`%LOCALAPPDATA%\Etterna-Tracker\dev-r40-recovered\r43-benchmark`.
Share `r43_benchmark.json` for analysis. CSV and Markdown provide a summary.
Use `--out <new-folder>` to start a separate session. Keep the revision, engine
and performance settings constant throughout a session.

The report checks the new score inventory against each requested gameplay
scenario, compares historical score fields and rating values with an identical
profile, and marks intervening publications or changes to the live profile as
inconclusive. The normal update can legitimately change published ratings when
new scores arrive. A successful run measures current R43 performance, not a
speedup over a previous release. T01 does not force a cold cache, and T08 measures
the post-restart update rather than UI startup time. Resource measurements are
included when emitted by the normal runtime.
