"""Спрос в Вордстате по новым кластерам позиционирования фотокниги: пары, итоги года, друзья и
зумеры, «много фото в телефоне», переезд. Конвейер — тот же, что в travel-photobook-wordstat-2026-11-28.

Запуск из корня репо:
    backend/.venv/bin/python docs/research/photobook-positioning-wordstat-2026-11-28/pull.py

Wordstat API (Yandex Search API), ключ в marketing/.env. Квота 100 запросов в час: на 429 скрипт
ждёт и повторяет, ответы кэшируются в raw/wordstat-cache.json, поэтому прерванный прогон можно
перезапустить, и уже снятое повторно не запрашивается. Результат: raw/wordstat.json.

Операторы (кавычки, !) API принимает: проверено 28.11 на «фотокнига путешествие» — 476 база,
20 для "!фотокнига !путешествие".
"""

from __future__ import annotations

import json
import pathlib
import sys
import time
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "marketing"))
import wordstat  # noqa: E402  (только ради _key и адреса API)

CACHE = HERE / "raw" / "wordstat-cache.json"
OUT = HERE / "raw" / "wordstat.json"

RU, MSK, SPB = "225", "1", "10174"  # Россия; Москва и МО; СПб и ЛО
FROM, TO = "2024-11-01T00:00:00Z", "2026-10-31T00:00:00Z"  # 24 полных месяца

CLUSTERS: dict[str, list[str]] = {
    "1. Пары": [
        "фотокнига для любимого", "фотокнига для любимой", "фотокнига для парня",
        "фотокнига для девушки", "фотокнига на годовщину отношений", "фотокнига история любви",
        "книга нашей любви", "книга о нас", "фотокнига на 14 февраля",
        "подарок на 14 февраля фотокнига", "фотоальбом для пары", "подарок парню на годовщину",
        "подарок девушке на годовщину отношений",
    ],
    "2. Год": [
        "фотокнига за год", "итоги года фотокнига", "фотокнига 2026", "фотоальбом за год",
        "семейная фотокнига за год", "книга года", "фотокнига в подарок родителям",
        "подарок родителям на новый год фото",
    ],
    "3. Друзья и зумеры": [
        "фотодамп", "фото дамп", "печать фотодампа", "зин", "сделать зин", "фотозин",
        "фотокнига для подруги", "подарок подруге фотокнига", "фотокнига для друзей",
        "фотокнига о дружбе", "печать фото с мыльницы", "распечатать фото с цифровой мыльницы",
        "печать фото в стиле полароид",
    ],
    "4. Много фото в телефоне": [
        "много фото в телефоне что делать", "как разобрать фото в телефоне",
        "распечатать фото с телефона", "печать фото с телефона", "напечатать фото с айфона",
        "фотокнига из телефона за 5 минут", "приложение фотокнига автоматически", "фотокнига с ии",
        "нейросеть фотокнига",
    ],
    "5. Переезд": [
        "фотокнига переезд", "фотокнига жизнь за границей", "подарок на переезд", "книга о переезде",
    ],
}
REGIONAL = ("1.", "2.", "3.", "4.", "5.")  # разбивка по Москве, СПб и устройствам — для всех


def exact(phrase: str) -> str:
    return '"' + " ".join("!" + w for w in phrase.split()) + '"'


def _load() -> dict:
    return json.loads(CACHE.read_text()) if CACHE.exists() else {}


def call(path: str, body: dict) -> dict:
    key = json.dumps([path, body], sort_keys=True, ensure_ascii=False)
    cache = _load()
    if key in cache:
        return cache[key]
    req_body = json.dumps(body).encode()
    for attempt in range(40):
        req = urllib.request.Request(
            f"{wordstat.API}/{path}", data=req_body, method="POST",
            headers={"Authorization": f"Api-Key {wordstat._key()}",
                     "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=40) as resp:
                data = json.loads(resp.read().decode())
            break
        except urllib.error.HTTPError as e:
            if e.code == 429:
                print(f"  429, жду 5 мин ({time.strftime('%H:%M')})", flush=True)
                time.sleep(300)
                continue
            raise SystemExit(f"Wordstat {e.code}: {e.read().decode()[:300]} — {path} {body}")
        except OSError as e:  # таймауты и обрывы хоста Облака
            print(f"  сеть: {e}, повтор", flush=True)
            time.sleep(10 + attempt * 5)
    else:
        raise SystemExit(f"не достучался: {path} {body}")
    cache = _load()
    cache[key] = data
    CACHE.write_text(json.dumps(cache, ensure_ascii=False))
    time.sleep(0.3)
    return data


def top(phrase: str, region: str, n: int = 50, devices: list[str] | None = None) -> dict:
    body: dict = {"phrase": phrase, "numPhrases": n, "regions": [region]}
    if devices:
        body["devices"] = devices
    return call("topRequests", body)


def save(out: dict) -> None:
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1))


def main() -> None:
    out: dict = {"pulled_at": time.strftime("%Y-%m-%d"), "base": {}, "exact": {}, "msk": {},
                 "spb": {}, "mobile": {}, "dynamics": {}, "cluster": {}}
    all_phrases = [(c, p) for c, ps in CLUSTERS.items() for p in ps]
    for c, p in all_phrases:
        out["cluster"][p] = c

    print("— база, Россия (+ что ещё ищут и похожие)", flush=True)
    for c, p in all_phrases:
        d = top(p, RU, 50)
        out["base"][p] = d
        print(f"  {int(d.get('totalCount', 0)):>9}  {p}", flush=True)
    save(out)

    print("— точная, Россия", flush=True)
    for c, p in all_phrases:
        d = top(exact(p), RU, 5)
        out["exact"][p] = int(d.get("totalCount", 0))
        print(f"  {out['exact'][p]:>9}  {exact(p)}", flush=True)
    save(out)

    print("— динамика", flush=True)
    base_n = {p: int(out["base"][p].get("totalCount", 0)) for _, p in all_phrases}
    top12 = sorted((p for _, p in all_phrases), key=lambda p: -base_n[p])[:12]
    out["dynamics_set"] = {"top10": top12, "anchor": "фотокнига", "cluster1_extra": []}
    for p in ["фотокнига", *top12]:
        d = call("dynamics", {"phrase": p, "period": "PERIOD_MONTHLY", "regions": [RU],
                              "fromDate": FROM, "toDate": TO})
        out["dynamics"][p] = d.get("results", [])
        print(f"  {len(out['dynamics'][p])} мес  {p}", flush=True)
    save(out)

    print("— Москва+МО, СПб+ЛО, мобильные (все кластеры)", flush=True)
    for c, p in all_phrases:
        if not c.startswith(REGIONAL):
            continue
        out["msk"][p] = int(top(p, MSK, 5).get("totalCount", 0))
        out["spb"][p] = int(top(p, SPB, 5).get("totalCount", 0))
        out["mobile"][p] = int(top(p, RU, 5, ["DEVICE_PHONE", "DEVICE_TABLET"]).get("totalCount", 0))
        print(f"  мск {out['msk'][p]:>7}  спб {out['spb'][p]:>7}  моб {out['mobile'][p]:>7}  {p}",
              flush=True)
        save(out)

    save(out)
    print("готово", flush=True)


if __name__ == "__main__":
    main()
