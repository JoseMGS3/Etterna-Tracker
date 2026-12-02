# Etterna-Tracker
Mania tracker but etterna

## Phase 1 prototype

Local, read-only 4K chart and profile importer. Python 3.10+; no external packages. From the repository root:

```powershell
python -m tracker --etterna "C:\Games\Etterna" --output import-report.json
```

If more than one profile exists, specify its XML or gzip path:

```powershell
python -m tracker --etterna "C:\Games\Etterna" --profile "C:\Games\Etterna\Save\LocalProfiles\00000000\Etterna.xml" --output import-report.json
```

Etterna must have populated Cache/cache.db. Use a new output filename each time; reports are not overwritten. The JSON lists score metadata, replay locations, resolved 4K charts and unresolved reasons. It does not calculate ratings yet.

Tests: `python -m unittest discover -s tests -v`.

See [phase 1 notes](docs/phase-1.md) for source provenance and limitations.
