"""Спрос в Вордстате под гипотезу «дневник поездки → печатная фотокнига» (аналог Polarsteps).

Запуск из корня репо:
    backend/.venv/bin/python docs/research/travel-photobook-wordstat-2026-11-28/pull.py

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
    "1. Фотокнига о поездке": [
        "фотокнига путешествие", "фотокнига из путешествия", "фотокнига из отпуска",
        "фотокнига о поездке", "фотокнига отпуск", "фотоальбом путешествие",
        "фотокнига с картой", "фотокнига с картой маршрута", "travel book", "тревел бук",
        "трэвел бук", "книга о путешествии своими фото", "фотокнига поездка на море",
        "фотокнига год путешествий",
    ],
    "2. Фотокниги в целом": [
        "фотокнига", "заказать фотокнигу", "фотокнига онлайн", "сделать фотокнигу",
        "фотокнига в подарок", "фотокнига на новый год", "фотокнига года", "фотокнига для пары",
        "фотокнига на годовщину", "фотокнига из телефона", "фотокнига приложение",
        "фотокнига цена",
    ],
    "3. Дневник и трекер поездок": [
        "дневник путешествий", "дневник путешественника", "приложение дневник путешествий",
        "трекер путешествий", "приложение для путешествий маршрут", "записать маршрут поездки",
        "карта путешествий", "карта где я был", "отметить посещенные страны",
        "карта посещенных городов", "polarsteps", "поларстепс", "polarsteps на русском",
        "polarsteps аналог", "journi", "findpenguins",
    ],
    "4. Бренды фотокниг": [
        "периодика фотокнига", "periodica", "моментбук", "momentbook", "нетпринт фотокнига",
        "netprint", "мимибук", "кликбук", "фотобука",
    ],
    "5. Повод «после поездки»": [
        "что подарить после путешествия", "подарок путешественнику",
        "как сохранить воспоминания о поездке", "что сделать с фото из отпуска",
        "распечатать фото из отпуска",
    ],
}
REGIONAL = ("1.", "3.")  # кластеры с разбивкой по Москве, СПб и устройствам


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
    pool = [p for c, p in all_phrases if c[:2] in ("1.", "2.", "3.")]
    top10 = sorted((p for p in pool if p != "фотокнига"), key=lambda p: -base_n[p])[:10]
    c1_extra = [p for p in sorted(CLUSTERS["1. Фотокнига о поездке"], key=lambda p: -base_n[p])
                if p not in top10][:3]
    out["dynamics_set"] = {"top10": top10, "anchor": "фотокнига", "cluster1_extra": c1_extra}
    for p in ["фотокнига", *top10, *c1_extra]:
        d = call("dynamics", {"phrase": p, "period": "PERIOD_MONTHLY", "regions": [RU],
                              "fromDate": FROM, "toDate": TO})
        out["dynamics"][p] = d.get("results", [])
        print(f"  {len(out['dynamics'][p])} мес  {p}", flush=True)
    save(out)

    print("— Москва+МО, СПб+ЛО, мобильные (кластеры 1 и 3)", flush=True)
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
