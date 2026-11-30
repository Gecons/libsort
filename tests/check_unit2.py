import os as _os, sys as _sys
_TESTS = _os.path.dirname(_os.path.abspath(__file__)); _ROOT = _os.path.dirname(_TESTS)
if _TESTS not in _sys.path: _sys.path.insert(0, _TESTS)
_SRC = _os.path.join(_ROOT, "sorter.py")
import importlib.util, os, sys, tempfile
os.environ["LIBSORTER_DATA"] = tempfile.mkdtemp()
spec = importlib.util.spec_from_file_location("s2", _SRC); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
# guess_region
import locale
for loc, want in [("tr_TR", "tr"), ("en_US", "us"), ("de-DE", "de"), ("zh-Hans-CN", "cn"), ("sr-Latn-RS", "rs"), ("English_United States", "us"), ("", "us"), (None, "us")]:
    locale.getlocale = lambda *a, l=loc: (l, "x")
    assert m.guess_region() == want, (loc, m.guess_region())
# set_region / label
m.set_region("tr"); assert m.REGION == {"cc": "tr", "label": "MENA"}
m.set_region(" DE "); assert m.REGION == {"cc": "de", "label": ""}
m.set_region(None); assert m.REGION["cc"] == "tr"
# every region code is unique, lower-case, 2 letters
codes = [c for _, c in m.STORE_REGIONS]; assert len(codes) == len(set(codes)) and all(len(c) == 2 and c.islower() for c in codes)
# appdetails url uses region
seen = {}
class R:
    def __init__(s, b): s.b = b
    def read(s): return s.b
    def __enter__(s): return s
    def __exit__(s, *a): pass
import urllib.request, json
def fake(req, timeout=0):
    seen["url"] = req.full_url
    return R(json.dumps({"1": {"success": True, "data": {"price_overview": {"currency": "EUR", "initial": 5999, "final": 2999, "discount_percent": 50, "initial_formatted": "59,99€", "final_formatted": "29,99€"}}},
                         "2": {"success": True, "data": {"price_overview": {"currency": "EUR", "initial": 1000, "final": 1000, "discount_percent": 0, "initial_formatted": "", "final_formatted": "10,00€"}}},
                         "3": {"success": True, "data": {"price_overview": {"currency": "USD", "initial": 500, "final": 500, "discount_percent": 0}}},
                         "4": {"success": True, "data": []}, "5": {"success": False}}).encode())
urllib.request.urlopen = fake
m.set_region("de")
out, why = m.fetch_prices([1, 2, 3, 4, 5])
assert "cc=de" in seen["url"], seen["url"]
assert out["1"]["f"] == "59,99€" and out["1"]["o"] == 5999 and out["2"]["f"] == "10,00€" and "f" not in out["3"]
assert out["4"] == {"check": 1} and out["5"] == {"na": 1}
print("unit tests OK", out["1"])
