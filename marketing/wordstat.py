"""Сбор семантики под Яндекс.Директ через Wordstat API (Yandex Search API в AI Studio).

    cd marketing && ../backend/.venv/bin/python wordstat.py expand    # ключевые фразы
    cd marketing && ../backend/.venv/bin/python wordstat.py top "отдам даром"

────────────────────────────────────────────────────────────────────────────────────────────
ЗАЧЕМ КОДОМ, А НЕ РУКАМИ В ИНТЕРФЕЙСЕ

Список ключевых фраз пересобирается при каждом изменении гео и каждой новой кампании, а глазами
в вебе легко утащить в кампанию фразу-омоним. Так уже вышло дважды на этом же наборе:

  • «бесплатные вещи» — 1795/мес по Казани, выглядит как наша тема. Внутри «бесплатные вещи в
    роблокс» 1007 и «как получить бесплатные вещи в роблокс» 244. Это дети ищут скины в игре.
  • «ненужные вещи» — 5568/мес по Москве. Внутри «вывоз ненужных вещей» 2375 и «мос ру ненужные
    вещи» 560: человек хочет, чтобы ПРИЕХАЛИ И ЗАБРАЛИ, а не выкладывать самому. Это запрос к
    услуге вывоза (/zaberem), а не к приложению.

Оба прошли бы фильтр «по частотности» и оба сожгли бы бюджет. Поэтому здесь стоп-лист, и он
растёт по мере находок — а не живёт в чьей-то голове.

────────────────────────────────────────────────────────────────────────────────────────────
API

POST https://searchapi.api.cloud.yandex.net/v2/wordstat/{topRequests|dynamics|regions|getRegionsTree}
Заголовок `Authorization: Api-Key <ключ>`. Ключ — в `marketing/.env`, в git его нет и быть не
должно.

`folderId` в теле НЕ обязателен, хотя в статьях пишут обратное: Api-Key уже привязан к папке.
Проверено 2026-08-10 — запросы проходят без него.

`count` приходит СТРОКОЙ (protobuf int64 в JSON), приводить через int().
Регионы: поле называется `label`, а не `name`. Москва 213, Санкт-Петербург 2, Казань 43.

ЧАСТОТА — ЭТО ПОКАЗЫ В МЕСЯЦ по региону, без операторов Wordstat (`!`, `+`, `[]` API не умеет).

⚠️ КВОТА — 100 ЗАПРОСОВ В ЧАС (`search-api.wordstatRequestsPerHour`, HTTP 429). Выжигается
незаметно: ручная разведка по десятку фраз в трёх городах — это уже 30 вызовов. Отсюда две
вещи в коде: регионы уходят СПИСКОМ в один запрос (12 вызовов на прогон вместо 36) и ответы
кэшируются на диск. Повторный `expand` после правки стоп-листа не стоит ни одного запроса.
"""

from __future__ import annotations

import json
import pathlib
import sys
import time
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).parent
API = "https://searchapi.api.cloud.yandex.net/v2/wordstat"

# Гео MVP. Приложение работает в этих трёх городах — семантику собираем по ним же.
REGIONS = {"Москва": "213", "Санкт-Петербург": "2", "Казань": "43"}

# Затравки. Только те, что прошли проверку на интент вручную: человек хочет ОТДАТЬ вещь.
# Спрос на поиске — это сторона предложения, и для продукта с пустой лентой она и нужна.
SEEDS = (
    "отдам даром",
    "отдать вещи",
    "куда отдать вещи",
    "отдать вещи даром",
    "отдам вещи бесплатно",
    "вещи даром",
    "отдать одежду",
    "куда сдать одежду",
    "отдать ненужные вещи",
    "отдать детские вещи",
    "куда деть старую одежду",
    "отдам даром одежду",
)

# Слово в фразе → фразу выбрасываем. Каждая строка стоила отдельной находки, не «на всякий
# случай»; удалять что-то отсюда можно только вместе с проверкой в topRequests.
STOP = (
    # Roblox и игровое: «бесплатные вещи» тянет за собой весь этот пласт.
    "роблокс", "roblox", "робукс", "robux", "игр", "скин", "промокод", "донат", "стим", "steam",
    # Магазины и комиссионки: человек ищет, куда поехать ПОКУПАТЬ.
    "секонд", "хенд", "комиссион", "магазин", "адрес", "скидк", "график", "ассортимент",
    # Купля-продажа: мы про дарение (ст. 572 ГК), продажи в продукте нет вовсе.
    "куп", "продат", "продам", "продаж", "цена", "цены", "стоимост", "недорог", "дешев",
    "опт", "оптом", "прайс",
    # Не наши категории: продукт только про одежду (PRODUCT.md).
    "мебель", "диван", "холодильник", "техник", "стройматериал", "мусор", "хлам", "утилизац",
    "макулатур", "металлолом",
    # Вывоз и городские сервисы — это запрос к /zaberem, а не к приложению. В кампании на
    # услугу вывоза эта строка снимается ПЕРВОЙ.
    "вывоз", "мос ру", "мос.ру", "госуслуг",
    # Омонимия бренда: «свап двигателя» — 1104 запроса по трём городам.
    "двигател", "мотор", "акпп", "мкпп", "коробк", "файл", "валют", "крипт",
    # Мусор словоформ, замеченный в выдаче Wordstat.
    "вещий", "приняла", "принят", "душ",
)

# Города вне гео MVP: показ там всё равно не случится, а список замусоривают.
OTHER_CITIES = (
    "чистополь", "чистополе", "нижнекамск", "челны", "альметьевск", "зеленодольск", "бугульма",
    "новосибирск", "екатеринбург", "самар", "уфа", "пермь", "омск", "воронеж", "краснодар",
    "ростов", "волгоград", "сочи", "тюмен", "иркутск", "красноярск", "минск", "киев", "алматы",
)


def _key() -> str:
    env = dict(
        line.split("=", 1)
        for line in (HERE / ".env").read_text().splitlines()
        if line.strip() and not line.strip().startswith("#") and "=" in line
    )
    return env["YANDEX_WORDSTAT_TOKEN"].strip().strip('"').strip("'")


CACHE = HERE / ".wordstat-cache.json"


def _cache() -> dict:
    return json.loads(CACHE.read_text()) if CACHE.exists() else {}


def call(path: str, body: dict) -> dict:
    """Запрос с кэшем на диске. Кэш здесь не про скорость, а про квоту: при 100 запросах в час
    прогон, упавший на середине, иначе не перезапустить, пока не пройдёт час."""
    key = json.dumps([path, body], sort_keys=True, ensure_ascii=False)
    cache = _cache()
    if key in cache:
        return cache[key]

    req = urllib.request.Request(
        f"{API}/{path}",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Api-Key {_key()}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        body_text = e.read().decode()[:300]
        if e.code == 429:
            raise SystemExit(
                "Wordstat 429: кончилась часовая квота (100 запросов).\n"
                f"Уже собранное лежит в {CACHE.name} — повтори прогон через час, "
                "закэшированные фразы заново не запрашиваются."
            ) from e
        raise SystemExit(f"Wordstat {e.code}: {body_text}") from e

    cache[key] = data
    CACHE.write_text(json.dumps(cache, ensure_ascii=False))
    return data


def top(phrase: str, regions: list[str], n: int = 40) -> dict:
    """Регионы СПИСКОМ в один запрос, а не по одному: квота считает вызовы, а не города."""
    return call("topRequests", {"phrase": phrase, "numPhrases": n, "regions": regions})


def clean(phrase: str) -> bool:
    """Фраза годится в кампанию? Проверка по подстроке — Wordstat отдаёт словоформы, и точное
    совпадение по слову пропустило бы «роблоксе», «комиссионный», «продажи»."""
    p = phrase.lower()
    return not any(s in p for s in STOP) and not any(c in p for c in OTHER_CITIES)


def expand(per_seed: int = 40) -> list[tuple[str, int]]:
    """Затравки → длинный хвост по трём городам, отфильтрованный стоп-листом."""
    regions = list(REGIONS.values())
    merged: dict[str, int] = {}
    for seed in SEEDS:
        for row in top(seed, regions, per_seed).get("results", []):
            merged[row["phrase"]] = max(merged.get(row["phrase"], 0), int(row["count"]))
        time.sleep(0.2)  # вежливость: секундный лимит около 5–10 запросов
    return sorted(((p, c) for p, c in merged.items() if clean(p)), key=lambda kv: -kv[1])


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "expand"
    if cmd == "top":
        phrase = sys.argv[2]
        d = top(phrase, list(REGIONS.values()), 20)
        print(f"=== {phrase} · {', '.join(REGIONS)} · всего {d.get('totalCount')} ===")
        for r in d.get("results", []):
            print(f"  {int(r['count']):>7}  {r['phrase']}")
        return

    rows = expand()
    print(f"# {len(rows)} фраз · частота — показы в месяц по Москве, Питеру и Казани\n")
    for phrase, count in rows:
        print(f"{count:>7}  {phrase}")


if __name__ == "__main__":
    main()
