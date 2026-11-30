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
coll = {"key": "user-collections.c1", "timestamp": 1, "version": "1", "value": json.dumps({"id": "c1", "name": "[01] TEST", "added": [10, 20, 30]})}
open(os.path.join(cloud, "cloud-storage-namespace-1.json"), "w").write(dumps([["user-collections.c1", coll]]))
open(os.path.join(cloud, "cloud-storage-namespace-3.json"), "w").write(dumps([]))
open(os.path.join(cloud, "cloud-storage-namespaces.json"), "w").write(dumps([["3", "0"]]))
data = os.path.join(tmp, "data"); os.makedirs(data)
open(os.path.join(data, "sorter_config.json"), "w").write(json.dumps({"steam": steam, "user": "123"}))
open(os.path.join(data, "library.json"), "w").write(json.dumps({"response": {"games": [{"appid": 10, "name": "Alpha"}, {"appid": 20, "name": "Beta"}, {"appid": 30, "name": "Gamma"}]}}))
os.environ["LIBSORTER_DATA"] = data
def boom(*a, **k): raise OSError("network stubbed")
urllib.request.urlopen = boom
spec = importlib.util.spec_from_file_location("sorter_g", src)
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
m.prepare_data_dir()
import tkinter as tk
real_sleep = time.sleep
seen = {}
def fake_mainloop(self, n=0):
    end = time.time() + 2.5
    while time.time() < end:
        self.update(); real_sleep(0.05)
    seen["title"] = self.title()
    texts = []
    def walk(w):
        for c in w.winfo_children():
            try: texts.append(c.cget("text"))
            except Exception: pass
            walk(c)
    walk(self)
    seen["texts"] = texts
    self.destroy()
tk.Tk.mainloop = fake_mainloop
m.cmd_app(argparse.Namespace())
print("title:", seen["title"])
print("has header:", "LIBRARY SORTER" in seen["texts"], "| old name present:", any("SORT NAME DESK" in str(t) for t in seen["texts"]))
print("count text:", [t for t in seen["texts"] if "games" in str(t)])
print("apply button:", [t for t in seen["texts"] if "Apply" in str(t) or "Nothing" in str(t)])
print("files in data:", sorted(os.listdir(data)))
assert seen["title"] == "Library Sorter for Steam"
assert "pending_changes.json" in os.listdir(data), "draft should be written to the data folder"
assert not os.path.exists(os.path.join(os.path.dirname(os.path.abspath(src)), "pending_changes.json"))
print("GUI smoke test OK")
