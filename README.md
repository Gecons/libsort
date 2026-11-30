# Library Sorter for Steam

Put the games in your Steam collections in **the order you want**. Drag them around, press Apply, and Steam shows them in that order.

Steam can only sort a collection by name, play time and a few other fixed options. This program gives every game in a collection a "Custom Sort Name" (`001`, `002`, `003`, ...) in the order you choose, and Steam sorts by that.

Free, open source (MIT), Windows. **Not affiliated with or endorsed by Valve.** Steam is a trademark of Valve Corporation.

## What it does

- Your collections on the left, the games of the selected one on the right. Drag to reorder, or use Alt+Up / Alt+Down, "Move selected to #" and "Top". Ctrl+Z undoes.
- Shows each game's full price in your region, release quarter and number of positive reviews, to help you decide the order ("Store data" button).
- Your draft is saved as you go. Nothing touches Steam until you press **Apply**.
- Every Apply makes a backup first. You can revert to any of them (and to the oldest one, `first_backup`) from **Tools > Undo and clean up**.

## Install

Download from the [latest release](../../releases/latest):

| File | For |
|---|---|
| `LibrarySorter-Setup-<version>.exe` | Normal install (no administrator rights needed), Start Menu entry, uninstaller |
| `LibrarySorter-<version>-portable.zip` | Unzip anywhere. Keeps its data in a `data` folder next to the program |
| `SHA256SUMS.txt` | Checksums, to verify your download |

**Windows may warn you** ("Windows protected your PC" or an antivirus notice). The program is new and not yet signed, so Windows has no reputation for it. If you would rather not trust a download, everything here is open source: [run it from source](#run-from-source) or build it yourself.

### Check your download

Every file is built by GitHub Actions from the tagged source, and each release carries a build attestation. With the [GitHub CLI](https://cli.github.com/):

```
gh attestation verify LibrarySorter-Setup-1.0.exe --repo Gecons/libsort
```

This proves the file was built from this repository's code and not uploaded by hand. You can also compare its SHA-256 with `SHA256SUMS.txt` (PowerShell: `Get-FileHash <file>`).

## First start

1. A setup window asks for your **Steam folder** (found automatically in most cases), your **Steam account**, and your **price region**.
2. The **API key is optional.** The program reads your library from Steam's own files. A key only helps when those are not enough.
3. **Close Steam completely** (tray icon > Exit Steam) before pressing Apply. Start Steam afterwards and check a game's Properties > Customization.

If Steam has never stored a sort name for your account, the program tells you to set one custom sort name by hand in Steam once. After that it can write all the others.

## Safety

- The program changes only two Steam files: `cloud-storage-namespace-3.json` and `cloud-storage-namespaces.json` in `Steam\userdata\<your id>\config\cloudstorage`. It refuses to write if they are not in the format it expects.
- Backups go to `sortdesk_backups` in that same folder. The oldest (`first_backup`) is kept; the newest five more are kept.
- **Tools > Undo and clean up** can revert sort names to a backup, discard your unapplied draft, delete the backups, or delete everything the program saved.
- Settings and cached data are in `%APPDATA%\LibrarySorter` (Tools > Open data folder). Uninstalling asks whether to delete them too.

## Privacy

See [PRIVACY.md](PRIVACY.md) for the full list. In short: the program talks to Steam's store and Web API (prices, reviews, release dates, game names), and to GitHub to look for a newer version (you can switch that off in Settings). Nothing else leaves your PC. There is no account and no tracking. An API key, if you add one, is only stored in your own settings file.

## Code signing policy

Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org). *(Applies once signing is active; the first releases are unsigned.)*

- Only the program's own Windows files, built by GitHub Actions from this repository, are signed.
- Team roles: Gecons is the author, reviewer and approver. Every signed release is approved manually.
- Privacy: see [PRIVACY.md](PRIVACY.md). The installer shows it before installing.

## Something stopped working?

Steam changes its servers sometimes (the review numbers once moved to a new address). Please [open an issue](../../issues/new/choose) with the program version (Tools > About) and `error.log` if there is one (Tools > Open data folder).

## Run from source

Needs Windows and Python 3.11 or newer (with Tkinter, which the python.org installer includes). No packages to install.

```
python sorter.py
```

or double-click `sorter.bat`.

## Build the .exe yourself

```
python -m pip install --require-hashes --no-deps -r requirements-build.txt
python -m PyInstaller LibrarySorter.spec --noconfirm
```

The result is `dist\LibrarySorter\LibrarySorter.exe`. Pushing a version tag such as `v1.0` builds the installer and portable zip on GitHub (see `.github/workflows/release.yml`). The tag must match `APP_VERSION` in `sorter.py`.

## Tests

```
python -m unittest discover -s tests -v
```

They use fake Steam folders and never touch a real Steam install. On Linux, GUI tests need `python3-tk` and `xvfb-run -a` in front. They also run on every push (see `.github/workflows/ci.yml`). More in [CONTRIBUTING.md](CONTRIBUTING.md); changes per version in [CHANGELOG.md](CHANGELOG.md).

## License

MIT, see [LICENSE](LICENSE).
