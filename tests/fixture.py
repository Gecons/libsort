import importlib.util, json, os, sys, tempfile, shutil

def dumps(o): return json.dumps(o, separators=(",", ":"), ensure_ascii=False)

def load_module(src, data=None, name="sorter_t"):
    data = data or tempfile.mkdtemp()
    os.environ["LIBSORTER_DATA"] = data
    spec = importlib.util.spec_from_file_location(name, src)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    os.makedirs(data, exist_ok=True)
    return m

def ent(k, sa=None, ver=1, deleted=False):
    if deleted:
        return [str(k), {"key": str(k), "timestamp": 1, "is_deleted": True, "version": str(ver)}]
    return [str(k), {"key": str(k), "timestamp": 1, "value": json.dumps({"sa": sa}, separators=(",", ":")), "version": str(ver)}]

def make_steam(tmp, games=(10, 20, 30), ns3="default", nsv="default", ns1="default", user="123"):
    steam = os.path.join(tmp, "Steam"); cloud = os.path.join(steam, "userdata", user, "config", "cloudstorage")
    os.makedirs(cloud, exist_ok=True)
    coll = {"key": "user-collections.c1", "timestamp": 1, "version": "1",
            "value": json.dumps({"id": "c1", "name": "[01] TEST", "added": list(games)})}
    def put(name, val, default):
        if val is None: return
        v = default if val == "default" else val
        with open(os.path.join(cloud, name), "wb" if isinstance(v, bytes) else "w", **({} if isinstance(v, bytes) else {"encoding": "utf-8"})) as f:
            f.write(v if isinstance(v, (bytes, str)) else dumps(v))
    put("cloud-storage-namespace-1.json", ns1, [["user-collections.c1", coll]])
    put("cloud-storage-namespace-3.json", ns3, [ent(10, "001", 5), ent(20, "002", 6)])
    put("cloud-storage-namespaces.json", nsv, [[1, "3"], [3, "6"]])
    return steam, cloud
