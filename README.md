# Etterna-Tracker

I wanted something like [Mania Hub](https://github.com/aleju03/mania-hub) for Etterna. After a session I'd look at my rating and wonder which scores actually moved it. Was it that messy 1.1x run, or the 97% I finally got at 1.0x?

I built Etterna-Tracker so I could go back and check. It reads your local 4K scores and tracks both your Etterna rating and your Dan ranks for Rice and long notes (LN).

[Quick start](#getting-started) · [How it works](#how-it-works) · [Dan ratings](#how-dan-works) · [Build from source](#building-from-source)

## Getting started

You'll need **Windows x64**, [WebView2](https://developer.microsoft.com/en-us/microsoft-edge/webview2/), and a local Etterna profile. The ZIP includes Python, Node.js, Pillow, and the scoring engines.

1. Sign in to GitHub and find the latest successful **Public Windows x64 portable (R38)** run in [Actions](https://github.com/JoseMGS3/Etterna-Tracker/actions?query=branch%3Arelease%2Fpublic-r38).
2. Under **Artifacts**, download `Etterna-Tracker-R38-windows-x64` and extract the whole ZIP.
3. Open `Etterna-Tracker.exe`. Keep the `runtime` folder next to it.
4. Pick your Etterna installation and profile, then click **Import scores**.

This is an unsigned preview. Each build stays available for 14 days.

## What I use it for

- **Progression** — Pick a skillset and drag across the graph to see which scores helped you gain rating over that period.
- **Charts** — Compare your runs at different rates, or filter by MSD and skillset to find charts you haven’t played.
- **My stats** — Go through your recent plays, check your top scores, or see how long your sessions usually last.
- **Score details** — With a replay, you can zoom in on a tricky section and see if one hand was hitting early.
- **Clears** — See your course clears and near misses, then open the score behind each one.

## How it works

Tracker reads the files Etterna already saves on your PC. It keeps its own databases in `%LOCALAPPDATA%\Etterna-Tracker\data` and leaves your game files alone.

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

### Why does my rating look different on the graph?

**My stats** shows the rating Etterna saved in your profile. For **Progression**, Tracker goes through your saved scores in date order and estimates your rating at the end of each day. Deleted or undated scores can leave gaps.

Play a chart twice at 1.0x and its **MSD** (chart difficulty) stays the same. Your **SSR** (the rating for that play) can change with each attempt.

## How Dan works

For Dan, I use the chart difficulty at the rate you played and the accuracy from a replay simulation. That's why the accuracy you see under **Dan Simulation** can differ from your Wife score in Etterna.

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

**What if I play the same chart at five different rates?**

All five scores stay in your history. Only the one with the highest Dan credit counts for that chart family on each side. A cleaner run at a lower rate can beat a faster one.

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

If you're still stuck, [open an issue](https://github.com/JoseMGS3/Etterna-Tracker/issues) and tell me what you were doing when it happened. You can attach the report from **Export diagnosis**. Please keep your profile and replays private.

</details>

## Building from source

<details>
<summary>Windows setup and dependencies</summary>

The desktop app uses React and TypeScript inside Tauri 2. Python handles imports and SQLite queries. Rust runs the Dan and SSR engines, and Node.js runs the replay and reference scripts.

Install Git, Python 3.13, Node.js 22 with npm, stable Rust with Cargo, MSVC C++ Build Tools, and WebView2. From the repository root on `release/public-r38`, run these commands in PowerShell.

```powershell
python scripts/prepare_desktop_engines.py
python scripts/desktop_dev.py
```

The first command fetches the pinned Mania Hub reference and builds both engines. The second installs missing frontend dependencies and opens the app. Install Pillow if you want chart artwork in development.

[Build workflow](.github/workflows/portable-candidate.yml) · [Packaging notes](docs/public-r38.md) · [Importer](docs/phase-1.md) · [SSR calculations](docs/phase-2.md)

</details>

## Credits and license

Thanks to [aleju03](https://github.com/aleju03) for [Mania Hub](https://github.com/aleju03/mania-hub). I adapted parts of the interface and the Dan calculations from that project.

Etterna-Tracker is an independent project by [JoseMGS3](https://github.com/JoseMGS3) under the [MIT License](LICENSE). See the [frontend credits](frontend/THIRD_PARTY_NOTICES.md) and `runtime/notices` for third-party licenses.
