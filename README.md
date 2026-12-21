# Etterna-Tracker

**A desktop companion for Etterna 4K players.** Browse your scores, compare attempts at different rates, and see which plays helped your rating climb. Tracker reads your local profile and keeps its own data separate from Etterna.

[Get the Windows build](https://github.com/JoseMGS3/Etterna-Tracker/actions?query=branch%3Arelease%2Fpublic-r38) · [Quick start](#quick-start) · [Ratings](#reading-your-ratings) · [Troubleshooting](#troubleshooting)

## What changed since your last session?

Open **Progression** and drag from one date to another. Pick a skillset to see up to ten plays that contributed the most to your gains. If a replay is available, open the score to see which notes you hit early or late in each lane.

![Select a date range on the progression graph, find the biggest gains, then inspect a play's timing plot.](docs/images/progression.png)

| View | What you can do |
| --- | --- |
| **My stats** | Check your best plays, strongest skillsets, play streaks, and session lengths. |
| **Charts** | Filter your library by difficulty or skillset, find unplayed charts, and compare past attempts. |
| **Score details** | Review accuracy, judgments, and timing. Switch between Etterna results and the Dan simulation. |
| **Clears** | See which courses you cleared, how close you came on other attempts, and which scores earned credit. |

## Quick start

You'll need **64-bit Windows**, [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/en-us/microsoft-edge/webview2/), and a local Etterna profile. Run Etterna once so it can build its song cache.

1. Sign in to [GitHub Actions](https://github.com/JoseMGS3/Etterna-Tracker/actions?query=branch%3Arelease%2Fpublic-r38) and open the latest successful run of **Public Windows x64 portable (R38)**.
2. Under **Artifacts**, download `Etterna-Tracker-R38-windows-x64` and extract the entire ZIP.
3. Open `Etterna-Tracker.exe`. Keep the `runtime` folder beside it.
4. Choose your Etterna installation and local profile, then select **Import scores**.

After a session, let Etterna save your scores. Select **Reload** in Tracker or enable **Automatic updates** in Settings.

> [!NOTE]
> The current Windows build is an unsigned preview. Each download is available for 14 days. The portable package includes Python, Node.js, Pillow, and the scoring engines.

## Reading your ratings

![MSD describes chart difficulty at a given rate. SSR measures one play. Dan ranks come from qualifying clears.](docs/images/ratings.png)

**MSD** changes with the music rate. **SSR** reflects your performance on a specific attempt. Two plays on the same chart at the same rate can have different SSRs.

**Dan** tracks Regular (Rice) and Long Note (LN) progress separately. Tracker uses eligible plays to calculate each rank. A verified course clear can raise your current rank without changing earlier points on the graph.

**My stats** shows the player ratings saved by Etterna. Tracker reconstructs the progression graph from dated scores, so its latest estimate can differ from your profile.

## Troubleshooting

| Problem | What to try |
| --- | --- |
| Etterna isn't listed | Paste the path to `Etterna.exe` or the folder containing `Songs` and `Save`, then select **Scan again**. |
| A score has no Dan rating | Open **My stats → Unrated** to check why. Missing replay data or an ambiguous chart match can prevent scoring. |
| An import failed | Open **Settings → Diagnostics & recovery**. Select **Check data**, then **Retry import**. Your last successful import stays available. |

Tracker stores its databases and settings in `%LOCALAPPDATA%\Etterna-Tracker\data`. To [report a problem](https://github.com/JoseMGS3/Etterna-Tracker/issues), include the steps to reproduce it and the report from **Export diagnosis**. Keep your profile and replays private.

## For developers

The desktop app uses **React and TypeScript** inside **Tauri 2**. Python imports scores into SQLite, Rust powers the scoring engines, and Node.js runs the replay and reference scripts.

<details>
<summary>Run the desktop app from source on Windows</summary>

Install Git, Python 3.13, Node.js 22 with npm, stable Rust with Cargo, MSVC C++ Build Tools, and WebView2. From the repository root on the `release/public-r38` branch, run the following commands in PowerShell.

```powershell
python scripts/prepare_desktop_engines.py
python scripts/desktop_dev.py
```

The first command fetches the pinned Mania Hub reference and builds the Dan and SSR engines. The second installs missing frontend dependencies and launches the app. Pillow is optional for local chart artwork in development.

[Build workflow](.github/workflows/portable-candidate.yml) · [Packaging notes](docs/public-r38.md) · [Importer](docs/phase-1.md) · [SSR calculations](docs/phase-2.md)

</details>

## Credits and license

Etterna-Tracker is an independent project by [JoseMGS3](https://github.com/JoseMGS3), released under the [MIT License](LICENSE). The desktop interface and Dan calculations draw on [Mania Hub](https://github.com/aleju03/mania-hub). See the [frontend credits](frontend/THIRD_PARTY_NOTICES.md) and the notices in `runtime/notices` for third-party licenses.
