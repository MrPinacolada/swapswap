"""Карточки приложений-конкурентов в Google Play и App Store (DataForSEO app_data).
python3 pull_apps.py post  -> ставит задачи;  python3 pull_apps.py get -> забирает в raw/dfs_apps.json"""
import base64, json, pathlib, sys, urllib.request
HERE = pathlib.Path(__file__).resolve().parent; RAW = HERE / "raw"
creds = {}
for line in pathlib.Path("/Users/bob/work/proptokenizer-promo/.env").read_text().splitlines():
    if line.startswith("DATAFORSEO_") and "=" in line:
        k, v = line.split("=", 1); creds[k] = v.strip().strip('"').strip("'")
AUTH = base64.b64encode(f"{creds['DATAFORSEO_LOGIN']}:{creds['DATAFORSEO_PASSWORD']}".encode()).decode()
def call(path, payload=None):
    req = urllib.request.Request(f"https://api.dataforseo.com/v3/{path}",
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Authorization": f"Basic {AUTH}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r: return json.loads(r.read())
KW = ["whering", "acloset", "indyx", "alta daily ai stylist", "cladwell", "combyne", "style dna", "pureple",
      "smart closet", "getwardrobe", "stylebook", "dressika", "lamoda", "daydream shopping", "openwardrobe", "doji try on"]
mode = sys.argv[1]
if mode == "post":
    ids = {}; cost = 0
    for store in ("google", "apple"):
        d = call(f"app_data/{store}/app_searches/task_post",
                 [{"keyword": k, "location_code": 2840, "language_code": "en", "depth": 10, "tag": k} for k in KW])
        cost += d.get("cost") or 0
        ids[store] = [(t.get("data", {}).get("tag"), t["id"], t["status_code"]) for t in d["tasks"]]
        print(store, d["status_code"], len(d["tasks"]), [t["status_message"] for t in d["tasks"][:1]])
    (RAW / "dfs_app_tasks.json").write_text(json.dumps(ids)); print("cost", cost)
else:
    ids = json.loads((RAW / "dfs_app_tasks.json").read_text()); out = {}; pending = 0
    for store, tasks in ids.items():
        for kw, tid, _ in tasks:
            d = call(f"app_data/{store}/app_searches/task_get/advanced/{tid}")
            t = d["tasks"][0]; res = t.get("result")
            if not res: pending += 1; continue
            out.setdefault(store, {})[kw] = [
                {x: it.get(x) for x in ("app_id", "title", "rating", "reviews_count", "installs", "installs_count", "developer", "price", "is_free", "released_date", "last_update_date", "genre")}
                for it in (res[0].get("items") or [])[:5]]
    (RAW / "dfs_apps.json").write_text(json.dumps(out, ensure_ascii=False, indent=1)); print("pending", pending, {s: len(v) for s, v in out.items()})
