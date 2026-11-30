import os as _os, sys as _sys
_TESTS = _os.path.dirname(_os.path.abspath(__file__)); _ROOT = _os.path.dirname(_TESTS)
if _TESTS not in _sys.path: _sys.path.insert(0, _TESTS)
_SRC = _os.path.join(_ROOT, "sorter.py")
import importlib.util, os, sys, tempfile, json, time, argparse, urllib.request
src = _SRC
tmp = tempfile.mkdtemp()
steam = os.path.join(tmp, "Steam"); cloud = os.path.join(steam, "userdata", "123", "config", "cloudstorage")
os.makedirs(cloud)
def dumps(o): return json.dumps(o, separators=(",", ":"), ensure_ascii=False)
coll = {"key": "user-collections.c1", "timestamp": 1, "version": "1", "value": json.dumps({"id": "c1", "name": "[01] TEST", "added": [10, 20]})}
open(os.path.join(cloud, "cloud-storage-namespace-1.json"), "w").write(dumps([["user-collections.c1", coll]]))
open(os.path.join(cloud, "cloud-storage-namespace-3.json"), "w").write(dumps([]))
open(os.path.join(cloud, "cloud-storage-namespaces.json"), "w").write(dumps([["3", "0"]]))
data = os.path.join(tmp, "data")          # does not exist yet: a true first run
os.environ["LIBSORTER_DATA"] = data
def boom(*a, **k): raise OSError("network stubbed")
urllib.request.urlopen = boom
spec = importlib.util.spec_from_file_location("sorter_g2", src)
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
m.prepare_data_dir()
open(os.path.join(data, "library.json"), "w").write(json.dumps({"response": {"games": [{"appid": 10, "name": "Alpha"}, {"appid": 20, "name": "Beta"}]}}))
import tkinter as tk
from tkinter import ttk, messagebox
msgs = []
messagebox.showerror = lambda t, msg, **k: msgs.append(("err", msg))
messagebox.showinfo = lambda t, msg, **k: msgs.append(("info", msg))
real_sleep = time.sleep
driver = {"fn": None}
def walk(w, out=None):
    out = [] if out is None else out
    for c in w.winfo_children():
        out.append(c); walk(c, out)
    return out
def fake_wait_window(self, window):
    driver["fn"](window)
tk.Misc.wait_window = fake_wait_window
def parts(top):
    ws = walk(top)
    return ([w for w in ws if type(w) is tk.Entry], [w for w in ws if isinstance(w, ttk.Combobox)],
            {w.cget("text"): w for w in ws if isinstance(w, tk.Label) and hasattr(w, "cmd")}, [w for w in ws if isinstance(w, tk.Label)])
def setentry(e, text): e.delete(0, "end"); e.insert(0, text)
def cfg(): return json.load(open(os.path.join(data, "sorter_config.json")))
KEY = "0123456789abcdef0123456789ABCDEF"

def first_run(top):
    es, cbs, btns, labels = parts(top)
    assert "Welcome" in [l.cget("text") for l in labels]
    print("first-run region preselected:", cbs[1].get(), "| title:", top.title())
    assert "Save and start" in btns and "Quit" in btns
    setentry(es[0], steam); top.update()
    assert cbs[0].get() == "123", cbs[0].get()
    assert any("Found 1 Steam account" in str(l.cget("text")) for l in labels)
    # bad key is refused and the window stays open
    setentry(es[1], "abc"); cbs[1].set("Germany")
    btns["Save and start"].cmd()
    assert msgs and msgs[-1][0] == "err" and "32 letters" in msgs[-1][1] and top.winfo_exists()
    # a pasted link works too
    setentry(es[1], "https://api.steampowered.com/x/?key=" + KEY + "&steamid=1")
    btns["Save and start"].cmd()
    assert not top.winfo_exists()
driver["fn"] = first_run

def phase2(root):
    menu = [w for w in root.winfo_children() if isinstance(w, tk.Menu) and any(
        w.type(i) == "command" and w.entrycget(i, "label") == "Settings…" for i in range((w.index("end") if w.index("end") is not None else -1) + 1))][0]
    pricef = os.path.join(data, "prices.json")
    # unchanged region: prices stay
    open(pricef, "w").write('{"10":{"c":100,"o":100,"d":0,"cur":"EUR","t":1}}')
    def same(top):
        es, cbs, btns, labels = parts(top)
        assert top.title().endswith("settings") and cbs[1].get() == "Germany" and es[1].get() == KEY, (cbs[1].get(), es[1].get())
        assert "Save" in btns and "Cancel" in btns
        btns["Save"].cmd()
    driver["fn"] = same; menu.invoke(menu.index("Settings…"))
    assert os.path.exists(pricef), "prices must stay when the region is unchanged"
    # cancel changes nothing
    def cancel(top):
        es, cbs, btns, labels = parts(top); cbs[1].set("Japan"); btns["Cancel"].cmd()
    driver["fn"] = cancel; menu.invoke(menu.index("Settings…"))
    assert cfg()["price_cc"] == "de" and os.path.exists(pricef)
    # changed region: saved prices are dropped, key removed when emptied
    def change(top):
        es, cbs, btns, labels = parts(top); cbs[1].set("Japan"); setentry(es[1], ""); btns["Save"].cmd()
    driver["fn"] = change; menu.invoke(menu.index("Settings…"))
    assert not os.path.exists(pricef), "prices of the old region must be dropped"
    c = cfg(); assert c["price_cc"] == "jp" and "apikey" not in c and "steamid" not in c, c
    assert m.REGION["cc"] == "jp" and m.REGION["label"] == ""

def fake_mainloop(self, n=0):
    end = time.time() + 1.5
    while time.time() < end: self.update(); real_sleep(0.05)
    c = cfg()
    print("config after first run:", {k: (v if k != "apikey" else v[:4] + "…") for k, v in c.items()})
    assert c["steam"] == os.path.normpath(steam) and c["user"] == "123" and c["price_cc"] == "de"
    assert c["apikey"] == KEY and c["steamid"] == str(m.STEAMID64_BASE + 123)
    assert m.REGION["cc"] == "de"
    phase2(self)
    end = time.time() + 1.0
    while time.time() < end: self.update(); real_sleep(0.05)
    print("main window state:", self.state(), "| title:", self.title())
    self.destroy()
tk.Tk.mainloop = fake_mainloop
m.cmd_app(argparse.Namespace())
print("GUI step-2 tests OK")
