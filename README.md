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

Etterna must have populated Cache/cache.db. Use a new output filename each time; reports are not overwritten. The JSON lists score metadata, replay locations, resolved 4K charts and unresolved reasons. Without --ssr it does not calculate ratings.

Tests: `python -m unittest discover -s tests -v`.

See [phase 1 notes](docs/phase-1.md) for source provenance and limitations.

## Phase 2: native SSR and optional incremental cache

See [phase 2 notes and parity commands](docs/phase-2.md). This branch is experimental; native SSR numerical parity must be validated before merge.

## Phase 6: desktop development

See [My Stats desktop UI](docs/desktop-ui.md) for the initial read model, Tauri development shell, requirements and local launcher. The stable scoring backend remains separate from the desktop feature branch.
