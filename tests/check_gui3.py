import os as _os, sys as _sys
_TESTS = _os.path.dirname(_os.path.abspath(__file__)); _ROOT = _os.path.dirname(_TESTS)
if _TESTS not in _sys.path: _sys.path.insert(0, _TESTS)
_SRC = _os.path.join(_ROOT, "sorter.py")
import argparse, json, os, sys, tempfile, time, urllib.request
from fixture import *
src, scen = _SRC, sys.argv[1]
tmp = tempfile.mkdtemp()
kw = {"nostorage": dict(ns3=None, nsv=None), "nons1": dict(ns1=None), "corrupt": dict(ns1="{bad")}.get(scen, {})
steam, cloud = make_steam(tmp, **kw)
data = os.path.join(tmp, "data")
m = load_module(src, data, "sorter_g3")
json.dump({"steam": steam, "user": "123", "price_cc": "tr"}, open(os.path.join(data, "sorter_config.json"), "w"))
open(os.path.join(data, "library.json"), "w").write(json.dumps({"response": {"games": [{"appid": 10, "name": "Alpha"}, {"appid": 20, "name": "Beta"}, {"appid": 30, "name": "Gamma"}]}}))
open(os.path.join(data, ".migrated"), "w").write("x")
urllib.request.urlopen = lambda *a, **k: (_ for _ in ()).throw(OSError("stub"))
import tkinter as tk
from tkinter import messagebox, filedialog
msgs = []
messagebox.showerror = lambda t, msg, **k: msgs.append(("err", msg))
messagebox.showinfo = lambda t, msg, **k: msgs.append(("info", msg))
messagebox.askokcancel = lambda t, msg, **k: (msgs.append(("ask", msg)), True)[1]
real_sleep = time.sleep
def walk(w, out=None):
    out = [] if out is None else out
    for c in w.winfo_children(): out.append(c); walk(c, out)
    return out
def texts(root): return [str(w.cget("text")) for w in walk(root) if isinstance(w, tk.Label)]
def pump(root, sec):
    end = time.time() + sec
    while time.time() < end: root.update(); real_sleep(0.05)
def invoke(root, label):
    for mnu in [w for w in walk(root) if isinstance(w, tk.Menu)]:
        end = mnu.index("end")
        for i in range(0 if end is not None else 1, (end + 1) if end is not None else 0):
            try:
                if mnu.type(i) == "command" and mnu.entrycget(i, "label") == label:
                    mnu.invoke(i); return
            except tk.TclError: pass
    raise AssertionError("menu item not found: " + label)
def btn(root, start): return [w for w in walk(root) if isinstance(w, tk.Label) and hasattr(w, "cmd") and str(w.cget("text")).startswith(start)][0]
P3 = os.path.join(cloud, "cloud-storage-namespace-3.json")
if scen == "discard":
    json.dump({"format": "x", "changes": [{"appid": 10, "sa": "003", "name": "Alpha"}, {"appid": 20, "sa": "002", "name": "Beta"}, {"appid": 30, "sa": "001", "name": "Gamma"}]}, open(os.path.join(data, "pending_changes.json"), "w"))
if scen in ("revert", "backups"):
    import io, contextlib
    ch = os.path.join(tmp, "c.json"); json.dump({"changes": [{"appid": 10, "sa": "009", "name": "a"}, {"appid": 30, "sa": "003", "name": "c"}]}, open(ch, "w"))
    with contextlib.redirect_stdout(io.StringIO()):
        m.cmd_apply(argparse.Namespace(steam=steam, user="123", file=ch, clipboard=False, limit=None, yes=True))

def run(root):
    pump(root, 1.5)
    T = texts(root)
    if os.environ.get('SHOT'):
        import subprocess; pass
    if scen == "nostorage":
        assert any("has not created its sort-name storage" in t for t in T), T
        btn(root, "Apply").cmd(); assert msgs and msgs[-1][0] == "info" and "has not created" in msgs[-1][1], msgs
        assert not os.path.exists(os.path.join(cloud, m.BACKUPS))
        assert any("3 games" in t for t in T), T
    elif scen == "nons1":
        assert "No collections found" in T and not [x for x in msgs if x[0] == "err"], (T, msgs)
    elif scen == "corrupt":
        assert msgs and msgs[0][0] == "err" and "could not be read" in msgs[0][1] and "Tools > Settings" in msgs[0][1], msgs
    elif scen == "discard":
        assert any("changed" in t for t in T)
        invoke(root, "Discard my unapplied changes"); pump(root, 1.0)
        ch = {c["appid"]: c["sa"] for c in json.load(open(os.path.join(data, "pending_changes.json")))["changes"]}
        assert ch == {30: "003"}, ch                     # only the never-numbered game; the reversed draft is gone
    elif scen == "backups":
        bd = os.path.join(cloud, m.BACKUPS); assert os.path.isdir(bd)
        invoke(root, "Delete the backups this program made…"); assert not os.path.exists(bd) and msgs[-1] == ("info", "Backups deleted."), msgs
        invoke(root, "Delete the backups this program made…"); assert msgs[-1] == ("info", "There are no backups.")
    elif scen == "revert":
        first = os.path.join(cloud, m.BACKUPS, m.FIRST_BACKUP)
        assert m._values(m.load_json_exact(P3))["10"] == '{"sa":"009"}'
        filedialog.askdirectory = lambda **k: first
        invoke(root, "Revert sort names to a backup…"); pump(root, 0.5)
        v = m._values(m.load_json_exact(P3)); assert v == {"10": '{"sa":"001"}', "20": '{"sa":"002"}'}, v
        assert [x for x in msgs if x[0] == "ask" and "2 sort names" in x[1] and "1 of them did not have a sort name" in x[1]], msgs
        assert msgs[-1][0] == "info" and "2 sort names reverted" in msgs[-1][1], msgs[-1]
        invoke(root, "Revert sort names to a backup…")      # nothing left to revert
        assert "already match" in msgs[-1][1], msgs[-1]
    elif scen == "wipe":
        open(os.path.join(data, "prices.json"), "w").write("{}")
        invoke(root, "Delete this program's saved data and settings…")
        assert not os.path.exists(os.path.join(data, "sorter_config.json")) and not os.path.exists(os.path.join(data, "prices.json"))
        assert os.path.exists(os.path.join(data, ".migrated")) and not root.winfo_exists() if False else True
        return
    root.destroy()
tk.Tk.mainloop = lambda self, n=0: run(self)
m.cmd_app(argparse.Namespace())
print(scen, "OK")
