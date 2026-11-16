"""Спрос в Яндексе по задачам, которые закрывает SWAP 2.0 (вся Россия, регион 225).

Запуск из корня репо: backend/.venv/bin/python docs/research/audience-demand-2026-11-15/pull_wordstat.py
Ключ Wordstat API в marketing/.env. Квота 100 запросов в час; ответы кэшируются в raw/wordstat-cache.json,
повторный запуск закэшированное не запрашивает. Результат: raw/wordstat.json.
"""

import json
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "marketing"))
import wordstat  # noqa: E402

wordstat.CACHE = HERE / "raw" / "wordstat-cache.json"
RU = ["225"]
_raw_call = wordstat.call


def call(path: str, body: dict) -> dict:
    """Соединение с хостом Яндекс Облака рвётся по таймауту: до 6 попыток с паузой."""
    for attempt in range(6):
        try:
            return _raw_call(path, body)
        except OSError as e:  # URLError и TimeoutError
            print(f"  повтор {attempt + 1}: {e}", flush=True)
            time.sleep(5 + attempt * 5)
    raise SystemExit(f"Wordstat недоступен: {path} {body.get('phrase')}")


GROUPS: dict[str, list[str]] = {
    "A. Что надеть": [
        "что надеть", "что надеть сегодня", "что надеть по погоде", "что надеть на работу",
        "что надеть на свидание", "что надеть на свадьбу", "что надеть на корпоратив",
        "что надеть на новый год", "в чем пойти", "как одеться", "нечего надеть",
    ],
    "B. Образы и сочетания": [
        "с чем носить", "образы одежда", "подобрать образ", "собрать образ", "лук одежда",
        "сочетание цветов в одежде", "как сочетать одежду",
    ],
    "C. Гардероб": [
        "капсульный гардероб", "базовый гардероб", "разбор гардероба", "приложение для гардероба",
        "гардероб приложение", "цифровой гардероб", "виртуальный гардероб", "капсула одежды",
    ],
    "D. Стилист": [
        "стилист", "стилист онлайн", "ии стилист", "стилист нейросеть", "услуги стилиста",
        "персональный стилист", "подбор одежды", "приложение стилист",
    ],
    "E. Примерка": [
        "виртуальная примерочная", "примерка онлайн", "примерить одежду онлайн",
        "примерка одежды нейросеть", "примерить одежду по фото", "нейросеть одежда",
        "примерка ламода", "примерка вайлдберриз",
    ],
    "F. Типологии и знаки": [
        "цветотип", "определить цветотип", "тип фигуры", "кибби", "стиль по знаку зодиака",
        "одежда по знаку зодиака", "какой у меня стиль", "тест на стиль одежды", "мудборд",
        "стиль одежды",
    ],
    "G. Мода и шопинг": [
        "что модно", "модные тренды", "модные образы", "женская одежда",
        "приложение для подбора одежды", "приложение одежда", "getwardrobe",
    ],
}

DYNAMICS = [
    "что надеть", "с чем носить", "капсульный гардероб", "базовый гардероб", "разбор гардероба",
    "приложение для гардероба", "стилист", "стилист онлайн", "ии стилист", "стилист нейросеть",
    "виртуальная примерочная", "примерка онлайн", "примерка одежды нейросеть", "нейросеть одежда",
    "цветотип", "тип фигуры", "стиль по знаку зодиака", "мудборд", "подобрать образ", "что модно",
]
PHONE = [
    "что надеть", "с чем носить", "капсульный гардероб", "стилист онлайн", "виртуальная примерочная",
    "примерка онлайн", "цветотип", "подобрать образ", "приложение для гардероба", "нейросеть одежда",
]

out: dict = {"top": {}, "dynamics": {}, "phone": {}}
for group, phrases in GROUPS.items():
    for ph in phrases:
        d = call("topRequests", {"phrase": ph, "numPhrases": 25, "regions": RU})
        out["top"][ph] = {"group": group, **d}
        print(f"{group[:1]} {int(d.get('totalCount', 0)):>9}  {ph}", flush=True)
        time.sleep(0.25)
for ph in DYNAMICS:
    d = call("dynamics", {
        "phrase": ph, "period": "PERIOD_MONTHLY", "regions": RU,
        "fromDate": "2024-11-01T00:00:00Z", "toDate": "2026-10-31T00:00:00Z",
    })
    out["dynamics"][ph] = d.get("results", [])
    time.sleep(0.25)
for ph in PHONE:
    d = call("topRequests", {"phrase": ph, "numPhrases": 3, "regions": RU, "devices": ["DEVICE_PHONE"]})
    out["phone"][ph] = int(d.get("totalCount", 0))
    time.sleep(0.25)

(HERE / "raw" / "wordstat.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
print("saved", len(out["top"]), len(out["dynamics"]), len(out["phone"]))
