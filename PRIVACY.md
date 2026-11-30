PRIVACY - Library Sorter for Steam

The program works on your own PC. It has no account, no analytics, no advertising and no tracking, and it does not upload your library, your sort order or your files anywhere.

It does connect to the internet in these cases only:

1. Steam (store.steampowered.com, api.steampowered.com). When you press "Store data", it asks Steam's public servers for game prices, release dates and review counts. Steam sees the game IDs and the price region you chose, and your IP address, like any request from your PC. If you add a Steam Web API key in Settings, the program also asks Steam for your list of owned games (your key and Steam ID go to Steam, and nowhere else).

2. GitHub (api.github.com). The program checks for a newer version about once at startup, by asking GitHub for the latest release of this project. GitHub sees your IP address and the program version. You can turn this off in Settings ("Look for a newer version on GitHub when the program starts"); Tools > Check for updates now then looks only when you choose.

3. Your browser. "Open Steam store page" and "Open on SteamDB" in the right-click menu open those sites in your normal browser, only when you click them.

Nothing else is sent. Nothing is sent to the author of the program.

What is stored on your PC: your settings (Steam folder, account, region, optional API key), your unapplied draft and a cache of prices and reviews, in %APPDATA%\LibrarySorter (or the "data" folder in portable mode). Backups of Steam's sort-name files are kept in Steam's own folder. You can delete all of it from Tools > Undo and clean up, or when you uninstall.

Steam and GitHub have their own privacy policies, which apply to those requests. The program bundles the Python runtime and Tk, which do not send any data themselves.

Questions: open an issue at https://github.com/Gecons/libsort/issues
