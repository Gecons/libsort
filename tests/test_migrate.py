import os as _os, sys as _sys
_TESTS = _os.path.dirname(_os.path.abspath(__file__)); _ROOT = _os.path.dirname(_TESTS)
if _TESTS not in _sys.path: _sys.path.insert(0, _TESTS)
_SRC = _os.path.join(_ROOT, "sorter.py")
import importlib.util, os, sys, tempfile, shutil, json
src = _SRC
tmp = tempfile.mkdtemp()
script_dir = os.path.join(tmp, "old"); data = os.path.join(tmp, "appdata", "LibrarySorter")
os.makedirs(script_dir)
shutil.copy(src, os.path.join(script_dir, "sorter.py"))
for n, c in {"sorter_config.json": '{"steam":"D:/S","user":"1"}', "reviews.json": '{"10":{"pos":1,"tot":2,"t":1}}',
             "prices.json": "{}", "no_store_page.json": '{"5":"x"}'}.items():
    open(os.path.join(script_dir, n), "w").write(c)
os.makedirs(os.path.join(script_dir, "applied")); open(os.path.join(script_dir, "applied", "changes_20260101_000000.json"), "w").write("{}")
os.environ["LIBSORTER_DATA"] = data
spec = importlib.util.spec_from_file_location("sorter_t", os.path.join(script_dir, "sorter.py"))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
assert m.DATA == data and m.CONFIG_PATH == os.path.join(data, "sorter_config.json")
assert m.REVIEWSPATH.startswith(data) and m.PRICESPATH.startswith(data) and m.PENDING.startswith(data)
c1 = m.prepare_data_dir()
print("first run copied:", c1)
assert set(c1) == {"sorter_config.json", "reviews.json", "prices.json", "no_store_page.json", "applied/"}
assert json.load(open(m.CONFIG_PATH))["user"] == "1"
assert os.path.isfile(os.path.join(script_dir, "reviews.json")), "originals must stay"
# user deletes a data file (e.g. 'forget no store marks'): must NOT come back from the old copy
os.remove(m.NOSTOREPATH)
assert m.prepare_data_dir() == [] and not os.path.exists(m.NOSTOREPATH)
# existing data is never overwritten
shutil.rmtree(data); os.makedirs(data); open(os.path.join(data, "reviews.json"), "w").write('{"keep":"me"}')
assert "reviews.json" not in m.prepare_data_dir() and json.load(open(m.REVIEWSPATH)) == {"keep": "me"}
# fresh install (nothing next to the script) just creates the folder
shutil.rmtree(data); os.remove(os.path.join(script_dir, "sorter_config.json"))
for n in os.listdir(script_dir):
    p = os.path.join(script_dir, n)
    if n != "sorter.py": shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
assert m.prepare_data_dir() == [] and os.path.isdir(data)
print("migration tests OK")
