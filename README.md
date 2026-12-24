# Etterna-Tracker

Etterna-Tracker is a Windows app for tracking your 4K scores in Etterna. You can compare plays across rates, review replay timing, and follow your skill ratings and Dan ranks over time.

[Quick start](#getting-started) · [How it works](#how-it-works) · [Replays](#how-replays-work) · [Dan ratings](#how-dan-works) · [Build from source](#building-from-source)

## Getting started

You'll need **Windows x64**, [WebView2](https://developer.microsoft.com/en-us/microsoft-edge/webview2/), and a local Etterna profile. The ZIP includes Python, Node.js, Pillow, and the scoring engines.

1. Check [Releases](https://github.com/JoseMGS3/Etterna-Tracker/releases) for a Windows portable download. If no release is available yet, sign in and download `Etterna-Tracker-R38-windows-x64` from the latest successful **Public Windows x64 portable (R38)** [main build](https://github.com/JoseMGS3/Etterna-Tracker/actions?query=branch%3Amain).
2. Extract the whole ZIP; the executable needs its accompanying runtime folder.
3. Open `Etterna-Tracker.exe`. Keep the `runtime` folder next to it.
4. Pick your Etterna installation and profile, then click **Import scores**.

This is an unsigned preview. Actions artifacts expire after 14 days; published release assets are separate.

## How it works

Tracker reads your local profile, charts, and replays without modifying them. It stores its own data in `%LOCALAPPDATA%\Etterna-Tracker\data`.

```mermaid
flowchart LR
    subgraph game["Etterna"]
        profile["Local profile"]
        cache[("Song cache")]
        files["Charts and replays"]
    end
    subgraph tracker["Etterna-Tracker"]
        importScores["Python<br/>Match scores<br/>to charts"]
        analyze["Rust + Node.js<br/>Analyze plays"]
        db[("Local SQLite<br/>database")]
        importScores --> analyze --> db
    end
    profile --> importScores
    cache --> importScores
    files --> analyze
    db --> ui["Desktop app<br/>Tauri + React"]
```

Once Etterna saves your scores, click **Reload** or turn on **Automatic updates**. Tracker reuses previous results when it can. If an update fails, you can still browse your last successful import.

## How replays work

Open a score to inspect your timing. Tracker uses the score's `ScoreKey` to find the replay files in Etterna's `Save` folder. The two views use different parts of the recording.

```mermaid
flowchart LR
    subgraph files["Etterna replay files"]
        offsets["ReplaysV2<br/>Recorded offsets"]
        inputs["InputData<br/>Key presses and releases"]
    end
    offsets --> native["Etterna Native<br/>J4 timing plot"]
    inputs --> match["Check chart and timing"]
    chart["Chart + rate"] --> match
    match --> dan["Dan Simulation<br/>Rejudged notes"]
```

**Etterna Native** plots each hit against the chart's beats. The vertical distance from zero shows how early or late you hit the note, in milliseconds. Misses and dropped holds appear at the bottom of the plot.

**Dan Simulation** matches your key presses and releases to the chart at the rate you played. Tracker checks that the timing lines up and that the simulated judgments match the totals from the import before displaying the plot.

Drag across either plot to isolate a section, then filter by hand or lane. For example, if you lost accuracy during a stream, compare the left and right hands over the same few beats.

<details>
<summary>Why can I see a score but only one replay view?</summary>

Etterna stores the score in your profile separately from the replay files. You can still see the native timing plot if `ReplaysV2` is available but the input recording is missing. The Dan plot also needs the matching chart version and a supported set of modifiers. Tracker reads both compressed and uncompressed input recordings. Mirror is supported when the replay and chart geometry can be verified. Other geometry-changing modifiers are excluded from Dan credit.

</details>

## How Dan works

Dan credit depends on chart difficulty at the rate played and accuracy in the replay simulation. The Mixed chart panel separates chart difficulty, simulation results and credited Dan. My stats includes a simulation status filter for Tracked and Unrated plays. The simulation uses different judgment rules, so its accuracy can differ from your Wife score in Etterna. Diagnostic results and recorded tap estimates are labelled separately and do not contribute to Dan.

```mermaid
flowchart TD
    chart["Chart + rate"] --> raw["Chart difficulty"]
    replay["Replay"] --> acc["Simulated accuracy"]
    chart --> acc
    raw --> credit["Dan credit for this play"]
    acc --> credit
    credit --> best["Keep the best qualifying clear<br/>per chart family on each side"]
    subgraph rice["Regular · Rice"]
        rc["Jack, Tech, Speed, Stamina"] --> rank["Regular Dan"]
    end
    subgraph holds["Long notes · LN"]
        ln["Combined LN clears"] --> lnRank["LN Dan"]
    end
    best --> rc
    best --> ln
```

If you play the same chart at several rates, all attempts stay in your history. Only the highest credit per chart family counts toward each rank.

<details>
<summary>How many clears do I need?</summary>

You need at least four qualifying chart families for a calculated rank on either side. Each calculation considers up to 20 of your best clears and can drop unusually low ones.

For Rice, each skillset needs four clears where it's the primary skill. Once at least two skillsets have a rating, your Regular Dan is their average. Until then, it uses your overall Rice clears. LN uses one combined pool.

A verified course clear can raise your current Dan. The graph only uses ordinary clears, so that increase won't show up retroactively.

</details>

<details>
<summary>Troubleshooting and bug reports</summary>

| If you see this | Try this |
| --- | --- |
| Etterna isn't listed | Paste the path to `Etterna.exe` or the folder containing `Songs` and `Save`. Click **Scan again**. |
| The song cache is missing | Open Etterna, let it load your songs, then close it and scan again. |
| A play has no Dan rating | Check **My stats → Unrated**. Tracker may be missing the replay or unable to match the chart. |
| An import failed | Go to **Settings → Diagnostics & recovery** and click **Check data**, then **Retry import**. |

To [report a bug](https://github.com/JoseMGS3/Etterna-Tracker/issues), include the steps to reproduce it. You can attach the report from **Export diagnosis**. Keep your profile and replays private.

</details>

## Building from source

From the root of the repository, run this command in PowerShell on Windows x64 with [WinGet](https://github.com/microsoft/winget-cli) available.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\setup_windows.ps1
```

The [setup script](scripts/setup_windows.ps1) installs missing tools and adds the C++ workload to Visual Studio 2022 Build Tools if needed. It creates a Python virtual environment in `.venv`, installs Pillow and the frontend dependencies, and builds the Dan and SSR engines. Windows may ask for administrator approval or a restart. If you restart, run the same command again.

Open a new PowerShell window in the same folder to launch the development build.

```powershell
.\.venv\Scripts\python.exe scripts\desktop_dev.py
```

<details>
<summary>Build dependencies and project files</summary>

- **Windows** — Git, Visual Studio C++ Build Tools, Windows SDK, and WebView2.
- **Desktop** — Rust with Cargo, Tauri 2, Node.js 22.12+ with npm, React, and TypeScript.
- **Data and scoring** — Python 3.13, SQLite, Pillow, and the pinned Mania Hub reference.

[Build workflow](.github/workflows/portable-candidate.yml) · [Packaging notes](docs/public-r38.md) · [Importer](docs/phase-1.md) · [SSR calculations](docs/phase-2.md)

</details>

## Credits and license

The interface and Dan calculations are based in part on [Mania Hub](https://github.com/aleju03/mania-hub) by [aleju03](https://github.com/aleju03).

Etterna-Tracker is an independent project by [JoseMGS3](https://github.com/JoseMGS3) under the [MIT License](LICENSE). See the [frontend credits](frontend/THIRD_PARTY_NOTICES.md) and `runtime/notices` for third-party licenses.
