#!/usr/bin/env python3
"""
Library Sorter for Steam: writes Steam "Custom Sort Name" values for many games at once.

Steam keeps these in  <Steam>\\userdata\\<id>\\config\\cloudstorage\\cloud-storage-namespace-3.json
(one entry per app ID, value {"sa":"001"}) and tracks the namespace version in
cloud-storage-namespaces.json. This script edits those two files the same way Steam does
(new timestamp, higher version) and always makes a backup first.

Everyday use: double-click Sorter.bat (or this file). A window opens with your categories, pulled live from Steam.
Drag games to reorder, then press "Apply" (Steam must be closed). Nothing to type, no files to pick.

Commands (standard library only):
  app                         the window (default when you give no command)
  setup                       one time: remember your Steam folder, user number and API link (sorter_config.json)
  check                       show what was found, change nothing
  bundle [--library FILE]     read your Steam files and make ONE file for the page. Pulls your library from the
                              Steam API (if set up) and looks up names that are still missing.
  names [--library FILE]      only look up names of apps that are not in your library file
  apply [--clipboard|--file F] [--limit N] [--yes]
                              preview the changes; with --yes, write them (Steam must be closed)
  restore BACKUP_FOLDER       put a backup back (Steam must be closed)

Optional overrides: --steam "D:\\Program Files\\Steam"   --user 400718399   (defaults come from sorter_config.json)
"""
import argparse
import datetime
import threading
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request

NS_SORT = 3  # namespace that holds the sort names
SA_RE = re.compile(r"^\d{3}$")


# ---------------------------------------------------------------- locating files
APP_NAME = "Library Sorter for Steam"
APP_VERSION = "1.0"
GITHUB_REPO = "Gecons/libsort"      # where the update check looks for new releases (it stays off if this starts with "OWNER/")
DATA_FOLDER_NAME = "LibrarySorter"


def default_data_dir():
    """Where settings and saved data live: %APPDATA%\\LibrarySorter on Windows, or a 'data' folder next to the program
    when a file named portable.txt is there. The environment variable LIBSORTER_DATA overrides both (for tests)."""
    over = os.environ.get("LIBSORTER_DATA")
    if over:
        return os.path.abspath(over)
    if os.path.isfile(os.path.join(HERE, "portable.txt")):      # portable copy: keep everything next to the program
        return os.path.join(HERE, "data")
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, DATA_FOLDER_NAME)


FROZEN = bool(getattr(sys, "frozen", False))           # True inside the .exe built with PyInstaller
HERE = os.path.dirname(sys.executable) if FROZEN else os.path.dirname(os.path.abspath(__file__))
RES = getattr(sys, "_MEIPASS", HERE)                    # where bundled files (the icon) are
DATA = default_data_dir()
# files older versions kept next to the script; they are copied (not moved) into DATA once
MIGRATE_FILES = ("sorter_config.json", "reviews.json", "release_dates.json", "prices.json", "no_store_page.json",
                 "library.json", "names.json", "hidden_games.json", "custom_names.json", "shown_games.json",
                 "pending_changes.json", "reviews_error.txt", "missing_dates.txt")


def prepare_data_dir():
    """Create the data folder. The first time only, copy in what an older version left next to the script
    (the originals stay where they are). Returns the list of copied names."""
    os.makedirs(DATA, exist_ok=True)
    marker = os.path.join(DATA, ".migrated")
    if os.path.isfile(marker):
        return []
    copied, failed = [], False
    if os.path.abspath(HERE) != os.path.abspath(DATA):
        for n in MIGRATE_FILES:
            src, dst = os.path.join(HERE, n), os.path.join(DATA, n)
            if os.path.isfile(src) and not os.path.exists(dst):
                try:
                    shutil.copy2(src, dst)
                    copied.append(n)
                except OSError:
                    failed = True
        src, dst = os.path.join(HERE, "applied"), os.path.join(DATA, "applied")
        if os.path.isdir(src) and not os.path.exists(dst):
            try:
                shutil.copytree(src, dst)
                copied.append("applied/")
            except OSError:
                failed = True
    if not failed:
        try:
            with open(marker, "w", encoding="utf-8") as f:
                f.write("older files next to the script were copied here once\n")
        except OSError:
            pass
    return copied


CONFIG_PATH = os.path.join(DATA, "sorter_config.json")
STEAMID64_BASE = 76561197960265728


def parse_version(text):
    """'v1.2.3' -> (1, 2, 3); a tuple that compares like version numbers do."""
    return tuple(int(x) for x in re.findall(r"\d+", str(text))[:4]) or (0,)


def fetch_latest_release():
    """(version text, release page, "") for the newest GitHub release, or (None, None, reason)."""
    if GITHUB_REPO.startswith("OWNER/"):
        return None, None, "the update check is not set up in this copy"
    req = urllib.request.Request(f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest",
                                 headers={"User-Agent": f"LibrarySorter/{APP_VERSION}", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            j = json.load(r)
    except urllib.error.HTTPError as e:
        return None, None, "no release published yet" if e.code == 404 else f"HTTP {e.code}"
    except Exception as e:
        return None, None, f"{type(e).__name__}: {e}"[:120]
    tag = str(j.get("tag_name") or "") if isinstance(j, dict) else ""
    if not re.search(r"\d", tag):
        return None, None, "unexpected answer"
    url = j.get("html_url")
    if not (isinstance(url, str) and url.startswith("https://github.com/")):
        url = f"https://github.com/{GITHUB_REPO}/releases/latest"
    return tag.lstrip("vV"), url, ""


def log_error(text):
    """Append to error.log in the data folder (the .exe has no console to print to)."""
    try:
        os.makedirs(DATA, exist_ok=True)
        path = os.path.join(DATA, "error.log")
        if os.path.isfile(path) and os.path.getsize(path) > 200000:
            os.replace(path, path + ".old")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"--- {datetime.datetime.now():%Y-%m-%d %H:%M:%S}  {APP_NAME} {APP_VERSION}\n{text}\n")
    except OSError:
        pass


def show_fatal(text):
    """A message box for a failure before the window exists (the .exe shows no console)."""
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror(APP_NAME, text)
        r.destroy()
    except Exception:
        pass


def load_config():
    try:
        with open(CONFIG_PATH, encoding="utf-8-sig") as f:
            c = json.load(f)
        return c if isinstance(c, dict) else {}
    except Exception:
        return {}


def save_config(c):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(c, f, indent=1)


def cmd_setup(a):
    print("One time setup. Everything is saved only in sorter_config.json next to this script.\n")
    cfg = load_config()
    steam = None
    try:
        steam = find_steam(a.steam or cfg.get("steam"))
    except SystemExit:
        pass
    if not steam or not os.path.isdir(os.path.join(steam, "userdata")):
        steam = os.path.normpath(input("Steam folder (for example D:\\Program Files\\Steam): ").strip().strip('"'))
    if not os.path.isdir(os.path.join(steam, "userdata")):
        sys.exit(f"No userdata folder in {steam}. Nothing saved.")
    print("Steam folder:", steam)
    link = input("\nPaste your Steam API link (the one with key= and steamid=) and press Enter,\n"
                 "or just press Enter to skip the automatic library pull:\n> ").strip()
    key = steamid = None
    if link:
        q = urllib.parse.parse_qs(urllib.parse.urlparse(link).query)
        key = (q.get("key") or [None])[0]
        steamid = (q.get("steamid") or [None])[0]
        if not key:
            m = re.search(r"\b([0-9A-Fa-f]{32})\b", link)
            key = m.group(1) if m else None
        if not steamid:
            m = re.search(r"\b(7656119\d{10})\b", link)
            steamid = m.group(1) if m else None
        if not key:
            sys.exit("Could not find the key in that link. Nothing saved.")
        if not steamid:
            steamid = input("Your 17-digit SteamID64 (starts with 7656119): ").strip()
    user = a.user or cfg.get("user")
    if steamid and steamid.isdigit() and len(steamid) == 17:
        user = str(int(steamid) - STEAMID64_BASE)
    ud = os.path.join(steam, "userdata")
    ids = [d for d in os.listdir(ud) if d.isdigit() and d != "0"]
    if not user:
        if len(ids) == 1:
            user = ids[0]
        else:
            user = input(f"Found Steam users {', '.join(ids)}. Which one is yours? ").strip()
    if user not in ids:
        sys.exit(f"User {user} is not in {ud} (found: {', '.join(ids) or 'none'}). Nothing saved.")
    cfg.update({"steam": steam, "user": user})
    if key:
        cfg.update({"apikey": key, "steamid": steamid})
    save_config(cfg)
    print(f"\nSaved. Default user: {user}" + ("   API key: saved (hidden)" if key else "   API: not set"))
    print("Keep sorter_config.json private: it holds your API key. Do not send it to anyone.")
    if key:
        try:
            lib = fetch_library(cfg)
            print(f"API test OK: {len(lib.get('games', []))} games in your library.")
        except SystemExit as e:
            print("API test failed:", e)


def fetch_library(cfg, out_path=None):
    """Pull the owned games (names only needed) from the Steam Web API and save them as library.json."""
    if not cfg.get("apikey") or not cfg.get("steamid"):
        sys.exit("No API key saved. Add one in Tools > Settings.")
    url = "https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/?" + urllib.parse.urlencode({
        "key": cfg["apikey"], "steamid": cfg["steamid"], "include_appinfo": 1,
        "include_played_free_games": 1, "include_free_sub": 1, "skip_unvetted_catalog_apps": 0, "format": "json"})
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"Steam API refused the request (HTTP {e.code}). Check the key in Tools > Settings.")
    except Exception as e:
        sys.exit(f"Could not reach the Steam API: {e}")
    games = data.get("response", {}).get("games")
    if not games:
        sys.exit("The Steam API returned no games. Is your profile's Game details set to Public?")
    if out_path:
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    return data["response"]


def find_steam(arg):
    if arg:
        return os.path.normpath(arg)
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            return os.path.normpath(winreg.QueryValueEx(k, "SteamPath")[0])
    except Exception:
        pass
    for p in (r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam"):
        if os.path.isdir(p):
            return p
    sys.exit("Could not find Steam. Pass --steam \"D:\\Program Files\\Steam\".")


def find_cloud_dir(steam, user):
    ud = os.path.join(steam, "userdata")
    if not os.path.isdir(ud):
        sys.exit(f"No userdata folder in {steam}. Check the --steam path.")
    ids = [d for d in os.listdir(ud) if d.isdigit() and d != "0"]
    if user:
        if user not in ids:
            sys.exit(f"User {user} not found in {ud}. Found: {', '.join(ids) or 'none'}")
        ids = [user]
    if len(ids) != 1:
        sys.exit(f"Found several Steam users ({', '.join(ids)}). Pass --user with the right number.")
    cd = os.path.join(ud, ids[0], "config", "cloudstorage")
    if not os.path.isdir(cd):
        sys.exit(f"Missing folder: {cd}")
    return cd


def steam_running():
    names = ("steam.exe", "steamwebhelper.exe")
    try:
        if os.name == "nt":
            out = subprocess.run(["tasklist", "/NH"], capture_output=True, text=True, timeout=20).stdout.lower()
            return [n for n in names if n in out]
        out = subprocess.run(["ps", "-A", "-o", "comm="], capture_output=True, text=True, timeout=20).stdout.lower()
        return [n[:-4] for n in names if n[:-4] in out.split()]
    except Exception:
        return []


# ---------------------------------------------------------------- reading and writing
def read_raw(path):
    with open(path, "rb") as f:
        return f.read()


def dumps(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def load_json_exact(path):
    """Load a Steam file and prove we can write it back byte for byte."""
    raw = read_raw(path)
    data = json.loads(raw.decode("utf-8"))
    if dumps(data) != raw:
        sys.exit(f"{os.path.basename(path)} is formatted differently from what this script expects.\n"
                 "Nothing was changed. Please report this on the project's GitHub page (Issues) and say which Steam version you use.")
    return data


def write_atomic(path, data):
    tmp = path + ".sortdesk.tmp"
    with open(tmp, "wb") as f:
        f.write(dumps(data))
    os.replace(tmp, path)


def current_sa(entry):
    try:
        return json.loads(entry["value"]).get("sa")
    except Exception:
        return None


def paths(cloud):
    return (os.path.join(cloud, f"cloud-storage-namespace-{NS_SORT}.json"),
            os.path.join(cloud, "cloud-storage-namespaces.json"),
            os.path.join(cloud, "cloud-storage-namespace-1.json"))


def top_version(d3):
    """Highest entry version in a namespace file (0 when it has no entries)."""
    return max([int(e["version"]) for k, e in d3 if isinstance(e, dict) and "version" in e] or [0])


NOSORT_MSG = ("Steam has not created its sort-name storage for this account yet, so there is nothing to write into.\n\n"
              "In Steam, open any game's Properties > Customization and type a Custom Sort Name once. "
              "Then close Steam completely and try again.")
BACKUPS = "sortdesk_backups"
FIRST_BACKUP = "first_backup"          # the oldest backup; kept for good (the others are pruned to the newest few)


def sort_storage_ready(cloud):
    """True when Steam's sort-name file and its version counter both exist (Steam creates them, we never invent them)."""
    p3, pns, _ = paths(cloud)
    try:
        return os.path.isfile(p3) and ns_version(json.loads(read_raw(pns).decode("utf-8")), NS_SORT) is not None
    except (OSError, ValueError, TypeError, IndexError):
        return False


def make_backup(cloud, files):
    """Copy the given Steam files into a new timestamped backup folder (and into first_backup the very first time)."""
    base_dir = os.path.join(cloud, BACKUPS)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    bdir = os.path.join(base_dir, stamp)
    n = 1
    while os.path.exists(bdir):
        n += 1
        bdir = os.path.join(base_dir, f"{stamp}_{n}")
    os.makedirs(bdir)
    for f in files:
        shutil.copy2(f, bdir)
    first = os.path.join(base_dir, FIRST_BACKUP)
    if not os.path.exists(first):
        try:
            os.makedirs(first)
            for f in files:
                shutil.copy2(f, first)
        except OSError:
            pass
    return bdir


def ns_version(namespaces, ns):
    for item in namespaces:
        if item[0] == ns:
            return int(item[1])
    return None


# ---------------------------------------------------------------- commands
def cmd_check(a):
    steam = find_steam(a.steam)
    cloud = find_cloud_dir(steam, a.user)
    p3, pns, p1 = paths(cloud)
    print("Steam folder :", steam)
    print("Cloud folder :", cloud)
    run = steam_running()
    print("Steam running:", ("YES (" + ", ".join(run) + ") - close it before applying") if run else "no")
    for p in (p3, pns, p1):
        print(("found   " if os.path.isfile(p) else "MISSING ") + os.path.basename(p))
    if not (os.path.isfile(p3) and os.path.isfile(pns)):
        sys.exit(1)
    d3 = load_json_exact(p3)
    nsv = json.loads(read_raw(pns).decode("utf-8"))
    live = [e for k, e in d3 if "value" in e]
    top = top_version(d3)
    print(f"Sort names   : {len(live)} (highest entry version {top})")
    print("Namespace versions:", nsv)
    if ns_version(nsv, NS_SORT) != top:
        print("WARNING: namespace 3 version does not match the highest entry version.")
    odd = [(k, current_sa(e)) for k, e in d3 if "value" in e and not SA_RE.match(str(current_sa(e)))]
    if odd:
        print("Entries that are not 3 digits:", odd[:10])
    print("Both files can be written back exactly as they are. OK")


def read_changes(a):
    if a.file:
        text = open(a.file, encoding="utf-8-sig").read()
    elif a.clipboard:
        try:
            import tkinter
            r = tkinter.Tk()
            r.withdraw()
            text = r.clipboard_get()
            r.destroy()
        except Exception as e:
            sys.exit(f"Could not read the clipboard ({e}). Save the text as changes.json and use --file changes.json")
    else:
        sys.exit("Give --clipboard or --file changes.json")
    try:
        doc = json.loads(text)
        items = doc["changes"]
    except Exception:
        sys.exit("That text is not a Library Sorter changes file.")
    out = []
    for c in items:
        try:
            appid = int(c["appid"])
            sa = str(c["sa"])
        except Exception:
            sys.exit(f"Bad entry: {c}")
        if not SA_RE.match(sa):
            sys.exit(f"Sort name must be exactly 3 digits: {c}")
        out.append({"appid": appid, "sa": sa, "name": c.get("name", str(appid))})
    seen = {}
    for c in out:
        if c["appid"] in seen and seen[c["appid"]] != c["sa"]:
            sys.exit(f"App {c['appid']} appears twice with different numbers.")
        seen[c["appid"]] = c["sa"]
    return out


KEEP = 5


def prune(folder, pattern, keep=KEEP):
    """Delete all but the newest `keep` items in folder whose names match pattern (only our own timestamped ones)."""
    try:
        items = sorted(n for n in os.listdir(folder) if re.fullmatch(pattern, n))
        for n in items[:-keep]:
            p = os.path.join(folder, n)
            shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
    except Exception:
        pass


def cmd_apply(a):
    steam = find_steam(a.steam)
    cloud = find_cloud_dir(steam, a.user)
    p3, pns, _ = paths(cloud)
    if not (os.path.isfile(p3) and os.path.isfile(pns)):
        sys.exit(NOSORT_MSG)
    d3 = load_json_exact(p3)
    nsv = json.loads(read_raw(pns).decode("utf-8"))
    if dumps(nsv) != read_raw(pns):
        sys.exit("cloud-storage-namespaces.json is formatted unexpectedly. Nothing changed.")
    counter = ns_version(nsv, NS_SORT)
    top = top_version(d3)
    if counter is None:
        sys.exit(NOSORT_MSG)
    # Steam resets its counter to the last version it synced with its cloud, while it keeps entries we wrote
    # with higher versions. New versions only need to be higher than everything already present.
    base = max(counter, top)

    changes = read_changes(a)
    index = {k: i for i, (k, e) in enumerate(d3)}
    plan = []
    for c in changes:
        k = str(c["appid"])
        old = current_sa(d3[index[k]][1]) if k in index and "value" in d3[index[k]][1] else None
        if old == c["sa"]:
            continue
        plan.append((c, old))
    if a.limit:
        plan = plan[: a.limit]

    print(f"{len(changes)} games in the file, {len(plan)} need a new sort name.")
    for c, old in plan[:60]:
        print(f"  {c['appid']:>9}  {str(old or '-'):>6} -> {c['sa']}  {c['name']}")
    if len(plan) > 60:
        print(f"  ... and {len(plan) - 60} more")
    if not plan:
        print("Nothing to do.")
        return 0
    if not a.yes:
        print("\nDRY RUN: nothing was written. Add --yes to apply (close Steam first).")
        return len(plan)
    run = steam_running()
    if run:
        sys.exit("Steam is running (" + ", ".join(run) + "). Close it completely, then run again.")

    bdir = make_backup(cloud, (p3, pns))
    print("Backup saved to", bdir)

    now = int(time.time())
    version = base
    for c, old in plan:
        version += 1
        k = str(c["appid"])
        entry = {"key": k, "timestamp": now, "value": json.dumps({"sa": c["sa"]}, separators=(",", ":")),
                 "version": str(version)}
        if k in index:
            d3[index[k]] = [k, entry]
        else:
            d3.append([k, entry])
            index[k] = len(d3) - 1
    for item in nsv:
        if item[0] == NS_SORT:
            item[1] = str(version)
    write_atomic(p3, d3)
    write_atomic(pns, nsv)

    # verify what was written
    chk = load_json_exact(p3)
    ci = {k: e for k, e in chk}
    bad = [c for c, _ in plan if current_sa(ci[str(c["appid"])]) != c["sa"]]
    if bad:
        sys.exit(f"Verification failed for {len(bad)} games. Restore with: restore \"{bdir}\"")
    print(f"Done. {len(plan)} sort names written (versions {base + 1} to {version}).")
    print("Start Steam, open a changed game's Properties > Customization and check the number.")
    print(f"To undo: python {os.path.basename(sys.argv[0])} restore \"{bdir}\"")
    prune(os.path.join(cloud, BACKUPS), r"\d{8}_\d{6}")
    return len(plan)


def cmd_restore(a):
    steam = find_steam(a.steam)
    cloud = find_cloud_dir(steam, a.user)
    run = steam_running()
    if run:
        sys.exit("Steam is running. Close it completely first.")
    src = a.backup
    for name in (f"cloud-storage-namespace-{NS_SORT}.json", "cloud-storage-namespaces.json"):
        f = os.path.join(src, name)
        if not os.path.isfile(f):
            sys.exit(f"Backup is missing {name}")
    for name in (f"cloud-storage-namespace-{NS_SORT}.json", "cloud-storage-namespaces.json"):
        shutil.copy2(os.path.join(src, name), os.path.join(cloud, name))
    print("Backup restored. Start Steam.")


def _values(d3):
    return {str(k): e["value"] for k, e in d3 if isinstance(e, dict) and "value" in e}


def plan_revert(cloud, bdir):
    """What reverting to a backup would change: [(app id, value now, value in the backup)]; None means 'no sort name'."""
    p3, pns, _ = paths(cloud)
    b3 = os.path.join(bdir, f"cloud-storage-namespace-{NS_SORT}.json")
    if not os.path.isfile(b3):
        sys.exit("That folder is not one of this program's backups (cloud-storage-namespace-3.json is missing).")
    if not (os.path.isfile(p3) and os.path.isfile(os.path.join(cloud, "cloud-storage-namespaces.json"))):
        sys.exit(NOSORT_MSG)
    try:
        back = _values(json.loads(read_raw(b3).decode("utf-8")))
    except (ValueError, TypeError):
        sys.exit("That backup file could not be read.")
    cur = _values(load_json_exact(p3))
    return [(k, cur.get(k), back.get(k)) for k in sorted(set(cur) | set(back), key=lambda x: (len(x), x))
            if cur.get(k) != back.get(k)]


def revert_to_backup(cloud, bdir):
    """Write a backup's sort names back as NEW changes (higher versions, like Apply does). A plain file copy can be
    overwritten when Steam syncs with its cloud; new changes are not. Makes a backup of the current state first.
    Returns (changed, removed, folder of the new backup)."""
    plan = plan_revert(cloud, bdir)
    if not plan:
        return 0, 0, None
    run = steam_running()
    if run:
        sys.exit("Steam is running (" + ", ".join(run) + "). Close it completely first.")
    p3, pns, _ = paths(cloud)
    d3 = load_json_exact(p3)
    nsv = json.loads(read_raw(pns).decode("utf-8"))
    if dumps(nsv) != read_raw(pns):
        sys.exit("cloud-storage-namespaces.json is formatted unexpectedly. Nothing changed.")
    counter = ns_version(nsv, NS_SORT)
    if counter is None:
        sys.exit(NOSORT_MSG)
    undo_dir = make_backup(cloud, (p3, pns))
    index = {k: i for i, (k, e) in enumerate(d3)}
    shape = next((e for k, e in d3 if isinstance(e, dict) and "value" not in e and "is_deleted" in e), None)
    now = int(time.time())
    version = max(counter, top_version(d3))
    for k, old, new in plan:
        version += 1
        if new is not None:
            entry = {"key": k, "timestamp": now, "value": new, "version": str(version)}
        else:                                           # it had no sort name then: write a deletion, shaped like Steam's own
            entry = dict(shape) if shape else {"key": k, "timestamp": now, "is_deleted": True, "version": str(version)}
            entry.update({"key": k, "timestamp": now, "version": str(version)})
        if k in index:
            d3[index[k]] = [k, entry]
        else:
            d3.append([k, entry])
            index[k] = len(d3) - 1
    for item in nsv:
        if item[0] == NS_SORT:
            item[1] = str(version)
    write_atomic(p3, d3)
    write_atomic(pns, nsv)
    after = _values(load_json_exact(p3))
    bad = [k for k, old, new in plan if after.get(k) != new]
    if bad:
        sys.exit(f"Verification failed for {len(bad)} games. Restore the files from {undo_dir}")
    return len(plan), sum(1 for _, _, n in plan if n is None), undo_dir


def wipe_data_dir():
    """Delete what this program saved in its data folder (settings incl. API key, caches, drafts). Steam's files and the
    backups in Steam's folder are not touched. Only known file names are removed. Returns how many items went."""
    n = 0
    for name in MIGRATE_FILES + ("sorter_bundle.json", "error.log", "error.log.old"):
        for f in (os.path.join(DATA, name), os.path.join(DATA, name + ".tmp")):
            try:
                os.remove(f)
                n += 1
            except OSError:
                pass
    applied = os.path.join(DATA, "applied")
    if os.path.isdir(applied):
        shutil.rmtree(applied, ignore_errors=True)
        n += 1
    try:                                                # keep the marker: old copies next to the script must not come back
        with open(os.path.join(DATA, ".migrated"), "w", encoding="utf-8") as f:
            f.write("data was deleted on purpose\n")
    except OSError:
        pass
    return n


def collection_ids(d1):
    ids = []
    for k, e in d1:
        if str(k).startswith("user-collections.") and isinstance(e, dict) and "value" in e:
            try:
                ids += [int(x) for x in (json.loads(e["value"]).get("added") or [])]
            except (ValueError, TypeError, AttributeError):
                continue
    return sorted(set(ids))


# ---------------------------------------------------------------- Steam's own client data (read only)
def _cstr(b, i):
    j = b.index(b"\0", i)
    return b[i:j].decode("utf-8", "replace"), j + 1


def _read_kv(b, i, keyf):
    """Steam's binary KeyValues: returns (dict, next offset)."""
    d = {}
    while True:
        t = b[i]
        i += 1
        if t == 8:
            return d, i
        k, i = keyf(b, i)
        if t == 0:
            v, i = _read_kv(b, i, keyf)
        elif t == 1:
            v, i = _cstr(b, i)
        elif t in (2, 4, 6):
            v = struct.unpack_from("<I" if t != 2 else "<i", b, i)[0]
            i += 4
        elif t == 3:
            v = struct.unpack_from("<f", b, i)[0]
            i += 4
        elif t == 5:
            j = i
            while b[j:j + 2] != b"\0\0":
                j += 2
            v = b[i:j].decode("utf-16le", "replace")
            i = j + 2
        elif t in (7, 10):
            v = struct.unpack_from("<Q" if t == 7 else "<q", b, i)[0]
            i += 8
        else:
            raise ValueError(f"unknown KeyValues type {t}")
        d[k] = v


def read_packageinfo_owned(path):
    """App IDs that belong to the packages (licenses) Steam keeps for this account."""
    b = open(path, "rb").read()
    magic = struct.unpack_from("<I", b, 0)[0]
    if (magic >> 8) != 0x065655:
        raise ValueError("unknown packageinfo format")
    i, owned = 8, set()
    while True:
        pid = struct.unpack_from("<I", b, i)[0]
        i += 4
        if pid == 0xFFFFFFFF:
            break
        i += 24 + (8 if (magic & 0xFF) >= 40 else 0)
        d, i = _read_kv(b, i, _cstr)
        for v in d.values():
            if isinstance(v, dict):
                for a in (v.get("appids") or {}).values():
                    owned.add(str(int(a)))
    return owned


APPMETA = {}  # filled by read_appinfo_names: {app id: {"rel": release date (unix), "store": has a store page}}


def quarter_label(ts):
    """Unix time -> 'Q3 2018' (the quarter of the year it was released in)."""
    if not ts:
        return ""
    try:
        d = datetime.datetime.fromtimestamp(int(ts), datetime.timezone.utc)
    except (OverflowError, OSError, ValueError, TypeError):
        return ""
    return f"Q{(d.month - 1) // 3 + 1} {d.year}"


def read_appinfo_names(path):
    """({app id: English name}, {app id: type}) for every app Steam has cached details for.
    Also fills APPMETA with each app's release date and whether it has a store page."""
    APPMETA.clear()
    b = open(path, "rb").read()
    magic = struct.unpack_from("<I", b, 0)[0]
    if (magic >> 8) != 0x075644:
        raise ValueError("unknown appinfo format")
    if (magic & 0xFF) >= 0x29:
        stoff = struct.unpack_from("<q", b, 8)[0]
        cnt = struct.unpack_from("<I", b, stoff)[0]
        i, strs = stoff + 4, []
        for _ in range(cnt):
            sv, i = _cstr(b, i)
            strs.append(sv)
        keyf = lambda bb, ii: (strs[struct.unpack_from("<I", bb, ii)[0]], ii + 4)
        i = 16
    else:
        keyf = _cstr
        i = 8
    names, types = {}, {}
    while True:
        appid, size = struct.unpack_from("<II", b, i)
        i += 8
        if appid == 0:
            break
        end = i + size
        try:
            d, _ = _read_kv(b, i + 60, keyf)
            d = d.get("appinfo", d)
            com = d.get("common") or {}
            nm = (com.get("name_localized") or {}).get("english") or com.get("name")
            if nm:
                names[str(appid)] = str(nm).strip()
            if com.get("type"):
                types[str(appid)] = str(com["type"]).lower()
            rel = com.get("original_release_date") or com.get("steam_release_date")
            try:
                rel = int(rel) if rel else 0
            except (TypeError, ValueError):
                rel = 0
            APPMETA[str(appid)] = {"rel": rel,
                                   "dk": {k: str(v)[:40] for k, v in com.items() if "date" in k or "release" in k},
                                   "store": any(k in com for k in ("store_asset_mtime", "review_score", "steam_release_date"))}
        except Exception:
            pass
        i = end
    return names, types


def load_steam_local(steam):
    """(owned ids, names, types, date) from the Steam client's own cache, or None if it cannot be read."""
    try:
        pi = os.path.join(steam, "appcache", "packageinfo.vdf")
        ai = os.path.join(steam, "appcache", "appinfo.vdf")
        owned = read_packageinfo_owned(pi)
        names, types = read_appinfo_names(ai)
        if not owned:
            return None
        return owned, names, types, os.path.getmtime(pi)
    except Exception:
        return None


def load_owned_ids(path):
    """Every app ID the Steam API says you own (names or not)."""
    try:
        lib = json.load(open(path, encoding="utf-8-sig"))
        lib = lib.get("response", lib)
        return {str(int(g["appid"])) for g in lib.get("games", [])}
    except Exception:
        return set()


SHOWNPATH = os.path.join(DATA, "shown_games.json")


def load_idset(path):
    try:
        return {str(x) for x in json.load(open(path, encoding="utf-8-sig"))}
    except Exception:
        return set()


def save_idset(path, ids):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(sorted(ids, key=int), f)


def load_library(path):
    lib = json.load(open(path, encoding="utf-8-sig"))
    lib = lib.get("response", lib)
    return [{"appid": int(g["appid"]), "name": g["name"].strip()} for g in lib.get("games", []) if g.get("name")]


def load_cache(path):
    if path and os.path.isfile(path):
        try:
            c = json.load(open(path, encoding="utf-8-sig"))
            if isinstance(c, dict):
                return {str(k): str(v) for k, v in c.items()}
        except Exception:
            pass
    return {}


def save_cache(path, cache):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=1)


def lookup_names(todo, cache, cache_path):
    """Ask Steam's store for each app name. Names not found are remembered as "" so they are not retried."""
    for n, appid in enumerate(todo, 1):
        url = "https://store.steampowered.com/api/appdetails?" + urllib.parse.urlencode(
            {"appids": appid, "filters": "basic", "l": "english"})
        name = None
        answered = False
        for attempt in range(3):
            try:
                with urllib.request.urlopen(url, timeout=20) as r:
                    j = json.load(r)
                answered = True
                node = j.get(str(appid), {})
                if node.get("success"):
                    name = node["data"]["name"]
                break
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    time.sleep(30)
                    continue
                break
            except Exception:
                time.sleep(3)
        if answered:
            cache[str(appid)] = name or ""
        print(f"[{n}/{len(todo)}] {appid}: {name or 'not found'}")
        if n % 10 == 0:
            save_cache(cache_path, cache)
        time.sleep(1.3)
    save_cache(cache_path, cache)


def load_reviews(path):
    """{app id: {"pos": positive reviews, "tot": all reviews, "t": when it was fetched}}"""
    try:
        d = json.load(open(path, encoding="utf-8-sig"))
        if isinstance(d, dict):
            return {str(k): v for k, v in d.items() if isinstance(v, dict) and "pos" in v and "tot" in v}
    except Exception:
        pass
    return {}


def save_reviews(path, rev):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rev, f, separators=(",", ":"))
    os.replace(tmp, path)


REVIEW_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                                "Chrome/124.0 Safari/537.36", "Accept": "application/json"}


REVIEW_PP = [0]  # index of the request form that worked last time (tried first)
# Steam switched off the old store address (store.steampowered.com/appreviews) on Oct 22, 2026.
# The replacement is a Web API method that takes its parameters as one JSON blob and needs no key.
REVIEW_API = "https://api.steampowered.com/IUserReviewsService/GetAppReviews/v1/?"
REVIEW_FORMS = (
    {"languages": ["all"], "purchase_type": 1, "num_per_page": 1},        # all languages, every purchase type
    {"languages": ["all"], "purchase_type": "all", "num_per_page": 1},    # same, if numbers are refused
    {"languages": ["all"], "num_per_page": 1},                            # plainest form
)


def fetch_review_summary(appid):
    """All reviews (every language, every purchase type) from Steam's public review method.
    Returns ({"pos", "tot"}, "") on success, or (None, reason) when Steam did not give a usable answer.
    A game with no reviews gives zeros. The reason says what actually came back."""
    reason = ""
    order = [REVIEW_PP[0]] + [k for k in range(len(REVIEW_FORMS)) if k != REVIEW_PP[0]]
    for k in order:
        url = REVIEW_API + urllib.parse.urlencode({"input_json": json.dumps({"appid": int(appid), **REVIEW_FORMS[k]})})
        req = urllib.request.Request(url, headers=REVIEW_HEADERS)
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    raw = r.read()
                    status = getattr(r, "status", 200)
                    ctype = (r.headers.get("Content-Type", "") if getattr(r, "headers", None) else "")
                    final = r.geturl() if hasattr(r, "geturl") else ""
            except urllib.error.HTTPError as e:
                try:
                    body = e.read().decode("utf-8", "replace")[:150].replace("\n", " ")
                except Exception:
                    body = ""
                reason = f"HTTP {e.code} {body}".strip()
                if e.code == 429 and attempt < 2:
                    time.sleep(30)
                    continue
                break
            except Exception as e:
                reason = f"{type(e).__name__}: {e}"[:200]
                time.sleep(3)
                continue
            if raw[:2] == b"\x1f\x8b":
                import gzip
                raw = gzip.decompress(raw)
            text = raw.decode("utf-8-sig", "replace")
            try:
                j = json.loads(text)
            except ValueError:
                moved = f", ended at {final[:80]}" if final and "IUserReviewsService" not in final else ""
                reason = f"not JSON (HTTP {status}, {ctype or 'no type'}, {len(raw)} bytes{moved}, starts {text[:70]!r})"
                break
            if isinstance(j, dict) and isinstance(j.get("response"), dict):
                j = j["response"]
            qs = j.get("query_summary") if isinstance(j, dict) else None
            if isinstance(qs, dict) and "total_positive" in qs:
                pos, neg = int(qs.get("total_positive", 0)), int(qs.get("total_negative", 0))
                REVIEW_PP[0] = k
                return {"pos": pos, "tot": pos + neg}, ""
            reason = "unexpected answer: " + json.dumps(j)[:200]
            break
        if reason.startswith("HTTP 429"):
            break
    return None, reason


_MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}


def parse_store_date(text):
    """'Nov 11, 2014' / '11 Nov, 2014' / 'November 2014' -> unix time (UTC), or 0 if it is not a real date."""
    t = str(text or "").lower()
    ym = re.search(r"\b(19|20)\d\d\b", t)
    mm = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", t)
    if not ym or not mm:
        return 0
    dm = re.search(r"\b(\d{1,2})\b(?!\s*\d{2}\b)", t.replace(ym.group(0), " "))
    day = int(dm.group(1)) if dm and 1 <= int(dm.group(1)) <= 31 else 1
    try:
        return int(datetime.datetime(int(ym.group(0)), _MONTHS[mm.group(1)], day, tzinfo=datetime.timezone.utc).timestamp())
    except ValueError:
        return 0


def fetch_release_date(appid):
    """Release date from the store page data. Returns (unix time, "") ; (0, "") when the store has no usable date
    (coming soon, only a year, no page); (None, reason) when Steam did not answer (try again later)."""
    url = ("https://store.steampowered.com/api/appdetails?" +
           urllib.parse.urlencode({"appids": str(appid), "filters": "release_date", "l": "english", "cc": "us"}))
    req = urllib.request.Request(url, headers=REVIEW_HEADERS)
    reason = ""
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            reason = f"HTTP {e.code}"
            if e.code == 429 and attempt < 1:
                time.sleep(30)
                continue
            return None, reason
        except Exception as e:
            return None, f"{type(e).__name__}: {e}"[:120]
        if raw[:2] == b"\x1f\x8b":
            import gzip
            raw = gzip.decompress(raw)
        try:
            j = json.loads(raw.decode("utf-8-sig", "replace"))
        except ValueError:
            return None, "not JSON (" + raw[:50].decode("utf-8", "replace") + ")"
        e = j.get(str(appid)) if isinstance(j, dict) else None
        if not isinstance(e, dict):
            return None, "unexpected answer"
        if not e.get("success"):
            return 0, ""
        rd = (e.get("data") or {}).get("release_date") or {}
        if rd.get("coming_soon"):
            return 0, ""
        return parse_store_date(rd.get("date")), ""
    return None, reason


REGION = {"cc": "tr", "label": "MENA"}      # the store region whose prices are shown (set from the settings)
REGION_LABELS = {"tr": "MENA"}              # Turkey is in Steam's "MENA - USD" region; other regions need no tag
STORE_REGIONS = [
    ("Argentina", "ar"), ("Australia", "au"), ("Austria", "at"), ("Belgium", "be"), ("Brazil", "br"),
    ("Bulgaria", "bg"), ("Canada", "ca"), ("Chile", "cl"), ("China", "cn"), ("Colombia", "co"),
    ("Costa Rica", "cr"), ("Croatia", "hr"), ("Cyprus", "cy"), ("Czechia", "cz"), ("Denmark", "dk"),
    ("Egypt", "eg"), ("Estonia", "ee"), ("Finland", "fi"), ("France", "fr"), ("Germany", "de"),
    ("Greece", "gr"), ("Hong Kong", "hk"), ("Hungary", "hu"), ("Iceland", "is"), ("India", "in"),
    ("Indonesia", "id"), ("Ireland", "ie"), ("Israel", "il"), ("Italy", "it"), ("Japan", "jp"),
    ("Kazakhstan", "kz"), ("Kuwait", "kw"), ("Latvia", "lv"), ("Lithuania", "lt"), ("Luxembourg", "lu"),
    ("Malaysia", "my"), ("Mexico", "mx"), ("Netherlands", "nl"), ("New Zealand", "nz"), ("Norway", "no"),
    ("Pakistan", "pk"), ("Peru", "pe"), ("Philippines", "ph"), ("Poland", "pl"), ("Portugal", "pt"),
    ("Qatar", "qa"), ("Romania", "ro"), ("Russia", "ru"), ("Saudi Arabia", "sa"), ("Serbia", "rs"),
    ("Singapore", "sg"), ("Slovakia", "sk"), ("Slovenia", "si"), ("South Africa", "za"), ("South Korea", "kr"),
    ("Spain", "es"), ("Sweden", "se"), ("Switzerland", "ch"), ("Taiwan", "tw"), ("Thailand", "th"),
    ("Turkey", "tr"), ("Ukraine", "ua"), ("United Arab Emirates", "ae"), ("United Kingdom", "gb"),
    ("United States", "us"), ("Uruguay", "uy"), ("Vietnam", "vn")]


def set_region(cc):
    """Choose the store region prices are fetched for (a two-letter country code such as 'de')."""
    cc = str(cc or "tr").strip().lower()
    REGION["cc"] = cc
    REGION["label"] = REGION_LABELS.get(cc, "")


def guess_region():
    """Two-letter store region guessed from Windows' region setting; 'us' when it cannot be told."""
    name = ""
    try:
        if os.name == "nt":
            import ctypes
            buf = ctypes.create_unicode_buffer(85)
            if ctypes.windll.kernel32.GetUserDefaultLocaleName(buf, 85):
                name = buf.value
        if not name:
            import locale
            name = locale.getlocale()[0] or ""
    except Exception:
        pass
    found = re.findall(r"[-_]([A-Za-z]{2})(?![A-Za-z])", name)
    return found[-1].lower() if found else "us"


PRICE_STALE = 30 * 86400  # fetch a game's price again after 30 days


def _appdetails(ids, filters):
    """One call to the store's appdetails. Returns ({appid: entry}, "") or (None, reason)."""
    url = ("https://store.steampowered.com/api/appdetails?" +
           urllib.parse.urlencode({"appids": ",".join(str(i) for i in ids), "filters": filters, "l": "english", "cc": REGION["cc"]}))
    req = urllib.request.Request(url, headers=REVIEW_HEADERS)
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 1:
                time.sleep(30)
                continue
            return None, f"HTTP {e.code}"
        except Exception as e:
            return None, f"{type(e).__name__}: {e}"[:120]
        if raw[:2] == b"\x1f\x8b":
            import gzip
            raw = gzip.decompress(raw)
        try:
            j = json.loads(raw.decode("utf-8-sig", "replace"))
        except ValueError:
            return None, "not JSON"
        if not isinstance(j, dict):
            return None, "unexpected answer"
        return j, ""
    return None, "HTTP 429"


def fetch_prices(ids):
    """Prices for up to ~40 apps at once. Returns ({appid: entry}, "") where entry is
    {"c": price now in cents, "o": price before discount, "d": discount %, "cur": currency}, {"free": 1} or {"na": 1}
    (the store has no price for it in this region); or (None, reason) when Steam did not answer."""
    j, why = _appdetails(ids, "price_overview")
    if j is None:
        return None, why
    out = {}
    for i in ids:
        e = j.get(str(i))
        if not isinstance(e, dict):
            continue
        d = e.get("data") if e.get("success") else None
        po = d.get("price_overview") if isinstance(d, dict) else None
        if isinstance(po, dict) and "final" in po:
            ent = {"c": int(po["final"]), "o": int(po.get("initial", po["final"])),
                   "d": int(po.get("discount_percent", 0)), "cur": str(po.get("currency", "USD"))}
            fmt = po.get("initial_formatted") if ent["d"] else po.get("final_formatted")
            if isinstance(fmt, str) and fmt.strip():
                ent["f"] = fmt.strip()           # the full price as Steam writes it in this region
            out[str(i)] = ent
        elif not e.get("success"):
            out[str(i)] = {"na": 1}
        else:
            out[str(i)] = {"check": 1}       # no price given: free, or not sold here (asked one by one below)
    return out, ""


def fetch_is_free(appid):
    """(True/False, "") from the store page data, or (None, reason)."""
    j, why = _appdetails([appid], "basic")
    if j is None:
        return None, why
    e = j.get(str(appid))
    d = e.get("data") if isinstance(e, dict) and e.get("success") else None
    return bool(isinstance(d, dict) and d.get("is_free")), ""


def money(cents, cur):
    v = cents / 100
    return f"${v:,.2f}" if cur == "USD" else f"{v:,.2f} {cur}"


def load_prices(path):
    try:
        d = json.load(open(path, encoding="utf-8-sig"))
        if isinstance(d, dict):
            return {str(k): v for k, v in d.items() if isinstance(v, dict)}
    except Exception:
        pass
    return {}


def load_dates(path):
    try:
        d = json.load(open(path, encoding="utf-8-sig"))
        if isinstance(d, dict):
            out = {}
            for k, v in d.items():
                if isinstance(v, dict):
                    out[str(k)] = {"d": int(v.get("d", 0)), "t": int(v.get("t", 0))}
                else:                                  # older file: just the date; t=0 means "check again"
                    out[str(k)] = {"d": int(v), "t": 0}
            return out
    except Exception:
        pass
    return {}


def load_nostore(path):
    """{app id: why} for games Steam says have no store page (found out when their review fetch failed that way)."""
    try:
        d = json.load(open(path, encoding="utf-8-sig"))
        if isinstance(d, dict):
            return {str(k): str(v) for k, v in d.items()}
    except Exception:
        pass
    return {}


def no_store_reason(reason):
    """True when Steam's failure means the app has nothing to review (not a rate limit or a network problem)."""
    return reason.startswith(("HTTP 400", "HTTP 404", "unexpected answer"))


def short_count(n):
    if n < 1000:
        return str(n)
    if n < 10000:
        return f"{n / 1000:.1f}K"
    if n < 1000000:
        return f"{n // 1000}K"
    return f"{n / 1000000:.1f}M"


def review_line(name, r):
    if not r["tot"]:
        return f"{name}  ·  no reviews on Steam yet"
    return (f"{name}  ·  {r['pos']:,} positive reviews  ·  {round(100 * r['pos'] / r['tot'])}% of {r['tot']:,}")


def pending_names(ids, library, cache, retry):
    known = {g["appid"] for g in library}
    return [i for i in ids if i not in known and (retry or str(i) not in cache)]


def cmd_names(a):
    steam = find_steam(a.steam)
    cloud = find_cloud_dir(steam, a.user)
    _, _, p1 = paths(cloud)
    ids = collection_ids(json.loads(read_raw(p1).decode("utf-8")))
    lp = a.library or os.path.join(DATA, "library.json")
    library = load_library(lp) if os.path.isfile(lp) else []
    cache = load_cache(a.out)
    todo = pending_names(ids, library, cache, a.retry)
    print(f"{len(ids)} games in your collections, {len(todo)} need a name lookup.")
    lookup_names(todo, cache, a.out)
    found = sum(1 for v in cache.values() if v)
    print(f"\nSaved to {a.out}: {found} names found, {len(cache) - found} not found on the store.")


def cmd_bundle(a):
    """Read-only: gather everything the page needs into one file."""
    steam = find_steam(a.steam)
    cloud = find_cloud_dir(steam, a.user)
    p3, _, p1 = paths(cloud)
    d1 = json.loads(read_raw(p1).decode("utf-8"))
    d3 = json.loads(read_raw(p3).decode("utf-8"))
    cfg = load_config()
    libpath = a.library or os.path.join(DATA, "library.json")
    if not a.library and not a.no_fetch and cfg.get("apikey"):
        try:
            resp = fetch_library(cfg, libpath)
            print(f"Pulled your library from Steam: {len(resp['games'])} games.")
        except SystemExit as e:
            print("Library pull failed:", e)
            print("Falling back to the saved library.json if there is one.")
    library = load_library(libpath) if os.path.isfile(libpath) else []
    if not library:
        print("No library file, so more games will need a name lookup. Run setup to add your API link.")
    cache = load_cache(a.names)
    todo = pending_names(collection_ids(d1), library, cache, a.retry)
    if todo:
        print(f"Looking up {len(todo)} game names on Steam's store (about {int(len(todo) * 1.5) + 1} seconds)...")
        lookup_names(todo, cache, a.names)
    names = {k: v for k, v in cache.items() if v}
    bundle = {"format": "sortdesk-bundle-1", "created": datetime.datetime.now().isoformat(timespec="seconds"),
              "collections": d1, "sortnames": d3, "library": library, "names": names}
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(bundle, f, ensure_ascii=False, separators=(",", ":"))
    print(f"Wrote {a.out}: {len(d1)} collection entries, {len(d3)} sort names, "
          f"{len(library)} library games, {len(names)} looked-up names.")
    print("Open Library Sorter for Steam and load this one file under Steam files.")


# ---------------------------------------------------------------- desktop app
PENDING = os.path.join(DATA, "pending_changes.json")
LIBPATH = os.path.join(DATA, "library.json")
NAMESPATH = os.path.join(DATA, "names.json")
REVIEWSPATH = os.path.join(DATA, "reviews.json")
NOSTOREPATH = os.path.join(DATA, "no_store_page.json")
DATESPATH = os.path.join(DATA, "release_dates.json")
PRICESPATH = os.path.join(DATA, "prices.json")
REVIEW_STALE = 30 * 86400  # refetch a game's review count after 30 days
HIDDENPATH = os.path.join(DATA, "hidden_games.json")
CUSTOMPATH = os.path.join(DATA, "custom_names.json")


def load_custom():
    c = load_cache(CUSTOMPATH)
    return {k: v for k, v in c.items() if v}


def save_custom(c):
    save_cache(CUSTOMPATH, c)


def load_hidden():
    """{app id: was it in the library when hidden}. Older files (a plain list) count as 'was in the library'."""
    try:
        d = json.load(open(HIDDENPATH, encoding="utf-8-sig"))
        if isinstance(d, dict):
            return {str(k): bool(v) for k, v in d.items()}
        return {str(x): True for x in d}
    except Exception:
        return {}


def save_hidden(d):
    with open(HIDDENPATH, "w", encoding="utf-8") as f:
        json.dump({k: bool(v) for k, v in sorted(d.items(), key=lambda kv: int(kv[0]))}, f)


def build_model(d1, d3, library, names, pending, hidden=()):
    """Categories from Steam's collections, each game ordered by its (pending or current) sort name."""
    byid = {str(g["appid"]): g["name"] for g in library}
    byid.update({str(k): v for k, v in names.items() if v})
    sa = {}
    for k, e in d3:
        if isinstance(e, dict) and "value" in e:
            v = current_sa(e)
            if isinstance(v, str):
                sa[str(k)] = v
    cats = []
    for k, e in d1:
        if not str(k).startswith("user-collections.") or not isinstance(e, dict) or "value" not in e:
            continue
        try:
            v = json.loads(e["value"])
        except ValueError:
            continue
        if not isinstance(v, dict):
            continue
        added = [i for i in dict.fromkeys(str(x) for x in (v.get("added") or [])) if i.isdigit() and i not in hidden]
        if not added or not isinstance(v.get("name"), str):
            continue
        games = []
        for i in added:
            games.append({"id": i, "name": byid.get(i, f"App {i}"), "applied": sa.get(i),
                          "w": pending.get(i) or sa.get(i)})

        def key(g):
            w = g["w"]
            num = bool(w) and w.isdigit()
            return (0 if num else 1, w if num else "", g["name"].lower())
        games.sort(key=key)
        cats.append({"name": v["name"], "games": games})
    cats.sort(key=lambda c: c["name"].lower())
    return cats


def model_changes(cats):
    out = []
    for c in cats:
        if len(c["games"]) > 999:
            raise ValueError(f"{c['name']} has more than 999 games; 3 digit numbers are not enough.")
        for i, g in enumerate(c["games"]):
            n = f"{i + 1:03d}"
            if g["applied"] != n:
                out.append({"appid": int(g["id"]), "name": g["name"], "sa": n, "category": c["name"], "was": g["applied"]})
    return out


def read_pending():
    try:
        doc = json.load(open(PENDING, encoding="utf-8-sig"))
        return {str(c["appid"]): str(c["sa"]) for c in doc.get("changes", [])}
    except Exception:
        return {}


def write_pending(cats):
    changes = model_changes(cats)
    if not changes:
        if os.path.isfile(PENDING):
            os.remove(PENDING)
        return 0
    doc = {"format": "sortdesk-changes-1", "created": datetime.datetime.now().isoformat(timespec="seconds"), "changes": changes}
    tmp = PENDING + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)
    os.replace(tmp, PENDING)
    return len(changes)


def run_apply(cfg, limit=None):
    """Write the saved changes into Steam using the checked, backed-up path. Returns (ok, text)."""
    import contextlib
    import io
    buf = io.StringIO()
    ns = argparse.Namespace(steam=cfg.get("steam"), user=cfg.get("user"), file=PENDING, clipboard=False,
                            limit=limit, yes=True)
    try:
        with contextlib.redirect_stdout(buf):
            cmd_apply(ns)
        return True, buf.getvalue()
    except SystemExit as e:
        return False, (buf.getvalue() + "\n" + str(e.code if e.code not in (None, 0) else "")).strip()
    except Exception as e:
        return False, buf.getvalue() + "\n" + repr(e)


class VList:
    """A dark, smooth, custom-drawn list on a Canvas (rows are drawn by a callback)."""

    def __init__(self, tk, ttk, parent, rowh, draw, colors, draggable=False, scale=1.0):
        self.tk, self.draw, self.c, self.draggable = tk, draw, colors, draggable
        self.H = int(rowh * scale)
        self.n = 0
        self.sel = None
        self.hover = None
        self.drag = None
        self.on_select = self.on_move = self.on_key_move = self.on_context = self.on_double = None
        self.frame = tk.Frame(parent, bg=colors["panel"], highlightthickness=1, highlightbackground=colors["line"])
        self.cv = tk.Canvas(self.frame, bg=colors["panel"], highlightthickness=0, bd=0, takefocus=1,
                            yscrollincrement=max(1, self.H // 3))
        self.sb = ttk.Scrollbar(self.frame, orient="vertical", style="Dark.Vertical.TScrollbar", command=self.cv.yview)
        self.cv.configure(yscrollcommand=self._scrolled)
        self.sb.pack(side="right", fill="y")
        self.cv.pack(side="left", fill="both", expand=True)
        cv = self.cv
        cv.bind("<Configure>", lambda e: self.redraw())
        cv.bind("<Button-1>", self._press)
        cv.bind("<B1-Motion>", self._motion)
        cv.bind("<ButtonRelease-1>", self._release)
        cv.bind("<Motion>", self._hover)
        cv.bind("<Button-3>", self._context)
        cv.bind("<Double-Button-1>", lambda e: self.on_double and self.index_at(e.y) is not None and self.on_double(self.index_at(e.y)))
        cv.bind("<Leave>", lambda e: self._set_hover(None))
        cv.bind("<MouseWheel>", lambda e: cv.yview_scroll(-1 if e.delta > 0 else 1, "units") or cv.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        cv.bind("<Button-4>", lambda e: cv.yview_scroll(-3, "units"))
        cv.bind("<Button-5>", lambda e: cv.yview_scroll(3, "units"))
        cv.bind("<Up>", lambda e: self._key(-1))
        cv.bind("<Down>", lambda e: self._key(1))
        cv.bind("<Home>", lambda e: self.select(0, True))
        cv.bind("<End>", lambda e: self.select(self.n - 1, True))
        cv.bind("<Alt-Up>", lambda e: self.on_key_move and self.on_key_move(-1))
        cv.bind("<Alt-Down>", lambda e: self.on_key_move and self.on_key_move(1))

    # -- geometry
    def _scrolled(self, a, b):
        self.sb.set(a, b)
        self.redraw()

    def set_count(self, n):
        self.n = n
        self.cv.configure(scrollregion=(0, 0, 1, max(n * self.H, 1)))
        if self.sel is not None and self.sel >= n:
            self.sel = n - 1 if n else None
        self.redraw()

    def index_at(self, y):
        i = int(self.cv.canvasy(y) // self.H)
        return max(0, min(self.n - 1, i)) if self.n else None

    def see(self, i):
        if i is None or not self.n:
            return
        top, bot = i * self.H, (i + 1) * self.H
        vh = self.cv.winfo_height()
        y0 = self.cv.canvasy(0)
        total = self.n * self.H
        if top < y0:
            self.cv.yview_moveto(top / total)
        elif bot > y0 + vh:
            self.cv.yview_moveto(max(0, (bot - vh) / total))

    # -- selection
    def select(self, i, see=False, notify=True):
        if i is None or not self.n:
            return
        i = max(0, min(self.n - 1, i))
        self.sel = i
        if see:
            self.see(i)
        self.redraw()
        if notify and self.on_select:
            self.on_select(i)

    def _key(self, d):
        self.select((self.sel if self.sel is not None else (0 if d > 0 else self.n - 1)) + (d if self.sel is not None else 0), True)
        return "break"

    # -- mouse
    def _set_hover(self, i):
        if i != self.hover:
            self.hover = i
            self.redraw()

    def _hover(self, e):
        if self.drag is None:
            self._set_hover(self.index_at(e.y))

    def _context(self, e):
        i = self.index_at(e.y)
        if i is None:
            return
        self.select(i)
        if self.on_context:
            self.on_context(i, e)

    def _press(self, e):
        self.cv.focus_set()
        i = self.index_at(e.y)
        if i is None:
            return
        self.select(i)
        if self.draggable:
            self.drag = {"from": i, "to": i, "y": self.cv.canvasy(e.y), "moved": False, "y0": e.y}

    def _motion(self, e):
        d = self.drag
        if not d:
            return
        if not d["moved"] and abs(e.y - d["y0"]) < 5:
            return
        d["moved"] = True
        h = self.cv.winfo_height()
        if e.y < 18:
            self.cv.yview_scroll(-1, "units")
        elif e.y > h - 18:
            self.cv.yview_scroll(1, "units")
        d["y"] = self.cv.canvasy(e.y)
        d["to"] = max(0, min(self.n - 1, int(d["y"] // self.H)))
        self.redraw()

    def _release(self, e):
        d, self.drag = self.drag, None
        if d and d["moved"] and d["to"] != d["from"] and self.on_move:
            self.sel = d["to"]
            self.on_move(d["from"], d["to"])
        else:
            self.redraw()

    # -- drawing
    def rr(self, x0, y0, x1, y1, r, **kw):
        pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
        return self.cv.create_polygon(pts, smooth=True, **kw)

    def redraw(self):
        cv = self.cv
        cv.delete("all")
        w = cv.winfo_width()
        if w < 5 or not self.n:
            return
        y0 = cv.canvasy(0)
        first = max(0, int(y0 // self.H))
        last = min(self.n - 1, int((y0 + cv.winfo_height()) // self.H))
        dragging = self.drag and self.drag["moved"]
        for i in range(first, last + 1):
            self.draw(self, i, i * self.H, w, {"sel": i == self.sel, "hover": i == self.hover and not dragging,
                                               "ghosted": bool(dragging and i == self.drag["from"])})
        if dragging:
            d = self.drag
            ty = d["to"] * self.H + (self.H if d["to"] > d["from"] else 0)
            cv.create_line(8, ty, w - 8, ty, fill=self.c["acc"], width=2)
            cv.create_oval(4, ty - 3, 10, ty + 3, fill=self.c["acc"], outline="")
            gy = d["y"] - self.H / 2
            self.rr(6, gy + 2, w - 6, gy + self.H - 2, 8, fill=self.c["selbg"], outline=self.c["acc"], width=1)
            self.draw(self, d["from"], gy, w, {"sel": True, "hover": False, "ghosted": False, "ghost": True, "num": d["to"]})


def cmd_app(a):
    import queue
    import tkinter as tk
    import tkinter.font as tkfont
    from tkinter import filedialog, messagebox, simpledialog, ttk

    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    root.title(APP_NAME)
    if os.name == "nt":
        try:
            root.iconbitmap(os.path.join(RES, "icon.ico"))
        except Exception:
            pass
    try:
        SC = max(1.0, root.winfo_fpixels("1i") / 96.0)
    except Exception:
        SC = 1.0

    def sc(x):
        return int(x * SC)
    root.geometry(f"{sc(1120)}x{sc(740)}")
    root.minsize(sc(820), sc(520))

    C = dict(bg="#0D1217", panel="#131A21", panel2="#1A232C", line="#26323D", ink="#E7EDF2", ink2="#8C9DAC",
             muted="#5C6E7E", acc="#38A9D0", accdk="#2A86A8", accink="#04202B", selbg="#183544", hover="#18222B",
             chg="#E3B04B", chgbg="#2A2414", ok="#5CC08A", danger="#E5646A", warnbg="#33280F")
    root.configure(bg=C["bg"])
    fams = set(tkfont.families())

    def pick(*names):
        for n in names:
            if n in fams:
                return n
        return names[-1]
    SANS = pick("IBM Plex Sans", "Segoe UI Variable Text", "Segoe UI", "Helvetica", "DejaVu Sans")
    MONO = pick("IBM Plex Mono", "Cascadia Mono", "Consolas", "DejaVu Sans Mono")
    f_ui = tkfont.Font(family=SANS, size=10)
    f_small = tkfont.Font(family=SANS, size=9)
    f_bold = tkfont.Font(family=SANS, size=10, weight="bold")
    f_title = tkfont.Font(family=SANS, size=17, weight="bold")
    f_mono = tkfont.Font(family=MONO, size=10)
    f_monob = tkfont.Font(family=MONO, size=10, weight="bold")
    f_cap = tkfont.Font(family=SANS, size=8, weight="bold")

    if os.name == "nt":
        try:
            import ctypes
            root.update()
            hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(ctypes.c_int(1)), 4)
        except Exception:
            pass

    st = ttk.Style(root)
    try:
        st.theme_use("clam")
    except Exception:
        pass
    st.layout("Dark.Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
    st.configure("Dark.Vertical.TScrollbar", troughcolor=C["panel"], background=C["line"], bordercolor=C["panel"],
                 lightcolor=C["line"], darkcolor=C["line"], gripcount=0, width=sc(10))
    st.map("Dark.Vertical.TScrollbar", background=[("active", C["muted"]), ("pressed", C["muted"])])

    app_cfg = load_config()
    first_run = not app_cfg.get("steam") or not app_cfg.get("user")
    if first_run:
        root.withdraw()
    set_region(app_cfg.get("price_cc") or "tr")      # a config from before regions existed means Turkey

    S = {"cats": [], "cur": 0, "undo": [], "q": queue.Queue(), "names": {}, "lib": [], "hidden": {}, "custom": {}, "ghosts": set(), "owned": set(), "shown": set(), "local": False, "client_names": {}, "stamp": 0, "rev": {}, "revbusy": False, "revfail": {}, "meta": {}, "nostore": {}, "dates": {}, "prices": {}, "pw": 0, "loaded": False, "storage_ok": True}

    # ---- small widgets
    def fit(text, font, maxw):
        if font.measure(text) <= maxw:
            return text
        while text and font.measure(text + "…") > maxw:
            text = text[:-1]
        return text + "…"

    class Btn(tk.Label):
        def __init__(self, parent, text, cmd, kind="ghost"):
            self.kind, self.cmd, self.enabled = kind, cmd, True
            super().__init__(parent, text=text, font=f_bold if kind == "primary" else f_ui, padx=sc(14), pady=sc(6), cursor="hand2")
            self._paint(False)
            self.bind("<Enter>", lambda e: self._paint(True))
            self.bind("<Leave>", lambda e: self._paint(False))
            self.bind("<Button-1>", lambda e: self.enabled and self.cmd())

        def _paint(self, hot):
            if self.kind == "primary":
                if self.enabled:
                    self.config(bg=C["accdk"] if hot else C["acc"], fg=C["accink"], cursor="hand2")
                else:
                    self.config(bg=C["panel2"], fg=C["muted"], cursor="arrow")
            else:
                self.config(bg=C["line"] if hot else C["panel2"], fg=C["ink"])

        def set(self, text, enabled=True):
            self.enabled = enabled
            self.config(text=text)
            self._paint(False)

    def entry(parent, width, placeholder=""):
        wrap = tk.Frame(parent, bg=C["line"], padx=1, pady=1)
        var = tk.StringVar()
        e = tk.Entry(wrap, textvariable=var, width=width, font=f_ui, relief="flat", bd=0, bg=C["panel2"], fg=C["ink"],
                     insertbackground=C["ink"], highlightthickness=0, disabledforeground=C["muted"])
        e.pack(ipady=sc(5), ipadx=sc(6))
        e.bind("<FocusIn>", lambda ev: wrap.config(bg=C["acc"]))
        e.bind("<FocusOut>", lambda ev: wrap.config(bg=C["line"]))
        return wrap, e, var

    # ---- settings window (first run, and Tools > Settings)
    st.configure("Dark.TCombobox", fieldbackground=C["panel2"], background=C["line"], foreground=C["ink"],
                 arrowcolor=C["ink2"], bordercolor=C["line"], lightcolor=C["line"], darkcolor=C["line"],
                 selectbackground=C["panel2"], selectforeground=C["ink"], padding=sc(4))
    st.map("Dark.TCombobox", fieldbackground=[("readonly", C["panel2"])], foreground=[("readonly", C["ink"])],
           selectbackground=[("readonly", C["panel2"])], selectforeground=[("readonly", C["ink"])])
    root.option_add("*TCombobox*Listbox.background", C["panel2"])
    root.option_add("*TCombobox*Listbox.foreground", C["ink"])
    root.option_add("*TCombobox*Listbox.selectBackground", C["acc"])
    root.option_add("*TCombobox*Listbox.selectForeground", C["accink"])

    def scan_ids(path):
        try:
            return sorted(d for d in os.listdir(os.path.join(path, "userdata")) if d.isdigit() and d != "0")
        except OSError:
            return []

    def settings_dialog(first_run=False):
        """Steam folder, account, price region and the optional API key. Returns True when saved."""
        top = tk.Toplevel(root)
        top.title(APP_NAME + ("  -  setup" if first_run else "  -  settings"))
        top.configure(bg=C["bg"])
        top.resizable(False, False)
        if not first_run:
            top.transient(root)
        result = {"ok": False}
        box = tk.Frame(top, bg=C["bg"])
        box.pack(fill="both", expand=True, padx=sc(22), pady=sc(18))
        wrap_w = sc(540)

        def head(text, hint=None):
            tk.Label(box, text=text, font=f_bold, bg=C["bg"], fg=C["ink"], anchor="w").pack(fill="x", pady=(sc(14), 0))
            if hint:
                tk.Label(box, text=hint, font=f_small, bg=C["bg"], fg=C["ink2"], anchor="w", justify="left",
                         wraplength=wrap_w).pack(fill="x", pady=(0, sc(4)))

        if first_run:
            tk.Label(box, text="Welcome", font=f_title, bg=C["bg"], fg=C["ink"], anchor="w").pack(fill="x")
            tk.Label(box, text="Four quick choices. You can change all of them later in Tools > Settings.",
                     font=f_small, bg=C["bg"], fg=C["ink2"], anchor="w").pack(fill="x")
        else:
            tk.Label(box, text="Settings", font=f_title, bg=C["bg"], fg=C["ink"], anchor="w").pack(fill="x")

        # Steam folder
        try:
            guess = find_steam(app_cfg.get("steam"))
        except SystemExit:
            guess = ""
        head("Steam folder", "The folder that contains 'userdata' (found automatically when possible).")
        row = tk.Frame(box, bg=C["bg"])
        row.pack(fill="x")
        fw, folder_e, folderv = entry(row, 50)
        fw.pack(side="left")
        found = tk.Label(box, text="", font=f_small, bg=C["bg"], anchor="w", justify="left", wraplength=wrap_w)
        found.pack(fill="x", pady=(sc(4), 0))

        # Steam account
        head("Steam account", "The number of your account folder under 'userdata'.")
        acctv = tk.StringVar(value=str(app_cfg.get("user") or ""))
        acct = ttk.Combobox(box, textvariable=acctv, state="readonly", style="Dark.TCombobox", font=f_ui, width=24)

        def rescan(*_):
            path = os.path.normpath(folderv.get().strip().strip('"')) if folderv.get().strip() else ""
            ids = scan_ids(path) if path else []
            acct["values"] = ids
            if ids:
                if acctv.get() not in ids:
                    acctv.set(ids[0])
                found.config(text=f"Found {len(ids)} Steam account{'s' if len(ids) != 1 else ''} in this folder.", fg=C["ok"])
            else:
                acctv.set("")
                found.config(text="No accounts found here. Pick the folder that contains 'userdata'.", fg=C["danger"])

        def browse():
            d = filedialog.askdirectory(parent=top, title="Steam folder", initialdir=folderv.get() or None)
            if d:
                folderv.set(os.path.normpath(d))

        Btn(row, "Browse…", browse).pack(side="left", padx=(sc(8), 0))
        acct.pack(anchor="w")

        # price region
        by_name = dict(STORE_REGIONS)
        by_cc = {c: n for n, c in STORE_REGIONS}
        cc = app_cfg.get("price_cc") or "tr"
        if first_run:
            cc = guess_region()
            if cc not in by_cc:
                cc = "us"
        names = [n for n, _ in STORE_REGIONS]
        if cc not in by_cc:
            by_name[cc.upper()] = cc
            by_cc[cc] = cc.upper()
            names.append(cc.upper())
        head("Price region", "Prices come from the Steam store of this country, in its currency. Full price only, never the sale price.")
        regv = tk.StringVar(value=by_cc[cc])
        ttk.Combobox(box, textvariable=regv, values=names, state="readonly", style="Dark.TCombobox", font=f_ui,
                     width=24, height=14).pack(anchor="w")

        # API key
        head("Steam Web API key  (optional)",
             "Most people can leave this empty: the library is read from Steam's own files. A key is only used to pull "
             "your library from Steam's servers when those files are not enough (your profile's Game details must then "
             "be Public). You can paste the key or the whole link.")
        kw, key_e, keyv = entry(box, 50)
        key_e.config(show="•")
        kw.pack(anchor="w")
        keyv.set(app_cfg.get("apikey") or "")
        link = tk.Label(box, text="Get a key (any domain name works, for example localhost)", font=f_small, bg=C["bg"],
                        fg=C["acc"], cursor="hand2", anchor="w")
        link.pack(fill="x", pady=(sc(4), 0))
        link.bind("<Button-1>", lambda e: open_url("https://steamcommunity.com/dev/apikey"))

        upv = tk.BooleanVar(value=bool(app_cfg.get("check_updates", True)))
        tk.Checkbutton(box, text="Look for a newer version on GitHub when the program starts", variable=upv, font=f_small,
                       bg=C["bg"], fg=C["ink2"], selectcolor=C["panel2"], activebackground=C["bg"], activeforeground=C["ink"],
                       bd=0, highlightthickness=0, anchor="w").pack(fill="x", pady=(sc(14), 0))
        tk.Label(box, text=f"Settings and saved data live in {DATA}", font=f_small, bg=C["bg"], fg=C["muted"], anchor="w",
                 justify="left", wraplength=wrap_w).pack(fill="x", pady=(sc(16), 0))

        def save():
            steam = os.path.normpath(folderv.get().strip().strip('"')) if folderv.get().strip() else ""
            ids = scan_ids(steam) if steam else []
            user = acctv.get().strip()
            if not ids:
                messagebox.showerror(APP_NAME, "That folder has no 'userdata' with a Steam account in it.\nPick your Steam folder.", parent=top)
                return
            if user not in ids:
                messagebox.showerror(APP_NAME, "Pick your Steam account.", parent=top)
                return
            raw = keyv.get().strip()
            key = None
            if raw:
                q = urllib.parse.parse_qs(urllib.parse.urlparse(raw).query)
                key = (q.get("key") or [None])[0]
                if not key:
                    m = re.search(r"\b([0-9A-Fa-f]{32})\b", raw)
                    key = m.group(1) if m else None
                if not key or not re.fullmatch(r"[0-9A-Fa-f]{32}", key):
                    messagebox.showerror(APP_NAME, "That does not look like a Steam Web API key (32 letters and digits).\n"
                                                   "Leave the box empty if you do not have one.", parent=top)
                    return
            new_cc = by_name.get(regv.get(), cc)
            old_cc = app_cfg.get("price_cc") or "tr"
            if new_cc != old_cc and S["revbusy"]:
                messagebox.showinfo(APP_NAME, "Store data is being fetched right now.\nWait until it has finished, then change the region.", parent=top)
                return
            new = dict(app_cfg)
            new.update({"steam": steam, "user": user, "price_cc": new_cc, "check_updates": bool(upv.get())})
            if key:
                new.update({"apikey": key, "steamid": str(STEAMID64_BASE + int(user))})
            else:
                new.pop("apikey", None)
                new.pop("steamid", None)
            try:
                save_config(new)
            except OSError as e:
                messagebox.showerror(APP_NAME, f"Could not save the settings: {e}", parent=top)
                return
            app_cfg.clear()
            app_cfg.update(new)
            set_region(new_cc)
            if new_cc != old_cc:                      # saved prices belong to the old region
                S["prices"].clear()
                try:
                    os.remove(PRICESPATH)
                except OSError:
                    pass
            result["ok"] = True
            top.destroy()

        btns = tk.Frame(box, bg=C["bg"])
        btns.pack(fill="x", pady=(sc(18), 0))
        Btn(btns, "Save and start" if first_run else "Save", save, "primary").pack(side="right")
        Btn(btns, "Quit" if first_run else "Cancel", top.destroy).pack(side="right", padx=(0, sc(8)))
        top.bind("<Escape>", lambda e: top.destroy())

        folderv.trace_add("write", rescan)
        folderv.set(str(app_cfg.get("steam") or guess or ""))
        rescan()
        top.update_idletasks()
        x = root.winfo_screenwidth() // 2 - top.winfo_reqwidth() // 2
        y = max(0, root.winfo_screenheight() // 2 - top.winfo_reqheight() // 2 - sc(40))
        top.geometry(f"+{x}+{y}")
        try:
            top.wait_visibility()
            top.grab_set()
        except tk.TclError:
            pass
        top.focus_force()
        root.wait_window(top)
        return result["ok"]

    # ---- layout
    outer = tk.Frame(root, bg=C["bg"])
    outer.pack(fill="both", expand=True, padx=sc(16), pady=sc(14))
    header = tk.Frame(outer, bg=C["bg"])
    header.pack(fill="x")
    tk.Label(header, text="LIBRARY SORTER", font=f_cap, bg=C["bg"], fg=C["acc"]).pack(side="left")
    prog = tk.Label(header, text="", font=f_small, bg=C["bg"], fg=C["ink2"])
    prog.pack(side="right")
    banner = tk.Label(outer, text="", bg=C["warnbg"], fg=C["chg"], font=f_small, anchor="w", padx=sc(12), pady=sc(6))

    body = tk.Frame(outer, bg=C["bg"])
    body.pack(fill="both", expand=True, pady=(sc(8), sc(8)))
    left = tk.Frame(body, bg=C["bg"], width=sc(280))
    left.pack(side="left", fill="y")
    left.pack_propagate(False)
    tk.Label(left, text="CATEGORIES", font=f_cap, bg=C["bg"], fg=C["ink2"]).pack(anchor="w", pady=(0, sc(6)))

    def draw_cat(v, i, y, w, f):
        c = S["cats"][i]
        n = sum(1 for k, g in enumerate(c["games"]) if g["applied"] != f"{k + 1:03d}")
        cv = v.cv
        if f["sel"]:
            v.rr(6, y + 3, w - 6, y + v.H - 3, 8, fill=C["selbg"], outline="")
            cv.create_rectangle(6, y + 9, 9, y + v.H - 9, fill=C["acc"], outline="")
        elif f["hover"]:
            v.rr(6, y + 3, w - 6, y + v.H - 3, 8, fill=C["hover"], outline="")
        right = f"{len(c['games'])}"
        cv.create_text(w - 16, y + v.H / 2, text=right, anchor="e", font=f_mono, fill=C["ink2"])
        rx = w - 16 - f_mono.measure(right) - 10
        if n:
            cv.create_text(rx, y + v.H / 2, text=f"●{n}", anchor="e", font=f_mono, fill=C["chg"])
            rx -= f_mono.measure(f"●{n}") + 10
        cv.create_text(20, y + v.H / 2, text=fit(c["name"], f_ui, rx - 20), anchor="w", font=f_bold if f["sel"] else f_ui,
                       fill=C["ink"] if f["sel"] else C["ink2"])

    catv = VList(tk, ttk, left, 38, draw_cat, C, scale=SC)
    catv.frame.pack(fill="both", expand=True)

    mid = tk.Frame(body, bg=C["bg"])
    mid.pack(side="left", fill="both", expand=True, padx=(sc(16), 0))
    head2 = tk.Frame(mid, bg=C["bg"])
    head2.pack(fill="x")
    title = tk.Label(head2, text="", font=f_title, bg=C["bg"], fg=C["ink"])
    title.pack(side="left")
    count = tk.Label(head2, text="", font=f_mono, bg=C["bg"], fg=C["ink2"])
    count.pack(side="left", padx=(sc(12), 0), pady=(sc(6), 0))

    tools = tk.Frame(mid, bg=C["bg"])
    tools.pack(fill="x", pady=(sc(10), sc(8)))
    tk.Label(tools, text="Find", font=f_small, bg=C["bg"], fg=C["muted"]).pack(side="left", padx=(0, sc(6)))
    fw, find_e, findv = entry(tools, 22)
    fw.pack(side="left", padx=(0, sc(18)))
    tk.Label(tools, text="Move selected to #", font=f_small, bg=C["bg"], fg=C["muted"]).pack(side="left", padx=(0, sc(6)))
    pw, pos_e, posv = entry(tools, 4)
    pw.pack(side="left", padx=(0, sc(6)))

    def draw_game(v, i, y, w, f):
        g = games()[i]
        n = f"{(f['num'] if f.get('ghost') else i) + 1:03d}"
        cv = v.cv
        changed = g["applied"] != n
        if f.get("ghost"):
            pass
        elif f["sel"]:
            v.rr(6, y + 2, w - 6, y + v.H - 2, 8, fill=C["selbg"], outline="")
        elif f["hover"]:
            v.rr(6, y + 2, w - 6, y + v.H - 2, 8, fill=C["hover"], outline="")
        if f["ghosted"]:
            v.rr(6, y + 2, w - 6, y + v.H - 2, 8, fill=C["panel"], outline=C["line"])
            return
        if changed and not f.get("ghost"):
            cv.create_rectangle(6, y + 9, 9, y + v.H - 9, fill=C["chg"], outline="")
        cv.create_text(24, y + v.H / 2, text=n, anchor="w", font=f_monob if f["sel"] else f_mono,
                       fill=C["chg"] if changed else (C["acc"] if f["sel"] else C["ink2"]))
        rx = w - 18
        if S["rev"] or S["revfail"] or S["nostore"]:
            rv = S["rev"].get(g["id"])
            if no_store(g["id"]):
                cv.create_text(rx, y + v.H / 2, text="n/a", anchor="e", font=f_mono, fill=C["muted"])
            elif rv is not None:
                cv.create_text(rx, y + v.H / 2, text=short_count(rv["pos"]) if rv["tot"] else "–", anchor="e",
                               font=f_mono, fill=C["ink2"] if rv["tot"] else C["muted"])
            elif g["id"] in S["revfail"]:
                cv.create_text(rx, y + v.H / 2, text="!", anchor="e", font=f_monob, fill=C["danger"])
            rx -= f_mono.measure("999.9M") + 16
        if S["meta"]:
            q = quarter_label((S["meta"].get(g["id"]) or {}).get("rel"))
            if q:
                cv.create_text(rx, y + v.H / 2, text=q, anchor="e", font=f_mono, fill=C["muted"])
            rx -= f_mono.measure("Q4 2026") + 16
        if S["prices"] or S["nostore"]:
            if no_store(g["id"]):
                pt, disc = "n/a", False
            else:
                pt, disc = price_text(g["id"])
            if pt:
                cv.create_text(rx, y + v.H / 2, text=pt, anchor="e", font=f_mono,
                               fill=C["acc"] if disc else (C["muted"] if pt in ("n/a", "–") else C["ink2"]))
            rx -= (S["pw"] or f_mono.measure("$199.99")) + 16
        if S["rev"] and removed(g["id"]):
            cv.create_text(rx, y + v.H / 2, text="(store removed)", anchor="e", font=f_mono, fill=C["muted"])
            rx -= f_mono.measure("(store removed)") + 16
        if changed:
            label = "new" if g["applied"] is None else f"was {g['applied']}"
            tw = f_mono.measure(label) + 16
            col = C["acc"] if g["applied"] is None else C["chg"]
            bgc = C["selbg"] if g["applied"] is None else C["chgbg"]
            v.rr(rx - tw, y + v.H / 2 - 10, rx, y + v.H / 2 + 10, 8, fill=bgc, outline="")
            cv.create_text(rx - tw / 2, y + v.H / 2, text=label, font=f_mono, fill=col)
            rx -= tw + 10
        cv.create_text(74, y + v.H / 2, text=fit(g["name"], f_ui, rx - 74), anchor="w", font=f_ui, fill=C["ink"])

    gamev = VList(tk, ttk, mid, 36, draw_game, C, draggable=True, scale=SC)
    gamev.frame.pack(fill="both", expand=True)

    bottom = tk.Frame(outer, bg=C["bg"])
    bottom.pack(fill="x")
    status = tk.Label(bottom, text="", font=f_small, bg=C["bg"], fg=C["ink2"], anchor="w")
    status.pack(side="left", fill="x", expand=True)
    apply_btn = Btn(bottom, "Nothing to apply", lambda: apply(), "primary")
    apply_btn.pack(side="right")

    # ---- model helpers
    def games():
        return S["cats"][S["cur"]]["games"] if S["cats"] else []

    def apply_dates():
        """Release dates fetched from the store page fill in games the client has no date for."""
        for gid, e in S["dates"].items():
            ts = e["d"]
            m = S["meta"].get(gid)
            if ts and (m is None or not m.get("rel")):
                m = dict(m) if m else {"store": True, "dk": {}}
                m["rel"] = ts
                S["meta"][gid] = m

    def price_text(gid):
        """(text, is_discounted) for the price column; '' when nothing is known."""
        p = S["prices"].get(gid)
        if not p or p.get("check"):
            return "", False
        if p.get("free"):
            return "Free", False
        if p.get("na"):
            return "–", False
        if p.get("f"):
            return p["f"], False                               # the full price as Steam writes it in this region
        return money(p.get("o", p["c"]), p["cur"]), False      # full price, never the sale price

    def needs_price(gid):
        if no_store(gid) or removed(gid):
            return False
        p = S["prices"].get(gid)
        return p is None or time.time() - p.get("t", 0) > PRICE_STALE

    def needs_date(gid):
        """Games the client has no release date for: ask the store, and again once the answer is 30 days old."""
        if no_store(gid) or removed(gid):
            return False
        if (APPMETA.get(gid) or {}).get("rel"):
            return False                      # the client's own data has it
        e = S["dates"].get(gid)
        return e is None or time.time() - e["t"] > REVIEW_STALE

    def no_store(gid):
        """No store page: nothing to fetch. Known from the client's own data, or from a fetch Steam answered that way."""
        if gid in S["rev"]:
            return False          # we have its last fetched data: show that (see removed())
        m = S["meta"].get(gid)
        return gid in S["nostore"] or (m is not None and not m["store"])

    def removed(gid):
        """Had a store page when its score was fetched, but the page is gone now: keep the last data."""
        r = S["rev"].get(gid)
        if r is None:
            return False
        m = S["meta"].get(gid)
        return bool(r.get("gone")) or (m is not None and not m["store"])

    def total_changes():
        try:
            return len(model_changes(S["cats"]))
        except ValueError:
            return 0

    def refresh(select=None):
        S["pw"] = max([f_mono.measure("$199.99")] + [f_mono.measure(t) for t in {price_text(g["id"])[0] for g in games()}])
        catv.set_count(len(S["cats"]))
        catv.sel = S["cur"] if S["cats"] else None
        catv.redraw()
        gamev.set_count(len(games()))
        if select is not None:
            gamev.sel = max(0, min(len(games()) - 1, select)) if games() else None
        gamev.redraw()
        if S["cats"]:
            c = S["cats"][S["cur"]]
            n = sum(1 for k, g in enumerate(c["games"]) if g["applied"] != f"{k + 1:03d}")
            title.config(text=c["name"])
            count.config(text=f"{len(c['games'])} games" + (f"  ·  {n} changed" if n else "")
                         + ("  ·  right: price, release quarter, positive reviews" if S["meta"] or S["rev"] or S["prices"] else ""))
        elif S["loaded"]:
            title.config(text="No collections found")
            count.config(text="Create a collection in Steam's Library, then use Tools > Reload Steam files.")
        t = total_changes()
        apply_btn.set(f"Apply {t} change{'s' if t != 1 else ''} to Steam" if t else "Nothing to apply", bool(t))

    def after_change(select=None):
        try:
            write_pending(S["cats"])
            status.config(text="Draft saved automatically.   Drag to reorder  ·  Alt+↑/↓ to nudge  ·  Ctrl+Z to undo  ·  Ctrl+F to find", fg=C["ink2"])
        except Exception as e:
            status.config(text=f"Could not save your draft: {e}", fg=C["danger"])
        refresh(select)

    def push_undo():
        S["undo"].append((S["cur"], list(games())))
        del S["undo"][:-100]

    def undo(_e=None):
        if not S["undo"]:
            return
        cur, lst = S["undo"].pop()
        S["cur"] = cur
        S["cats"][cur]["games"][:] = lst
        after_change()

    def move(frm, to):
        g = games()
        if frm == to or not (0 <= frm < len(g)):
            return
        to = max(0, min(len(g) - 1, to))
        g.insert(to, g.pop(frm))

    def do_move(frm, to):
        push_undo()
        move(frm, to)
        after_change(to)
        gamev.see(to)

    gamev.on_move = do_move
    gamev.on_key_move = lambda d: (gamev.sel is not None) and do_move(gamev.sel, max(0, min(len(games()) - 1, gamev.sel + d)))

    def go_pos(_e=None):
        i = gamev.sel
        try:
            n = int(posv.get())
        except ValueError:
            return
        if i is not None:
            j = max(0, min(len(games()) - 1, n - 1))
            if j != i:
                do_move(i, j)
        posv.set("")
        gamev.cv.focus_set()

    def can_rename(g):
        return bool(re.fullmatch(r"App \d+", g["name"])) or g["id"] in S["custom"]

    def rename_game(i):
        g = games()[i]
        if not can_rename(g):
            status.config(text="Only games shown as 'App ####' can be renamed here.", fg=C["ink2"])
            return
        new = simpledialog.askstring("Rename (shown only in this program)",
                                     f"Name for app {g['id']}:", initialvalue=g["name"], parent=root)
        if new and new.strip():
            new = new.strip()
            S["custom"][g["id"]] = new
            save_custom(S["custom"])
            for c in S["cats"]:
                for x in c["games"]:
                    if x["id"] == g["id"]:
                        x["name"] = new
            after_change(i)

    def hide_game(i):
        g = games()[i]
        if not messagebox.askokcancel(
                "Hide game",
                f"Hide \"{g['name']}\" (app {g['id']}) from this program?\n\n"
                "It will no longer take a number in its category, so the other games stay numbered without gaps. "
                "Nothing is changed in Steam. You can bring hidden games back from the Tools menu."):
            return
        S["hidden"][g["id"]] = g["id"] in S["owned"]
        save_hidden(S["hidden"])
        for c in S["cats"]:
            c["games"][:] = [x for x in c["games"] if x["id"] != g["id"]]
        after_change(min(i, len(games()) - 1) if games() else None)

    def unhide_all():
        S["hidden"].clear()
        save_hidden(S["hidden"])
        refresh_from_steam(False)

    def open_url(u):
        import webbrowser
        webbrowser.open(u)

    def check_updates(manual=False):
        def work():
            ver, url, why = fetch_latest_release()
            S["q"].put(("update", ver, url, why, manual))
        if manual:
            prog.config(text="Checking for updates…")
        threading.Thread(target=work, daemon=True).start()

    def about():
        messagebox.showinfo("About", f"{APP_NAME}  {APP_VERSION}\n\nWrites Steam Custom Sort Names so the games in your collections "
                            "sort in the order you choose.\nFree and open source (MIT license).\n\n"
                            "Not affiliated with or endorsed by Valve. Steam is a trademark of Valve Corporation.\n\n"
                            f"Settings and saved data: {DATA}")

    ctx = tk.Menu(root, tearoff=0, bg=C["panel2"], fg=C["ink"], activebackground=C["acc"], activeforeground=C["accink"], bd=0, font=f_ui)

    def show_ctx(i, e):
        g = games()[i]
        ctx.delete(0, "end")
        if can_rename(g):
            ctx.add_command(label="Rename…", command=lambda: rename_game(i))
        ctx.add_command(label=f"Open app {g['id']} on SteamDB", command=lambda: open_url(f"https://steamdb.info/app/{g['id']}/"))
        ctx.add_command(label="Open Steam store page", command=lambda: open_url(f"https://store.steampowered.com/app/{g['id']}/"))
        if no_store(g["id"]):
            ctx.add_command(label="No store page, no review score to fetch", state="disabled")
        else:
            ctx.add_command(label="Fetch review score again" if g["id"] in S["rev"] else "Fetch review score",
                            command=lambda: retry_review(i))
        ctx.add_separator()
        ctx.add_command(label="Hide this game (it is not really in my library)…", command=lambda: hide_game(i))
        ctx.tk_popup(e.x_root, e.y_root)

    gamev.on_context = show_ctx
    gamev.on_double = rename_game

    Btn(tools, "Go", go_pos).pack(side="left", padx=(0, sc(16)))
    Btn(tools, "↑", lambda: gamev.on_key_move(-1)).pack(side="left", padx=2)
    Btn(tools, "↓", lambda: gamev.on_key_move(1)).pack(side="left", padx=2)
    Btn(tools, "Top", lambda: gamev.sel is not None and do_move(gamev.sel, 0)).pack(side="left", padx=2)
    Btn(tools, "Undo", undo).pack(side="left", padx=(sc(16), 0))
    pos_e.bind("<Return>", go_pos)

    def find(again=False):
        t = findv.get().strip().lower()
        g = games()
        if not t or not g:
            return
        start = (gamev.sel + 1) if (again and gamev.sel is not None) else 0
        for i in list(range(start, len(g))) + list(range(0, start)):
            if t in g[i]["name"].lower():
                gamev.select(i, True)
                return

    find_e.bind("<KeyRelease>", lambda e: find() if e.keysym not in ("Return", "Up", "Down") else None)
    find_e.bind("<Return>", lambda e: find(True))
    find_e.bind("<Escape>", lambda e: (findv.set(""), gamev.cv.focus_set()))
    root.bind("<Control-z>", undo)
    root.bind("<Control-f>", lambda e: (find_e.focus_set(), find_e.select_range(0, "end")))

    def on_cat(i):
        if i != S["cur"]:
            S["cur"] = i
            gamev.sel = 0 if games() else None
            gamev.cv.yview_moveto(0)
            refresh(0 if games() else None)

    catv.on_select = on_cat

    def on_game(i):
        gl = games()
        if not 0 <= i < len(gl):
            return
        gid = gl[i]["id"]
        parts, col = [gl[i]["name"]], C["ink2"]
        rel = quarter_label((S["meta"].get(gid) or {}).get("rel"))
        if rel:
            parts.append(f"released {rel}")
        r = S["rev"].get(gid)
        if no_store(gid):
            parts.append("no store page")
        elif r is not None:
            if r["tot"]:
                parts += [f"{r['pos']:,} positive reviews" + (" (store removed)" if removed(gid) else ""),
                          f"{round(100 * r['pos'] / r['tot'])}% of {r['tot']:,}"]
            else:
                parts.append("no reviews on Steam yet" + (" (store removed)" if removed(gid) else ""))
        pr = S["prices"].get(gid)
        if no_store(gid):
            pass
        elif pr and not pr.get("check"):
            if pr.get("free"):
                parts.append("free")
            elif pr.get("na"):
                parts.append(f"no {REGION['label']} price" if REGION["label"] else "no price in this region")
            else:
                parts.append(f"full price {price_text(gid)[0]}" + (f" {REGION['label']}" if REGION["label"] else ""))
        if r is None and not no_store(gid) and gid in S["revfail"]:
            parts.append(f"review score failed ({S['revfail'][gid][:70]})  ·  right-click to retry")
            col = C["danger"]
        elif len(parts) == 1:
            return
        status.config(text="  ·  ".join(parts), fg=col)

    gamev.on_select = on_game

    # ---- loading
    def read_files():
        steam = find_steam(app_cfg.get("steam"))
        cloud = find_cloud_dir(steam, app_cfg.get("user"))
        p3, _, p1 = paths(cloud)

        def load(path):
            if not os.path.isfile(path):
                return []                      # Steam has not created it yet: no collections / no sort names so far
            try:
                return json.loads(read_raw(path).decode("utf-8"))
            except (ValueError, OSError):
                sys.exit(f"{os.path.basename(path)} could not be read: it is not in the format this program expects.\n"
                         "Nothing was changed. Please report this on the project's GitHub page (Issues).")
        return load(p1), load(p3), sort_storage_ready(cloud)

    def load_model(keep_cur=True):
        try:
            d1, d3, S["storage_ok"] = read_files()
        except SystemExit as e:
            messagebox.showerror(APP_NAME, str(e.code) + "\n\nTools > Settings lets you pick the Steam folder and account again.")
            return
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Steam's files could not be read ({type(e).__name__}: {e}).\n"
                                           "Nothing was changed. Please report this on the project's GitHub page (Issues).")
            return
        lib = load_library(LIBPATH) if os.path.isfile(LIBPATH) else []
        names = load_cache(NAMESPATH)
        old = S["cur"] if keep_cur else 0
        S["hidden"] = load_hidden()
        S["custom"] = load_custom()
        loc = load_steam_local(app_cfg.get("steam"))
        S["local"] = loc is not None
        if loc:
            owned, client_names, types, S["stamp"] = loc
        else:
            owned = load_owned_ids(LIBPATH) if os.path.isfile(LIBPATH) else set()
            client_names, types = {}, {}
        S["owned"] = owned
        S["client_names"] = client_names
        S["shown"] = load_idset(SHOWNPATH)
        # a game I hid because I did not own it comes back by itself once I own it again
        back = [k for k, was in S["hidden"].items() if not was and k in owned]
        for k in back:
            del S["hidden"][k]
        if back:
            save_hidden(S["hidden"])
        # games in a collection that Steam's own license data says I do not own (refunded, removed, lost demos).
        # Only hidden when ownership comes from the client's own files; the API list alone is not complete enough.
        S["ghosts"] = ({str(i) for i in collection_ids(d1)
                        if (str(i) not in owned or types.get(str(i)) == "demo")
                        and str(i) not in S["hidden"] and str(i) not in S["shown"]} if S["local"] else set())
        S["cats"] = build_model(d1, d3, lib, {**names, **client_names, **S["custom"]}, read_pending(),
                                set(S["hidden"]) | S["ghosts"])
        S["cur"] = old if old < len(S["cats"]) else 0
        S["loaded"] = True
        S["undo"].clear()
        S["lib"], S["names"] = lib, names
        if not S["revbusy"]:
            S["rev"] = load_reviews(REVIEWSPATH)
            S["nostore"] = load_nostore(NOSTOREPATH)
        S["meta"] = dict(APPMETA) if loc else {}
        S["dates"] = load_dates(DATESPATH)
        if not S["revbusy"]:
            S["prices"] = load_prices(PRICESPATH)
        apply_dates()
        gamev.cv.yview_moveto(0)
        after_change(0 if games() else None)
        notes = []
        if steam_running():
            notes.append("Steam is open. You can sort now, but Steam must be closed when you press Apply.")
        if not S["storage_ok"]:
            notes.append("Steam has not created its sort-name storage for this account yet. You can arrange games now. To apply "
                         "them, give any game a Custom Sort Name once in Steam (Properties > Customization), close Steam, then press Apply.")
        if notes:
            banner.config(text="\n".join(notes), justify="left", wraplength=max(sc(500), root.winfo_width() - sc(80)))
            banner.pack(fill="x", before=body, pady=(sc(6), 0))
        else:
            banner.pack_forget()
        todo = [i for i in pending_names(collection_ids(d1), lib, names, False)
                if str(i) not in S["hidden"] and str(i) not in client_names]
        if todo:
            start_lookup(todo)

    def start_lookup(todo):
        def work():
            names = S["names"]
            fails = 0
            for n, appid in enumerate(todo, 1):
                url = "https://store.steampowered.com/api/appdetails?" + urllib.parse.urlencode(
                    {"appids": appid, "filters": "basic", "l": "english"})
                name = None
                answered = False
                for _ in range(3):
                    try:
                        with urllib.request.urlopen(url, timeout=20) as r:
                            j = json.load(r)
                        answered = True
                        node = j.get(str(appid), {})
                        if node.get("success"):
                            name = node["data"]["name"]
                        break
                    except urllib.error.HTTPError as e:
                        if e.code == 429:
                            time.sleep(30)
                            continue
                        break
                    except Exception:
                        time.sleep(3)
                if answered:
                    names[str(appid)] = name or ""
                    fails = 0
                else:
                    fails += 1
                S["q"].put(("name", appid, name, n, len(todo)))
                if n % 10 == 0:
                    save_cache(NAMESPATH, names)
                if fails >= 5:
                    break
                time.sleep(1.3)
            save_cache(NAMESPATH, names)
            S["q"].put(("done",))
        threading.Thread(target=work, daemon=True).start()

    def save_dates():
        try:
            tmp = DATESPATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(S["dates"], f, separators=(",", ":"))
            os.replace(tmp, DATESPATH)
        except OSError:
            pass

    def start_reviews():
        """Manual: fetch positive-review counts for games that have none yet (or are over 30 days old)."""
        if S["revbusy"]:
            return
        rev, seen, ids = S["rev"], set(), []
        for c in S["cats"]:
            for g in c["games"]:
                if g["id"] not in seen and not no_store(g["id"]) and not removed(g["id"]):
                    seen.add(g["id"])
                    ids.append(g["id"])
        now = time.time()
        todo = [i for i in ids if i not in rev or now - rev[i].get("t", 0) > REVIEW_STALE]
        dtodo = [i for i in ids if needs_date(i)]
        ptodo = [i for i in ids if needs_price(i)]
        if not todo and not dtodo and not ptodo:
            prog.config(text="Store data is up to date.")
            return
        S["revbusy"] = True
        fail = S["revfail"]
        fail.clear()

        def work():
            consec, rate, stop, delay = 0, 0, "", 1.5
            for n, appid in enumerate(todo, 1):
                r, why = fetch_review_summary(appid)
                if r is None:
                    fail[appid] = why        # skip this game, keep going; it can be retried on its own
                    consec += 1
                    rate = rate + 1 if why.startswith("HTTP 429") else 0
                    if rate:
                        delay = min(delay * 2, 12)   # Steam asked us to slow down: wait longer between games
                else:
                    consec = rate = 0
                    delay = max(1.5, delay * 0.9)
                    r["t"] = int(time.time())
                    rev[appid] = r
                S["q"].put(("rev", n, len(todo)))
                if n % 20 == 0:
                    save_reviews(REVIEWSPATH, rev)
                if rate >= 3:
                    stop = "Steam is rate-limiting; try again in a while"
                    break
                if consec >= 15:
                    stop = "15 in a row failed (" + why[:120] + ")"
                    break
                time.sleep(delay)
            save_reviews(REVIEWSPATH, rev)
            if not stop:
                dstop = 0
                for n, appid in enumerate(dtodo, 1):
                    if appid in fail or (appid in S["nostore"]) or (appid in rev and rev[appid].get("gone")):
                        continue
                    S["q"].put(("date", n, len(dtodo)))
                    ts, why = fetch_release_date(appid)
                    if ts is None:
                        dstop += 1
                        if dstop >= 5:
                            break
                    else:
                        dstop = 0
                        old = S["dates"].get(appid)
                        if ts == 0 and old and old["d"]:
                            ts = old["d"]            # the store gave no usable date this time: keep the last one
                        S["dates"][appid] = {"d": ts, "t": int(time.time())}
                        if n % 20 == 0:
                            save_dates()
                    time.sleep(1.5)
                save_dates()
            if not stop and ptodo:
                ptodo2 = [i for i in ptodo if i not in fail and i not in S["nostore"]]
                perr, done, pr = 0, 0, S["prices"]
                for b in range(0, len(ptodo2), 40):
                    batch = ptodo2[b:b + 40]
                    S["q"].put(("price", done, len(ptodo2)))
                    got, why = fetch_prices(batch)
                    if got is None:
                        perr += 1
                        if perr >= 3:
                            break
                        time.sleep(3)
                        continue
                    perr = 0
                    for k, v in got.items():
                        if v.get("na") and k in pr and not pr[k].get("na"):
                            pr[k]["t"] = int(time.time())     # store page gone / not sold: keep the last price
                        else:
                            if not v.get("check"):
                                v["t"] = int(time.time())
                            pr[k] = v
                    done += len(batch)
                    time.sleep(1.5)
                chk = [k for k in ptodo2 if pr.get(k, {}).get("check")]
                perr = 0
                for n, k in enumerate(chk, 1):
                    S["q"].put(("price", n, len(chk)))
                    free, why = fetch_is_free(k)
                    if free is None:
                        perr += 1
                        if perr >= 5:
                            break
                    else:
                        perr = 0
                        pr[k] = {"free": 1, "t": int(time.time())} if free else {"na": 1, "t": int(time.time())}
                    time.sleep(1.5)
                try:
                    tmp = PRICESPATH + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump(pr, f, separators=(",", ":"))
                    os.replace(tmp, PRICESPATH)
                except OSError:
                    pass
            marked = gone = 0
            if not stop:
                # isolated failures that mean "nothing to review" are remembered as no store page (not retried)
                cand = [k for k, v in fail.items() if no_store_reason(v)]
                if cand and len(cand) <= max(3, len(todo) * 0.3):
                    for k in cand:
                        why = fail.pop(k)
                        if k in rev:                 # had data before: store page was removed, keep the last data
                            rev[k]["gone"] = 1
                            gone += 1
                        else:
                            S["nostore"][k] = why
                    marked = len(cand) - gone
                    save_reviews(REVIEWSPATH, rev)
                    try:
                        with open(NOSTOREPATH, "w", encoding="utf-8") as f:
                            json.dump(S["nostore"], f, ensure_ascii=False, indent=1)
                    except OSError:
                        pass
            if fail:
                try:
                    names = {g["id"]: g["name"] for c in S["cats"] for g in c["games"]}
                    with open(os.path.join(DATA, "reviews_error.txt"), "w", encoding="utf-8") as f:
                        f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}\n")
                        for k, v in list(fail.items())[:60]:
                            f.write(f"{k}  {names.get(k, '')}: {v}\n")
                except OSError:
                    pass
            S["q"].put(("revdone", stop, len(fail), marked, gone))
        prog.config(text=f"Fetching store data (reviews)  0/{len(todo)}")
        threading.Thread(target=work, daemon=True).start()

    def retry_review(i):
        """Right-click: fetch the review score of just this game again."""
        g = games()[i]
        if S["revbusy"]:
            prog.config(text="Wait for the running review fetch to finish.")
            return
        S["revbusy"] = True
        prog.config(text=f"Fetching review score: {g['name'][:40]}")

        def work():
            r, why = fetch_review_summary(g["id"])
            if r is None and no_store_reason(why) and g["id"] in S["rev"]:
                S["rev"][g["id"]]["gone"] = 1
                S["revfail"].pop(g["id"], None)
                save_reviews(REVIEWSPATH, S["rev"])
                why = "store page is gone (last data kept, marked store removed)"
            elif r is None and no_store_reason(why):
                S["nostore"][g["id"]] = why
                S["revfail"].pop(g["id"], None)
                try:
                    with open(NOSTOREPATH, "w", encoding="utf-8") as f:
                        json.dump(S["nostore"], f, ensure_ascii=False, indent=1)
                except OSError:
                    pass
                why = "no store page (marked n/a)"
            elif r is None:
                S["revfail"][g["id"]] = why
            else:
                r["t"] = int(time.time())
                S["rev"][g["id"]] = r
                S["revfail"].pop(g["id"], None)
                save_reviews(REVIEWSPATH, S["rev"])
            S["q"].put(("revone", g["id"], g["name"], why))
        threading.Thread(target=work, daemon=True).start()

    def poll():
        try:
            while True:
                m = S["q"].get_nowait()
                if m[0] == "name":
                    _, appid, name, n, total = m
                    if name:
                        for c in S["cats"]:
                            for g in c["games"]:
                                if g["id"] == str(appid) and g["name"].startswith("App "):
                                    g["name"] = name
                        gamev.redraw()
                    prog.config(text=f"Looking up game names  {n}/{total}")
                elif m[0] == "rev":
                    _, n, total = m
                    prog.config(text=f"Fetching store data (reviews)  {n}/{total}")
                    if n % 10 == 0:
                        gamev.redraw()
                elif m[0] == "price":
                    prog.config(text=f"Fetching store data (prices)  {m[1]}/{m[2]}")
                elif m[0] == "date":
                    prog.config(text=f"Fetching store data (release dates)  {m[1]}/{m[2]}")
                elif m[0] == "revdone":
                    S["revbusy"] = False
                    apply_dates()
                    _, stop, nfail, marked, gone = m
                    msg = "Store data saved."
                    if gone:
                        msg += f" {gone} store pages are gone (last data kept, marked store removed)."
                    if marked:
                        msg += f" {marked} had no store page (marked n/a)."
                    if nfail:
                        msg += f" {nfail} skipped (right-click a game to retry it)."
                    prog.config(text=f"Stopped: {stop}. " + msg if stop else msg)
                    refresh()
                elif m[0] == "revone":
                    S["revbusy"] = False
                    _, gid, gname, why = m
                    prog.config(text=f"Could not fetch {gname[:30]}: {why[:60]}" if why else f"Review score saved: {gname[:40]}")
                    refresh()
                    cur = games()[gamev.sel] if gamev.sel is not None and gamev.sel < len(games()) else None
                    if cur and cur["id"] == gid:
                        on_game(gamev.sel)
                elif m[0] == "done":
                    prog.config(text="")
                    after_change(gamev.sel)
                elif m[0] == "update":
                    _, ver, url, why, manual = m
                    if ver and parse_version(ver) > parse_version(APP_VERSION):
                        S["update"] = (ver, url)
                        prog.config(text=f"Version {ver} is available: Tools > Update available")
                    elif manual:
                        S["update"] = None
                        prog.config(text=f"You have the latest version ({APP_VERSION})." if ver else f"Could not check for updates: {why}")
                elif m[0] == "reload":
                    prog.config(text=m[1])
                    load_model()
                    show_libinfo()
        except queue.Empty:
            pass
        root.after(150, poll)

    def refresh_from_steam(pull=False):
        """Re-read Steam's cloud files. Only when pull=True is the Steam Web API asked for the library."""
        def work():
            msg = ""
            if pull:
                if not app_cfg.get("apikey"):
                    msg = "No API key saved, so the library was not pulled."
                else:
                    try:
                        fetch_library(app_cfg, LIBPATH)
                        msg = "Library updated."
                    except SystemExit as e:
                        msg = f"Library pull failed ({e.code}); using the saved copy."
            S["q"].put(("reload", msg))
        prog.config(text="Pulling your library…" if pull else "Reading Steam files…")
        threading.Thread(target=work, daemon=True).start()

    # ---- apply / restore
    def apply(limit=None):
        try:
            changes = model_changes(S["cats"])
        except ValueError as e:
            messagebox.showerror(APP_NAME, str(e))
            return
        if not changes:
            messagebox.showinfo(APP_NAME, "Nothing to apply. Everything matches Steam.")
            return
        try:
            ready = sort_storage_ready(find_cloud_dir(find_steam(app_cfg.get("steam")), app_cfg.get("user")))
        except SystemExit as e:
            messagebox.showerror(APP_NAME, str(e.code))
            return
        if not ready:
            messagebox.showinfo(APP_NAME, NOSORT_MSG)
            return
        write_pending(S["cats"])
        while steam_running():
            if not messagebox.askretrycancel("Close Steam first",
                                             "Steam is still running.\nExit it completely (tray icon > Exit Steam), then press Retry."):
                return
        n = limit or len(changes)
        if not messagebox.askokcancel("Apply to Steam",
                                      f"Write {n} sort name{'s' if n != 1 else ''} into Steam?\n\nA backup of Steam's files is made first."):
            return
        ok, text = run_apply(app_cfg, limit)
        if ok and not limit:
            os.makedirs(os.path.join(DATA, "applied"), exist_ok=True)
            os.replace(PENDING, os.path.join(DATA, "applied", datetime.datetime.now().strftime("changes_%Y%m%d_%H%M%S.json")))
            prune(os.path.join(DATA, "applied"), r"changes_\d{8}_\d{6}\.json")
        if ok:
            messagebox.showinfo("Done", text[-1500:] + "\n\nStart Steam and check a game's Properties > Customization.")
            load_model()
        else:
            messagebox.showerror("Nothing was applied" if "Backup saved" not in text else "Problem", text[-1500:])

    def restore_dialog():
        """Tools > Undo and clean up > Revert sort names to a backup."""
        try:
            cloud = find_cloud_dir(find_steam(app_cfg.get("steam")), app_cfg.get("user"))
        except SystemExit as e:
            messagebox.showerror(APP_NAME, str(e.code))
            return
        start = os.path.join(cloud, BACKUPS)
        d = filedialog.askdirectory(title=f"Pick a backup folder ({FIRST_BACKUP} is the oldest one)",
                                    initialdir=start if os.path.isdir(start) else cloud)
        if not d:
            return
        d = os.path.normpath(d)
        try:
            plan = plan_revert(cloud, d)
        except SystemExit as e:
            messagebox.showerror(APP_NAME, str(e.code))
            return
        if not plan:
            messagebox.showinfo(APP_NAME, "Steam's sort names already match that backup. Nothing to revert.")
            return
        removed = sum(1 for _, _, n in plan if n is None)
        if steam_running():
            messagebox.showerror(APP_NAME, "Close Steam completely first.")
            return
        if not messagebox.askokcancel(
                "Revert sort names",
                f"Change {len(plan)} sort name{'s' if len(plan) != 1 else ''} in Steam back to what this backup has:\n{d}\n\n"
                + (f"{removed} of them did not have a sort name then and will lose theirs.\n\n" if removed else "")
                + "The current state is backed up first, so this can be undone the same way."):
            return
        try:
            n, rem, undo_dir = revert_to_backup(cloud, d)
        except SystemExit as e:
            messagebox.showerror(APP_NAME, str(e.code))
            return
        messagebox.showinfo("Reverted", f"{n} sort name{'s' if n != 1 else ''} reverted.\n\nStart Steam and check a game's Properties > "
                            f"Customization.\nTo undo this, revert to the backup made just now:\n{undo_dir}\n\n"
                            "Your unapplied changes are still in the list. Use Tools > Undo and clean up > Discard my unapplied "
                            "changes to see Steam's reverted order instead.")
        load_model()

    def discard_draft():
        if total_changes() == 0 and not os.path.isfile(PENDING):
            messagebox.showinfo(APP_NAME, "There are no unapplied changes.")
            return
        if not messagebox.askokcancel("Discard changes", "Throw away your unapplied changes?\n\nThe list goes back to the order Steam "
                                                         "currently has. Nothing is changed in Steam."):
            return
        try:
            os.remove(PENDING)
        except OSError:
            pass
        load_model()

    def delete_backups():
        try:
            cloud = find_cloud_dir(find_steam(app_cfg.get("steam")), app_cfg.get("user"))
        except SystemExit as e:
            messagebox.showerror(APP_NAME, str(e.code))
            return
        bd = os.path.join(cloud, BACKUPS)
        n = len(os.listdir(bd)) if os.path.isdir(bd) else 0
        if not n:
            messagebox.showinfo(APP_NAME, "There are no backups.")
            return
        if not messagebox.askokcancel("Delete backups", f"Delete the {n} backup folder{'s' if n != 1 else ''} this program made in:\n{bd}\n\n"
                                      "You will no longer be able to revert sort names to them. Steam's own files are not touched."):
            return
        try:
            shutil.rmtree(bd)
        except OSError as e:
            messagebox.showerror(APP_NAME, f"Could not delete the backups: {e}")
            return
        messagebox.showinfo(APP_NAME, "Backups deleted.")

    def delete_saved_data():
        if not messagebox.askokcancel(
                "Delete saved data",
                f"Delete everything this program saved in:\n{DATA}\n\nThat is your settings (including a saved API key), saved prices, "
                "reviews, release dates, game names, hidden-game choices and your unapplied changes.\n\n"
                "Steam's files and your backups are not touched. The program closes afterwards, and starts fresh next time."):
            return
        wipe_data_dir()
        messagebox.showinfo(APP_NAME, "Saved data deleted. The program closes now.")
        root.destroy()

    # tools menu as a small button in the header
    menu = tk.Menu(root, tearoff=0, bg=C["panel2"], fg=C["ink"], activebackground=C["acc"], activeforeground=C["accink"], bd=0, font=f_ui)
    def open_settings():
        if settings_dialog(False):
            refresh_from_steam(False)

    menu.add_command(label="Settings…", command=open_settings)
    menu.add_separator()
    menu.add_command(label="Reload Steam files (no internet)", command=lambda: refresh_from_steam(False))
    def retry_unknown():
        for k in [k for k, v in S["names"].items() if not v]:
            del S["names"][k]
        save_cache(NAMESPATH, S["names"])
        refresh_from_steam(False)

    menu.add_command(label="Retry unknown game names", command=retry_unknown)
    undo_menu = tk.Menu(menu, tearoff=0, bg=C["panel2"], fg=C["ink"], activebackground=C["acc"], activeforeground=C["accink"], bd=0, font=f_ui)
    undo_menu.add_command(label="Revert sort names to a backup…", command=restore_dialog)
    undo_menu.add_command(label="Discard my unapplied changes", command=discard_draft)
    undo_menu.add_separator()
    undo_menu.add_command(label="Delete the backups this program made…", command=delete_backups)
    undo_menu.add_command(label="Delete this program's saved data and settings…", command=delete_saved_data)
    menu.add_cascade(label="Undo and clean up", menu=undo_menu)

    def open_data_folder():
        try:
            os.makedirs(DATA, exist_ok=True)
            if os.name == "nt":
                os.startfile(DATA)
            else:
                subprocess.Popen(["xdg-open", DATA])
        except Exception as e:
            prog.config(text=f"Could not open {DATA}: {e}")

    menu.add_command(label="Open data folder", command=open_data_folder)
    menu.add_command(label="Check for updates now", command=lambda: check_updates(True))
    menu.add_command(label="About…", command=about)
    def ghost_dialog():
        top = tk.Toplevel(root)
        top.title("Hidden: not owned, or demos")
        top.configure(bg=C["bg"])
        top.geometry(f"{sc(680)}x{sc(520)}")
        top.transient(root)
        tk.Label(top, text="These are in your Steam collections but hidden here: games Steam's own license data says you do not own\n"
                 "(refunded, removed or expired) and demos. They do not take a number. If you want one back, select it and\n"
                 "press Show. A game you buy again comes back by itself.",
                 font=f_small, bg=C["bg"], fg=C["ink2"], justify="left", anchor="w").pack(fill="x", padx=sc(14), pady=(sc(12), sc(8)))
        ids = sorted(S["ghosts"], key=lambda i: (S["custom"].get(i) or S["names"].get(i) or f"App {i}").lower())
        box = tk.Listbox(top, selectmode="extended", font=f_ui, bg=C["panel"], fg=C["ink"], bd=0, highlightthickness=1,
                         highlightbackground=C["line"], selectbackground=C["acc"], selectforeground=C["accink"], activestyle="none")
        for i in ids:
            box.insert("end", f"{S['custom'].get(i) or S['names'].get(i) or 'App ' + i}    ({i})")
        box.pack(fill="both", expand=True, padx=sc(14))
        row = tk.Frame(top, bg=C["bg"])
        row.pack(fill="x", padx=sc(14), pady=sc(12))

        def show_sel():
            sel = [ids[k] for k in box.curselection()]
            if not sel:
                return
            S["shown"] |= set(sel)
            save_idset(SHOWNPATH, S["shown"])
            top.destroy()
            refresh_from_steam(False)
        Btn(row, "Show selected anyway", show_sel, "primary").pack(side="right")
        Btn(row, "Close", top.destroy).pack(side="right", padx=(0, sc(8)))

    def shown_dialog():
        top = tk.Toplevel(root)
        top.title("Shown anyway")
        top.configure(bg=C["bg"])
        top.geometry(f"{sc(680)}x{sc(480)}")
        top.transient(root)
        tk.Label(top, text="You chose to show these even though they are demos or not owned. Select any and press Hide again\n"
                 "to put them back under automatic hiding.",
                 font=f_small, bg=C["bg"], fg=C["ink2"], justify="left", anchor="w").pack(fill="x", padx=sc(14), pady=(sc(12), sc(8)))
        nm = {g["id"]: g["name"] for c in S["cats"] for g in c["games"]}
        ids = sorted(S["shown"], key=lambda i: (nm.get(i) or S["names"].get(i) or f"App {i}").lower())
        box = tk.Listbox(top, selectmode="extended", font=f_ui, bg=C["panel"], fg=C["ink"], bd=0, highlightthickness=1,
                         highlightbackground=C["line"], selectbackground=C["acc"], selectforeground=C["accink"], activestyle="none")
        for i in ids:
            box.insert("end", f"{nm.get(i) or S['names'].get(i) or 'App ' + i}    ({i})")
        box.pack(fill="both", expand=True, padx=sc(14))
        row = tk.Frame(top, bg=C["bg"])
        row.pack(fill="x", padx=sc(14), pady=sc(12))

        def hide_again():
            sel = [ids[k] for k in box.curselection()]
            if not sel:
                return
            S["shown"] -= set(sel)
            save_idset(SHOWNPATH, S["shown"])
            top.destroy()
            refresh_from_steam(False)
        Btn(row, "Hide again", hide_again, "primary").pack(side="right")
        Btn(row, "Select all", lambda: box.selection_set(0, "end")).pack(side="right", padx=(0, sc(8)))
        Btn(row, "Close", top.destroy).pack(side="right", padx=(0, sc(8)))

    def missing_dates_report():
        """Tools: write missing_dates.txt listing games without a release date and what the client has about them."""
        lines = []
        for c in S["cats"]:
            for g in c["games"]:
                m = S["meta"].get(g["id"])
                if quarter_label((m or {}).get("rel")):
                    continue
                what = "app not in the client's saved data" if m is None else ("date-like fields: " + (json.dumps(m.get("dk")) if m.get("dk") else "none"))
                lines.append(f"{g['id']}  {g['name']}  [{c['name']}]: {what}")
        path = os.path.join(DATA, "missing_dates.txt")
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            prog.config(text=f"{len(lines)} games without a release date, listed in missing_dates.txt (next to sorter.py)")
        except OSError as e:
            prog.config(text=f"Could not write missing_dates.txt: {e}")

    def forget_nostore():
        S["nostore"].clear()
        try:
            os.remove(NOSTOREPATH)
        except OSError:
            pass
        refresh()

    def open_tools():
        for pat in ("Unhide*", "Not owned or*", "Shown anyway*", "Forget *", "Update available*"):
            try:
                menu.delete(pat)
            except tk.TclError:
                pass
        if S.get("update"):
            menu.add_command(label=f"Update available: {S['update'][0]} (open download page)", command=lambda: open_url(S["update"][1]))
        if S["ghosts"]:
            menu.add_command(label=f"Not owned or demos, hidden ({len(S['ghosts'])})…", command=ghost_dialog)
        if S["shown"]:
            menu.add_command(label=f"Shown anyway ({len(S['shown'])}) · hide again…", command=shown_dialog)
        if S["meta"]:
            menu.add_command(label="List games without a release date (missing_dates.txt)", command=missing_dates_report)
        if S["nostore"]:
            menu.add_command(label=f"Forget {len(S['nostore'])} 'no store page' marks (retry them)", command=forget_nostore)
        if S["hidden"]:
            menu.add_command(label=f"Unhide {len(S['hidden'])} hidden game{'s' if len(S['hidden']) != 1 else ''}", command=unhide_all)
        menu.tk_popup(tb.winfo_rootx(), tb.winfo_rooty() + tb.winfo_height())

    tb = Btn(header, "Tools  ▾", open_tools)
    tb.pack(side="right", padx=(sc(10), 0))
    Btn(header, "↻  Library", lambda: refresh_from_steam(True)).pack(side="right", padx=(sc(10), 0))
    Btn(header, "↻  Store data", start_reviews).pack(side="right", padx=(sc(10), 0))
    libinfo = tk.Label(header, text="", font=f_small, bg=C["bg"], fg=C["muted"])
    libinfo.pack(side="right", padx=(sc(10), 0))

    def show_libinfo():
        extra = f"  ·  {len(S['ghosts'])} hidden" if S["ghosts"] else ""
        if S["local"]:
            t = datetime.datetime.fromtimestamp(S["stamp"])
            libinfo.config(text="Steam client data, " + t.strftime("%b %d, %H:%M") + extra)
            return
        try:
            t = datetime.datetime.fromtimestamp(os.path.getmtime(LIBPATH))
            libinfo.config(text="Library last pulled " + t.strftime("%b %d, %H:%M") + extra)
        except OSError:
            libinfo.config(text="Library not pulled yet")

    if first_run:
        if not settings_dialog(True):
            root.destroy()
            return
        root.deiconify()
    def on_callback_error(exc, val, tb):
        log_error("".join(traceback.format_exception(exc, val, tb)))
        try:
            status.config(text="Something went wrong. Details are in error.log (Tools > Open data folder).", fg=C["danger"])
        except Exception:
            pass
    root.report_callback_exception = on_callback_error
    root.after(150, poll)
    status.config(text="Starting…")
    refresh_from_steam(pull=not os.path.isfile(LIBPATH) and load_steam_local(app_cfg.get("steam")) is None)
    if app_cfg.get("check_updates", True):
        root.after(2500, check_updates)
    root.mainloop()


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass
    try:
        prepare_data_dir()
    except OSError as e:
        sys.exit(f"Could not create the data folder {DATA}: {e}")
    ap = argparse.ArgumentParser(description="Library Sorter for Steam: write Steam Custom Sort Names")
    ap.add_argument("--steam", help="Steam folder, e.g. \"D:\\Program Files\\Steam\"")
    ap.add_argument("--user", help="Steam user folder number under userdata")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("app")
    sub.add_parser("check")
    p = sub.add_parser("apply")
    p.add_argument("--file")
    p.add_argument("--clipboard", action="store_true")
    p.add_argument("--limit", type=int)
    p.add_argument("--yes", action="store_true")
    p = sub.add_parser("restore")
    p.add_argument("backup")
    sub.add_parser("setup")
    p = sub.add_parser("names")
    p.add_argument("--library")
    p.add_argument("--out", default=os.path.join(DATA, "names.json"))
    p.add_argument("--retry", action="store_true", help="look up names again that were not found before")
    p = sub.add_parser("bundle")
    p.add_argument("--library")
    p.add_argument("--names", default=os.path.join(DATA, "names.json"))
    p.add_argument("--out", default=os.path.join(DATA, "sorter_bundle.json"))
    p.add_argument("--retry", action="store_true")
    p.add_argument("--no-fetch", action="store_true", help="do not pull the library from the Steam API")
    a = ap.parse_args()
    a.cmd = a.cmd or "app"
    if a.cmd != "setup":
        cfg = load_config()
        a.steam = a.steam or cfg.get("steam")
        a.user = a.user or cfg.get("user")
    try:
        {"app": cmd_app, "setup": cmd_setup, "check": cmd_check, "apply": cmd_apply, "restore": cmd_restore, "names": cmd_names, "bundle": cmd_bundle}[a.cmd](a)
    except SystemExit:
        raise
    except Exception:
        log_error(traceback.format_exc())
        if a.cmd == "app":
            show_fatal(f"The program hit an unexpected error and has to close.\nDetails were saved in:\n{os.path.join(DATA, 'error.log')}")
        raise


if __name__ == "__main__":
    main()
