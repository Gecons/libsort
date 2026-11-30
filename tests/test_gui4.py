import os as _os, sys as _sys
_TESTS = _os.path.dirname(_os.path.abspath(__file__)); _ROOT = _os.path.dirname(_TESTS)
if _TESTS not in _sys.path: _sys.path.insert(0, _TESTS)
_SRC = _os.path.join(_ROOT, "sorter.py")
import argparse, json, os, sys, tempfile, time, urllib.request
from fixture import *
src = _SRC
tmp = tempfile.mkdtemp(); steam, cloud = make_steam(tmp); data = os.path.join(tmp, "data")
m = load_module(src, data, "sorter_g4")
m.GITHUB_REPO = "me/libsort"
json.dump({"steam": steam, "user": "123", "price_cc": "tr"}, open(os.path.join(data, "sorter_config.json"), "w"))
open(os.path.join(data, "library.json"), "w").write(json.dumps({"response": {"games": [{"appid": 10, "name": "Alpha"}]}}))
open(os.path.join(data, ".migrated"), "w").write("x")
latest = {"tag": "v1.2"}
class R:
    def __init__(s, o): s.b = json.dumps(o).encode()
    def read(s, *a): return s.b
    def __enter__(s): return s
    def __exit__(s, *a): pass
def fake(req, timeout=0):
    url = req if isinstance(req, str) else req.full_url
    if "api.github.com" in url: return R({"tag_name": latest["tag"], "html_url": "https://github.com/me/libsort/releases/tag/" + latest["tag"]})
    raise OSError("stub")
urllib.request.urlopen = fake
import tkinter as tk
from tkinter import messagebox, ttk
msgs = []
messagebox.showinfo = lambda t, msg, **k: msgs.append(("info", msg))
messagebox.showerror = lambda t, msg, **k: msgs.append(("err", msg))
real_sleep = time.sleep
def walk(w, out=None):
    out = [] if out is None else out
    for c in w.winfo_children(): out.append(c); walk(c, out)
    return out
def pump(root, sec):
    end = time.time() + sec
    while time.time() < end: root.update(); real_sleep(0.05)
def prog_text(root):
    return [str(w.cget("text")) for w in walk(root) if isinstance(w, tk.Label)]
def entries(root, label):
    out = []
    for mnu in [w for w in walk(root) if isinstance(w, tk.Menu)]:
        e = mnu.index("end")
        if e is None: continue
        for i in range(e + 1):
            try:
                if mnu.type(i) == "command" and mnu.entrycget(i, "label").startswith(label): out.append((mnu, i))
            except tk.TclError: pass
    return out
def cfg(): return json.load(open(os.path.join(data, "sorter_config.json")))
def run(root):
    pump(root, 4.5)                                                     # the automatic check runs about 2.5 s after start
    assert any("Version 1.2 is available" in t for t in prog_text(root)), prog_text(root)
    # Tools button builds the dynamic menu: the update entry is there and opens the release page
    opened = []
    import webbrowser; webbrowser.open = lambda u: opened.append(u)
    [w for w in walk(root) if isinstance(w, tk.Label) and hasattr(w, "cmd") and "Tools" in str(w.cget("text"))][0].cmd(); root.update()
    ent = entries(root, "Update available: 1.2"); assert ent, "no update entry"
    ent[0][0].invoke(ent[0][1]); assert opened == ["https://github.com/me/libsort/releases/tag/v1.2"], opened
    for mnu in [w for w in walk(root) if isinstance(w, tk.Menu)]: mnu.unpost()
    # manual check when up to date
    latest["tag"] = "v1.0"
    mnu, i = entries(root, "Check for updates now")[0]; mnu.invoke(i); pump(root, 1.0)
    assert any("You have the latest version (1.0)" in t for t in prog_text(root)), prog_text(root)
    # About
    mnu, i = entries(root, "About")[0]; mnu.invoke(i)
    assert msgs[-1][0] == "info" and "1.0" in msgs[-1][1] and "Not affiliated with or endorsed by Valve" in msgs[-1][1]
    # settings: the switch is on by default and can be turned off
    def drive(window):
        cb = [w for w in walk(window) if isinstance(w, tk.Checkbutton)][0]
        assert "newer version" in cb.cget("text"); assert cb.getvar(cb.cget("variable")) in (1, True, "1")
        cb.deselect()
        [w for w in walk(window) if isinstance(w, tk.Label) and hasattr(w, "cmd") and str(w.cget("text")) == "Save"][0].cmd()
    tk.Misc.wait_window = lambda self, window: drive(window)
    mnu, i = entries(root, "Settings")[0]; mnu.invoke(i)
    assert cfg()["check_updates"] is False, cfg()
    assert not os.path.exists(os.path.join(data, "error.log")), open(os.path.join(data, "error.log")).read()
    # an error inside a window callback is logged, not lost
    root.after(10, lambda: 1 / 0)
    seen_note = False
    for _ in range(60):                     # poll: the status line can be rewritten by later events, so catch it while it shows
        pump(root, 0.05)
        seen_note = seen_note or any("error.log" in t for t in prog_text(root))
        if seen_note and os.path.exists(os.path.join(data, "error.log")): break
    log = open(os.path.join(data, "error.log")).read()
    assert "ZeroDivisionError" in log and "Library Sorter for Steam 1.0" in log
    assert seen_note
    root.destroy()
tk.Tk.mainloop = lambda self, n=0: run(self)
m.cmd_app(argparse.Namespace())
print("GUI step-4 tests OK")
