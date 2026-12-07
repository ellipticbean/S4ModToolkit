# S4 Mod Toolkit

A free mod manager for The Sims 4.

I made this because the usual Sims 4 Mod Manager only really keeps track of stuff from CurseForge, and most of my CC comes from Patreon, Tumblr, TSR and a dozen other places. This one doesn't care where a mod came from. It also has a bunch of troubleshooting tools I got tired of doing by hand.

It runs on your own PC and opens in your browser. No account, no ads, nothing gets uploaded anywhere.

![My Mods](docs/my-mods.png)

## Getting it

Grab `S4ModToolkit.exe` from the [Releases](../../releases) page and double-click it.

Windows will probably say "Windows protected your PC" the first time, because I'm not paying for a code-signing certificate. Click More info, then Run anyway.

If you'd rather run it from the source: install [Python](https://www.python.org/downloads/) (tick "Add python.exe to PATH" during setup), download this repo (Code > Download ZIP), unzip it and double-click `Start Mod Toolkit.bat`. That's it, there's nothing else to install.

The first time it opens there's a short walkthrough. You can bring it back any time from the Walkthrough link at the bottom of the sidebar.

## What it does

**My Mods.** Every .package and .ts4script you have, with an on/off switch. You can search, filter and sort, and edit a bunch at once. It reads inside each file to work out whether it's CAS, build/buy, gameplay or a script mod.

**Keeping track of where things came from.** Windows quietly remembers which web page a download came from, so the toolkit can fill in the link on its own for anything you download from now on. You can also add the creator, version, tags and notes yourself.

**Creators & Sources.** If you already have a huge Mods folder with no links, this groups everything by creator folder or by the tag at the start of the file name (like `[W]` or `SurelySims_`), so you paste one link per creator instead of one per file. If you used the old Sims 4 Mod Manager, it can also pull in all the CurseForge links that program saved.

![Creators & Sources](docs/creators-sources.png)

**Downloads Inbox.** New mods sitting in your Downloads folder show up here. Install them in one click. Zips get unzipped, and if a file has the same name as something you already have, it replaces the old one in the same spot.

**Health Check.** Catches the usual stuff: a missing Resource.cfg, mods switched off in the game options after a patch, script mods more than one folder deep, empty or broken files, Sims 3 files, duplicates, zips nobody unzipped, empty folders, and script mods you haven't checked since the last patch. Most of it can be fixed with one click.

![Health Check](docs/health-check.png)

**Conflicts.** Finds mods that change the same thing in the game, and script mods that contain the same code (usually an old copy you forgot to delete).

**Profiles.** Save which mods are on and switch between setups.

**50/50 Finder.** The standard "turn off half your mods" method, except it moves the files for you and remembers where you were between game launches. Even a few thousand mods only takes about a dozen rounds.

**Error Logs.** Reads lastException files and the Better Exceptions and MCCC reports, and tells you which mods are probably involved. You can delete old logs from here too.

**Tools.** Clear the cache, zip up your Mods, saves and Tray as a backup, export your mod list to a spreadsheet (and import it back on a new PC), and a Play button.

![Downloads Inbox](docs/downloads-inbox.png)

## Good to know

- Turning a mod off moves it to `The Sims 4\Mods_Disabled` with the same sub-folders, so turning it back on puts it right where it was.
- Removing a mod never deletes it. It goes into a Removed Mods folder in case you change your mind.
- Your links, notes and profiles are saved in `%APPDATA%\S4ModToolkit`.
- Close the game before turning mods on/off or clearing the cache.

## Building the exe yourself

```
py -m pip install pyinstaller
py -m PyInstaller --onefile --name S4ModToolkit --add-data "ui.html;." S4ModToolkit.py
```

It ends up in the `dist` folder. GitHub also builds it automatically: bump `VERSION` in `s4core.py`, push, and a new release with the exe shows up a few minutes later (see `.github/workflows/build.yml`).

## How it's put together

- `s4core.py` does the actual work: scanning, reading package files, the health check and so on
- `S4ModToolkit.py` is a tiny local web server. It only listens on 127.0.0.1 and needs a random token, so other websites can't talk to it
- `ui.html` is the whole interface

Bug reports and ideas are welcome in Issues.

## License

MIT, see [LICENSE](LICENSE). Not made by or affiliated with EA or Maxis.
