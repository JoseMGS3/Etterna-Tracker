# Experimental development mode

Run from the dev branch after installing the development dependencies:

```powershell
.\.venv\Scripts\python.exe scripts\desktop_dev.py --experimental
```

The development launcher enables Recommended, Personal Performance Model, Library validation, MinaCalc diagnostics, and R33 Sessions in a source build. The default experimental database is separate from the public preview. To reuse an existing development database, pass `--db` with its path (close the other Tracker instance first). Existing R33 artifacts may be required. Select and pin the validated MinaCalc executable in Settings if using Native 527. The engine is not included in the public portable build.

Without `--experimental` or when packaged, the public feature restrictions remain active. Native rating shadow checks are manual; the ordinary published rating is unchanged.

## Recover a source manifest mismatch

Close Tracker before applying recovery. Use the same database that you pass to the development launcher:

```powershell
.\.venv\Scripts\python.exe -m scripts.recover_source_manifest --db "path/to/desktop-ui.db" --apply
```

The command searches the configured manifest, nearby reference files and repository root. It accepts only the exact SHA-256 pinned by the saved publication (including a newline conversion if that exactly restores the original bytes). It backs up the desktop settings and points them at an independent validated copy. It never changes the baseline hash or scores. If no match is found, use `--search path/to/original-manifest.json` and rerun. Do not reset the baseline to bypass the check.

## Diagnose missing Dan simulations

```powershell
.\.venv\Scripts\python.exe -m scripts.audit_missing_dan --db "path/to/desktop-ui.db" --examples 15
```

The read-only audit separates missing published simulations from simulated scores that did not earn any Dan credit. A plot can also fail to reconstruct an existing published simulation; the score detail displays that error separately.

Mixed score details calculate both chart difficulties on demand from the exact source variant at the played rate, independently of the published player credit. Where no simulation OD was published, the normal chart reference OD is used and identified as such. No score or rating is modified.

## Debug mode and individual score evidence

With the experimental launcher, open **Settings → Developer tools → Debug mode**. Score details reveal selectable/copyable identifiers. If the Windows console cannot open, the in-app developer details remain available.

To inspect the saved backend evidence for one pending score:

```powershell
.\.venv\Scripts\python.exe -m scripts.audit_score_evidence --db "path/to/desktop-ui.db" --score-key "S..."
```

The diagnostic checks the last report against the published snapshot and returns existing evidence only, including unresolved hold-marker candidates if recorded. It does not rerun simulation or grant credit.

For an unresolved hold-drop marker, add `--hold-context` to the score evidence command. The audit reads that score's local InputData and ReplaysV2 and compares the marker against nearby hold spans from each current cached chart candidate. It reports signed time gaps, recorded head hits/misses, and whether the complete V2 inventory matches. The output is diagnostic; a nearby hold is not assumed to own the marker.
