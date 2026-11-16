"""Англоязычный спрос Google по тем же задачам (DataForSEO). Русского Google Ads не отдаёт,
поэтому берём США, Великобританию и мир как зеркало: структура спроса и тренды.

Ключ: DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD из /Users/bob/work/proptokenizer-promo/.env
(значения не печатаются). Запуск: python3 docs/research/audience-demand-2026-11-15/pull_dataforseo.py
Результат: raw/dfs_volume.json, raw/dfs_demography.json, raw/dfs_trends_ru.json, raw/dfs_cost.json.
"""

import base64
import json
import pathlib
import sys
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
RAW = HERE / "raw"
ENV = pathlib.Path("/Users/bob/work/proptokenizer-promo/.env")
creds = {}
for line in ENV.read_text().splitlines():
    if line.startswith("DATAFORSEO_") and "=" in line:
        k, v = line.split("=", 1)
        creds[k] = v.strip().strip('"').strip("'")
AUTH = base64.b64encode(f"{creds['DATAFORSEO_LOGIN']}:{creds['DATAFORSEO_PASSWORD']}".encode()).decode()
COST = 0.0


def post(path: str, payload: list) -> dict:
    global COST
    req = urllib.request.Request(
        f"https://api.dataforseo.com/v3/{path}", data=json.dumps(payload).encode(),
        headers={"Authorization": f"Basic {AUTH}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        d = json.loads(r.read())
    COST += float(d.get("cost") or 0)
    return d


GROUPS = {
    "A. What to wear": [
        "what to wear", "what to wear today", "what should i wear", "what should i wear today",
        "what to wear to work", "what to wear on a date", "what to wear on a first date",
        "what to wear to a wedding", "what to wear to an interview", "outfit ideas", "outfit of the day",
        "weather outfit", "what to wear in 50 degree weather", "what to wear in 60 degree weather",
        "nothing to wear", "outfit planner", "outfit generator", "ai outfit generator", "outfit maker",
        "outfit ideas for women", "outfit ideas for men",
    ],
    "B. Outfits and combos": [
        "how to style", "what to wear with jeans", "what to wear with a skirt", "color combinations for clothes",
        "outfit inspiration", "how to match clothes", "outfit builder",
    ],
    "C. Wardrobe": [
        "capsule wardrobe", "wardrobe app", "closet app", "digital closet", "digital wardrobe",
        "virtual closet", "closet organizer app", "wardrobe essentials", "closet clean out",
        "wardrobe planner", "clueless closet app", "outfit planner app", "wardrobe basics",
    ],
    "D. Stylist": [
        "personal stylist", "online stylist", "ai stylist", "ai fashion stylist", "virtual stylist",
        "stylist app", "personal styling service", "stitch fix", "ai personal stylist", "fashion stylist near me",
    ],
    "E. Try-on": [
        "virtual try on", "virtual try on clothes", "ai try on", "ai virtual try on", "try on clothes online",
        "ai clothes changer", "virtual fitting room", "try on clothes app", "ai outfit try on",
        "google virtual try on",
    ],
    "F. Typologies and signs": [
        "color analysis", "seasonal color analysis", "ai color analysis", "what season am i", "body type",
        "kibbe body type", "style quiz", "what is my style", "zodiac style", "zodiac outfits",
        "venus sign style", "moodboard", "fashion moodboard", "aesthetic quiz", "personal style",
    ],
    "G. Fashion and shopping": [
        "fashion trends", "what's in style", "fall fashion trends", "fashion app", "clothing app",
        "shopping app", "women's clothing",
    ],
    "H. Brands": [
        "whering", "acloset", "stylebook app", "indyx", "alta app", "cladwell", "combyne", "doppl",
        "style dna", "dressika", "daydream fashion",
    ],
}
ALL = [k for v in GROUPS.values() for k in v]
G_OF = {k: g for g, v in GROUPS.items() for k in v}

mode = sys.argv[1] if len(sys.argv) > 1 else "volume"

if mode == "volume":
    out = {}
    for name, loc in (("US", 2840), ("UK", 2826), ("WORLD", None)):
        task = {"keywords": ALL, "language_code": "en", "date_from": "2022-11-01", "search_partners": False}
        if loc:
            task["location_code"] = loc
        d = post("keywords_data/google_ads/search_volume/live", [task])
        t = d["tasks"][0]
        print(name, t["status_code"], t["status_message"], "items:", len(t.get("result") or []))
        rows = {}
        for r in t.get("result") or []:
            rows[r["keyword"]] = {
                "group": G_OF.get(r["keyword"]), "sv": r.get("search_volume"), "cpc": r.get("cpc"),
                "competition": r.get("competition"),
                "monthly": [(m["year"], m["month"], m["search_volume"]) for m in (r.get("monthly_searches") or [])],
            }
        out[name] = rows
    (RAW / "dfs_volume.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))

elif mode == "demography":
    # Клик-стрим DataForSEO Trends: пол и возраст по запросу. До 5 фраз в задаче.
    sets = {
        "US": (2840, [
            ["what to wear", "outfit ideas", "capsule wardrobe", "personal stylist", "virtual try on"],
            ["color analysis", "closet app", "ai stylist", "outfit planner", "zodiac style"],
            ["fashion trends", "style quiz", "kibbe body type", "ai outfit generator", "moodboard"],
        ]),
        "RU": (2643, [
            ["что надеть", "с чем носить", "капсульный гардероб", "стилист", "виртуальная примерочная"],
            ["цветотип", "базовый гардероб", "примерка онлайн", "тип фигуры", "мудборд"],
        ]),
    }
    out = {}
    for name, (loc, batches) in sets.items():
        for kws in batches:
            d = post("keywords_data/dataforseo_trends/demography/live",
                     [{"keywords": kws, "location_code": loc, "date_from": "2025-11-01", "date_to": "2026-10-31"}])
            t = d["tasks"][0]
            print(name, kws[0], t["status_code"], t["status_message"])
            out.setdefault(name, []).append({"keywords": kws, "result": t.get("result")})
    (RAW / "dfs_demography.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))

elif mode == "trends_ru":
    # Google Trends по русским фразам в России: относительный интерес за 5 лет.
    batches = [
        ["что надеть", "с чем носить", "капсульный гардероб", "базовый гардероб", "цветотип"],
        ["виртуальная примерочная", "примерка онлайн", "стилист онлайн", "ии стилист", "приложение для гардероба"],
    ]
    out = []
    for kws in batches:
        d = post("keywords_data/google_trends/explore/live",
                 [{"keywords": kws, "location_code": 2643, "language_code": "ru",
                   "date_from": "2021-11-01", "date_to": "2026-10-31", "type": "web"}])
        t = d["tasks"][0]
        print(kws[0], t["status_code"], t["status_message"])
        out.append({"keywords": kws, "result": t.get("result")})
    (RAW / "dfs_trends_ru.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))

print(f"cost this run: ${COST:.4f}")
cost_file = RAW / "dfs_cost.json"
log = json.loads(cost_file.read_text()) if cost_file.exists() else []
log.append({"mode": mode, "cost": round(COST, 4)})
cost_file.write_text(json.dumps(log))
