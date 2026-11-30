import os as _os, sys as _sys
_TESTS = _os.path.dirname(_os.path.abspath(__file__)); _ROOT = _os.path.dirname(_TESTS)
if _TESTS not in _sys.path: _sys.path.insert(0, _TESTS)
_SRC = _os.path.join(_ROOT, "sorter.py")
import argparse, json, os, sys, tempfile, shutil, time
from fixture import *
src = _SRC
m = load_module(src)
def apply_changes(steam, changes, user="123"):
    tmp = tempfile.mkdtemp(); f = os.path.join(tmp, "c.json")
    json.dump({"changes": [{"appid": a, "sa": sa, "name": str(a)} for a, sa in changes]}, open(f, "w"))
    ns = argparse.Namespace(steam=steam, user=user, file=f, clipboard=False, limit=None, yes=True)
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        m.cmd_apply(ns)
    return buf.getvalue()
def exits(fn, *a):
    try: fn(*a)
    except SystemExit as e: return str(e.code)
    raise AssertionError("expected SystemExit")

# --- 1. no sort-name storage at all: clear message, nothing created
tmp = tempfile.mkdtemp(); steam, cloud = make_steam(tmp, ns3=None, nsv=None)
msg = exits(apply_changes, steam, [(10, "001")])
assert "has not created its sort-name storage" in msg, msg
assert not os.path.exists(os.path.join(cloud, "cloud-storage-namespace-3.json")) and not os.path.exists(os.path.join(cloud, m.BACKUPS))
assert m.sort_storage_ready(cloud) is False
# --- 2. file there but the counter for namespace 3 missing
tmp = tempfile.mkdtemp(); steam, cloud = make_steam(tmp, nsv=[[1, "3"]])
assert "has not created" in exits(apply_changes, steam, [(10, "009")]) and m.sort_storage_ready(cloud) is False
# --- 3. empty sort-name file (no entries yet) works, versions start above the counter
tmp = tempfile.mkdtemp(); steam, cloud = make_steam(tmp, ns3=[], nsv=[[1, "3"], [3, "0"]])
assert m.sort_storage_ready(cloud)
out = apply_changes(steam, [(10, "001"), (20, "002")])
d3 = m.load_json_exact(os.path.join(cloud, "cloud-storage-namespace-3.json"))
assert [e["version"] for k, e in d3] == ["1", "2"], d3
assert os.path.isdir(os.path.join(cloud, m.BACKUPS, m.FIRST_BACKUP))
# --- 4. check command no longer dies on an empty file
m.cmd_check(argparse.Namespace(steam=steam, user="123"))
# --- 5. first_backup survives pruning; backups are exact copies
tmp = tempfile.mkdtemp(); steam, cloud = make_steam(tmp)
orig3 = open(os.path.join(cloud, "cloud-storage-namespace-3.json"), "rb").read()
origns = open(os.path.join(cloud, "cloud-storage-namespaces.json"), "rb").read()
for i in range(9):
    apply_changes(steam, [(10, f"{i + 100:03d}"), (50 + i, "007")])
    time.sleep(1.05)
bd = os.path.join(cloud, m.BACKUPS)
names = sorted(os.listdir(bd)); print("backups kept:", names)
assert m.FIRST_BACKUP in names and len([n for n in names if n != m.FIRST_BACKUP]) == m.KEEP
assert open(os.path.join(bd, m.FIRST_BACKUP, "cloud-storage-namespace-3.json"), "rb").read() == orig3
assert open(os.path.join(bd, m.FIRST_BACKUP, "cloud-storage-namespaces.json"), "rb").read() == origns
# --- 6. revert to first_backup: changed value restored, new games lose their sort name, versions only go up
p3 = os.path.join(cloud, "cloud-storage-namespace-3.json"); pns = os.path.join(cloud, "cloud-storage-namespaces.json")
before_top = m.top_version(m.load_json_exact(p3))
plan = m.plan_revert(cloud, os.path.join(bd, m.FIRST_BACKUP))
print("plan size:", len(plan), "| sample:", plan[:2])
assert ("10", json.dumps({"sa": "108"}, separators=(",", ":")), json.dumps({"sa": "001"}, separators=(",", ":"))) in plan
n, removed, undo = m.revert_to_backup(cloud, os.path.join(bd, m.FIRST_BACKUP))
assert n == len(plan) and removed == 9 and os.path.isdir(undo), (n, removed)
d3 = m.load_json_exact(p3)                       # still byte-exact for Steam's format
vals = m._values(d3)
assert vals == {"10": '{"sa":"001"}', "20": '{"sa":"002"}'}, vals
assert m.top_version(d3) == before_top + n
assert [i for i in json.loads(open(pns).read()) if i[0] == 3][0][1] == str(before_top + n)
dele = [e for k, e in d3 if "value" not in e]
assert len(dele) == 9 and all(e["is_deleted"] is True for e in dele)
# reverting again is a no-op; reverting the revert (undo) brings the changes back
assert m.revert_to_backup(cloud, os.path.join(bd, m.FIRST_BACKUP)) == (0, 0, None)
m.revert_to_backup(cloud, undo)
assert m._values(m.load_json_exact(p3))["10"] == '{"sa":"108"}'
# --- 7. deletion entries copy the shape of Steam's own deletion entry when the file has one
tmp = tempfile.mkdtemp()
steam, cloud = make_steam(tmp, ns3=[ent(10, "001", 5), ["77", {"key": "77", "timestamp": 3, "is_deleted": True, "version": "4", "extra": 1}]])
apply_changes(steam, [(30, "003")]); first = os.path.join(cloud, m.BACKUPS, m.FIRST_BACKUP)
m.revert_to_backup(cloud, first)
d3 = dict(m.load_json_exact(os.path.join(cloud, "cloud-storage-namespace-3.json")))
assert d3["30"].get("extra") == 1 and d3["30"]["is_deleted"] is True and "value" not in d3["30"], d3["30"]
# --- 8. not a backup folder / unreadable backup
bad = tempfile.mkdtemp()
assert "not one of this program's backups" in exits(m.plan_revert, cloud, bad)
open(os.path.join(bad, "cloud-storage-namespace-3.json"), "w").write("{nope")
assert "could not be read" in exits(m.plan_revert, cloud, bad)
# --- 9. wipe_data_dir
for n_ in ("sorter_config.json", "prices.json", "x.tmp"): pass
for n_ in ("sorter_config.json", "prices.json", "pending_changes.json", "keep_me.txt"):
    open(os.path.join(m.DATA, n_), "w").write("x")
os.makedirs(os.path.join(m.DATA, "applied")); open(os.path.join(m.DATA, "applied", "a.json"), "w").write("{}")
cnt = m.wipe_data_dir()
left = sorted(os.listdir(m.DATA)); print("left after wipe:", left, "| removed:", cnt)
assert left == [".migrated", "keep_me.txt"] and cnt == 4
# --- 10. odd collection data does not crash the model
d1 = [["user-collections.a", {"value": "{bad", "version": "1"}], ["user-collections.b", {"value": "[1,2]"}],
      ["user-collections.c", {"value": json.dumps({"name": "OK", "added": [5, 6]})}], ["user-collections.d", {"value": json.dumps({"name": "Bad", "added": ["x"]})}],
      ["other", {"value": "{}"}]]
assert m.collection_ids(d1) == [5, 6]
cats = m.build_model(d1, [], [], {}, {})
assert [c["name"] for c in cats] == ["OK"] and [g["id"] for g in cats[0]["games"]] == ["5", "6"]
print("STEP 3 UNIT TESTS OK")
