# Changelog

All notable changes to Library Sorter for Steam. The release notes on GitHub are taken from this file.

## [Unreleased]

- Privacy statement (`PRIVACY.md`), shown by the installer before installing.
- README explains the SmartScreen warning and how to verify a download.

## [1.0] - 2026-11-30

First public release.

### Added
- Windows installer (per-user, no admin rights) and a portable zip that keeps everything next to the program.
- Settings window: Steam folder, account, store region and optional Steam Web API key; first-run setup.
- Settings and data live in `%APPDATA%\LibrarySorter` (or the `data` folder in portable mode); settings from older copies are migrated once.
- Store region selection for prices (any Steam region; guessed from the system language on first run).
- Backups of Steam's sort-name files before every change, and **Revert**: go back to the first backup or any later one. Reverting is written as a new change, so Steam's cloud sync keeps it.
- Delete-saved-data options in the program and in the uninstaller.
- Update check against GitHub Releases (can be switched off).
- Error log (`error.log` in the data folder) instead of silent failures; clear messages when Steam has not created its sort storage yet.

### Notes
- The first releases are not code-signed, so Windows SmartScreen may warn. Verify the download with `SHA256SUMS.txt` or `gh attestation verify` (see README).
- Not affiliated with or endorsed by Valve.
