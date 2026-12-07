# S4 Mod Toolkit

A free, open-source mod manager for **The Sims 4** that keeps track of mods from **any site**: Patreon, CurseForge, The Sims Resource, Tumblr, itch.io, Mod The Sims and more. It also comes with a set of troubleshooting tools.

It runs on your own PC and opens in your web browser. No account, no ads, and it never uploads anything.

![My Mods](docs/my-mods.png)

## Download

**Easiest:** go to [**Releases**](../../releases), download `S4ModToolkit.exe` and double-click it.

> Windows may show a "Windows protected your PC" warning because the program isn't signed. Click **More info → Run anyway**.

**Or run it from source:** install [Python](https://www.python.org/downloads/) (tick *"Add python.exe to PATH"*), download this repo as a ZIP (green **Code** button → **Download ZIP**), unzip it, and double-click **`Start Mod Toolkit.bat`**.

Nothing else needs installing. Only Python's standard library is used.

## Features

| | |
|---|---|
| **My Mods** | Every `.package` and `.ts4script` file with an on/off switch. Search, filter, sort, bulk edit. Mod type (CAS / Build-Buy / Gameplay / Script) is detected by reading inside each file. |
| **Source tracking from any site** | Windows remembers which web page each download came from, so the toolkit fills in the link automatically. You can also add a creator, version, tags, notes and a status. |
| **Creators & Sources** | Your mods grouped by creator folder or file-name tag (like `[W]` or `SurelySims_`). Paste one link per creator and every file gets it. It can also import everything the old *Sims 4 Mod Manager* knew about your CurseForge mods. |
| **Downloads Inbox** | New mods in your Downloads folder, ready to install. Unzips them, sorts them into folders, and replaces old versions in place as updates. |
| **Health Check** | Finds a missing `Resource.cfg`, mods turned off in the game's options, script mods too deep in folders, broken or empty files, Sims 3 files, duplicates, unextracted zips, empty folders, and script mods you haven't checked since the last patch. Most of these can be fixed with one click. |
| **Conflicts** | Finds mods that change the same thing in the game, and script mods that contain the same code. |
| **Profiles** | Save which mods are on and switch setups with one click. |
| **50/50 Finder** | Walks you through finding a broken mod by turning off half at a time. It moves the files for you and remembers where you were between game launches. |
| **Error Logs** | Reads `lastException`, Better Exceptions and MCCC error files, points to the mods that are probably involved, and lets you delete old logs. |
| **Tools** | Clear the game cache, back up Mods, Saves and Tray to a zip, export or import your mod list as a CSV, see stats, and launch the game. |

![Health Check](docs/health-check.png)
![Creators & Sources](docs/creators-sources.png)
![Downloads Inbox](docs/downloads-inbox.png)

## How it stores things

- Turned-off mods go to `The Sims 4\Mods_Disabled`, keeping the same sub-folders, so turning them back on puts them exactly where they were.
- "Remove" never deletes a mod. It moves the file to the toolkit's `Removed Mods` folder.
- Your links, notes and profiles are saved in `%APPDATA%\S4ModToolkit`.

## Building the .exe yourself

```
py -m pip install pyinstaller
py -m PyInstaller --onefile --name S4ModToolkit --add-data "ui.html;." S4ModToolkit.py
```

The program ends up in `dist\`. This repo also builds it automatically: push a tag like `v1.2` and GitHub Actions attaches `S4ModToolkit.exe` to a new release.

## Files

- `s4core.py`: the engine (scanning, reading package files, health checks and so on)
- `S4ModToolkit.py`: the small local web server, which only listens on `127.0.0.1` and uses a random access token
- `ui.html`: the interface

## License

MIT. See [LICENSE](LICENSE). Not affiliated with or endorsed by Electronic Arts or Maxis.
