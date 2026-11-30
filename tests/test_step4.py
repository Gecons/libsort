import os as _os, sys as _sys
_TESTS = _os.path.dirname(_os.path.abspath(__file__)); _ROOT = _os.path.dirname(_TESTS)
if _TESTS not in _sys.path: _sys.path.insert(0, _TESTS)
_SRC = _os.path.join(_ROOT, "sorter.py")
import json, os, sys, tempfile, time, io, urllib.error
from fixture import *
src = _SRC
data = tempfile.mkdtemp()
m = load_module(src, data, "sorter_s4")
assert m.APP_VERSION == "1.0"
# version compare
pv = m.parse_version
assert pv("v1.10") > pv("1.9") and pv("1.0.1") > pv("1.0") and pv("1.0") == pv("v1.0") and pv("2") > pv("1.99.9") and pv("") == (0,) and pv("nightly") == (0,)
# update check
class R:
    def __init__(s, o): s.b = json.dumps(o).encode()
    def read(s, *a): return s.b
    def __enter__(s): return s
    def __exit__(s, *a): pass
import urllib.request
m.GITHUB_REPO = "OWNER/libsort"
assert m.fetch_latest_release()[2] == "the update check is not set up in this copy"      # placeholder repo: off, no network
m.GITHUB_REPO = "me/libsort"
seen = {}
def ok(req, timeout=0):
    seen["url"], seen["ua"] = req.full_url, req.get_header("User-agent")
    return R({"tag_name": "v1.2", "html_url": "https://github.com/me/libsort/releases/tag/v1.2"})
urllib.request.urlopen = ok
assert m.fetch_latest_release() == ("1.2", "https://github.com/me/libsort/releases/tag/v1.2", "") and seen["url"].endswith("/repos/me/libsort/releases/latest") and "LibrarySorter/1.0" == seen["ua"]
urllib.request.urlopen = lambda *a, **k: R({"tag_name": "v1.3", "html_url": "http://evil.example/x"})
assert m.fetch_latest_release()[1] == "https://github.com/me/libsort/releases/latest"      # only github.com links are trusted
def e404(*a, **k): raise urllib.error.HTTPError("u", 404, "nf", {}, None)
urllib.request.urlopen = e404; assert m.fetch_latest_release() == (None, None, "no release published yet")
def e403(*a, **k): raise urllib.error.HTTPError("u", 403, "rl", {}, None)
urllib.request.urlopen = e403; assert m.fetch_latest_release()[2] == "HTTP 403"
def net(*a, **k): raise OSError("offline")
urllib.request.urlopen = net; assert m.fetch_latest_release()[0] is None
urllib.request.urlopen = lambda *a, **k: R({"nope": 1}); assert m.fetch_latest_release()[2] == "unexpected answer"
urllib.request.urlopen = lambda *a, **k: R([1, 2]); assert m.fetch_latest_release()[2] == "unexpected answer"
# error log
m.log_error("boom"); assert "boom" in open(os.path.join(data, "error.log")).read() and "1.0" in open(os.path.join(data, "error.log")).read()
open(os.path.join(data, "error.log"), "w").write("x" * 250000); m.log_error("again")
assert os.path.exists(os.path.join(data, "error.log.old")) and os.path.getsize(os.path.join(data, "error.log")) < 1000
assert m.wipe_data_dir() >= 2 and not os.path.exists(os.path.join(data, "error.log"))
# portable mode + frozen paths
os.environ.pop("LIBSORTER_DATA")
here = tempfile.mkdtemp(); open(os.path.join(here, "portable.txt"), "w").write("x")
m.HERE = here; assert m.default_data_dir() == os.path.join(here, "data")
os.remove(os.path.join(here, "portable.txt")); assert "LibrarySorter" in m.default_data_dir() and not m.default_data_dir().startswith(here)
os.environ["LIBSORTER_DATA"] = data
print("STEP 4 UNIT TESTS OK")
