#!/usr/bin/env python3
"""Цены должны совпадать в трёх местах — иначе мы либо врём в оферте, либо берём не те деньги.

Источник правды — `billing_products` в backend/app/core/config.py (по нему выставляется счёт).
Оферта (backend/app/legal/oferta.md §2.2) — публичный потребительский договор: расхождение с
кодом там дороже опечатки. Лендинг цены не хардкодит (тянет каталог с бэка) — это тоже
проверяется, потому что «временно захардкодил» переживает всех.

Запускается из scripts/preflight.sh; отдельно: python3 scripts/check_prices.py
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "backend" / "app" / "core" / "config.py"
ACCESS = ROOT / "backend" / "app" / "services" / "access.py"
OFERTA = ROOT / "backend" / "app" / "legal" / "oferta.md"
LANDING = ROOT / "frontend-landing" / "src"

errors: list[str] = []


def products_from_config() -> dict[str, dict[str, int]]:
    """Достаём литерал `billing_products` из AST — без импорта настроек (те тянут .env и секреты)."""
    tree = ast.parse(CONFIG.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == "billing_products":
            return ast.literal_eval(node.value)  # type: ignore[arg-type]
    raise SystemExit("не нашёл billing_products в config.py — проверка цен сломана, почини её")


def periods_from_code() -> dict[str, dict[str, int | str]]:
    """Волна 6: `PERIOD_PRODUCTS` из services/access.py — тоже литерал, тоже без импорта."""
    tree = ast.parse(ACCESS.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == "PERIOD_PRODUCTS":
            return ast.literal_eval(node.value)  # type: ignore[arg-type]
    raise SystemExit("не нашёл PERIOD_PRODUCTS в access.py — проверка цен сломана, почини её")


def periods_from_oferta() -> set[tuple[str, int, int]] | None:
    """Строки раздела «Доступ на 30 дней» вида `| Basic | 30 дней | 399 ₽ |`. None — раздела нет:
    оферта 2.0 пишется в конце волны (решение владельца 6.8) и обязана появиться до включения
    `ACCESS_PERIODS_ENABLED`."""
    text = OFERTA.read_text(encoding="utf-8")
    if "доступ на 30 дней" not in text.lower():
        return None
    found: set[tuple[str, int, int]] = set()
    for line in text.splitlines():
        m = re.match(r"^\|\s*(Basic|Pro)\s*\|\s*(\d+)\s*дн[а-я]*\s*\|\s*(\d+)\s*₽\s*\|", line)
        if m:
            found.add((m.group(1).lower(), int(m.group(2)), int(m.group(3))))
    return found


#: Слова приложения, которые оферта пишет по-юридически (SPEC-2, шаг 7): иначе строки одинаковые.
INCLUDES_WORDING = {
    "на твоём фото": "на фотографии Пользователя",
    "твоих вещей": "вещей Пользователя",
}


def includes_from_code() -> dict[str, list[str]]:
    """`PLAN_INCLUDES` из services/access.py: состав тарифа на экране, на сайте и в боте."""
    tree = ast.parse(ACCESS.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == "PLAN_INCLUDES":
            raw: dict[str, tuple[str, ...]] = ast.literal_eval(node.value)  # type: ignore[arg-type]
            return {plan: [_norm_include(x) for x in lines] for plan, lines in raw.items()}
    raise SystemExit("не нашёл PLAN_INCLUDES в access.py — сверка состава сломана, почини её")


def _norm_include(line: str) -> str:
    for app_word, legal_word in INCLUDES_WORDING.items():
        line = line.replace(app_word, legal_word)
    line = line.strip().rstrip(".")
    return line[:1].lower() + line[1:]


def includes_from_oferta() -> dict[str, list[str]]:
    """Строки п. 2.2 вида `**Basic:** до 20 новых образов …; 4 примерки; …`."""
    found: dict[str, list[str]] = {}
    for line in OFERTA.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\*\*(Basic|Pro):\*\*\s*(.+)$", line.strip())
        if m:
            found[m.group(1).lower()] = [_norm_include(x) for x in m.group(2).split(";")]
    return found


def prices_from_oferta() -> set[tuple[str, int, int]]:
    """Строки таблиц §2.2 вида `| Малый | 10 | 249 ₽ |`, привязанные к заголовку кошелька."""
    wallet = ""
    found: set[tuple[str, int, int]] = set()
    for line in OFERTA.read_text(encoding="utf-8").splitlines():
        low = line.lower()
        if "**примерки вещи" in low:
            wallet = "tryon"
        elif "**примерки образа" in low:
            wallet = "look"
        m = re.match(r"^\|\s*[^|]+\|\s*(\d+)\s*\|\s*(\d+)\s*₽\s*\|", line)
        if m and wallet:
            found.add((wallet, int(m.group(1)), int(m.group(2))))
    return found


def main() -> int:
    products = products_from_config()
    from_code = {
        (key.split("_")[0], value["credits"], value["price_rub"]) for key, value in products.items()
    }
    from_oferta = prices_from_oferta()

    if not from_oferta:
        errors.append("в оферте §2.2 не найдено ни одной строки прайса — таблицы уехали?")

    for wallet, credits, price in sorted(from_code - from_oferta):
        errors.append(f"есть в коде, нет в оферте: {wallet} {credits} шт — {price} ₽")
    for wallet, credits, price in sorted(from_oferta - from_code):
        errors.append(f"есть в оферте, нет в коде: {wallet} {credits} шт — {price} ₽ (продаём не то)")

    periods = periods_from_code()
    period_code = {(str(v["plan"]), int(v["days"]), int(v["price_rub"])) for v in periods.values()}
    period_oferta = periods_from_oferta()
    if period_oferta is None:
        print(
            "  внимание: в оферте нет раздела «Доступ на 30 дней» — нужен до включения "
            "ACCESS_PERIODS_ENABLED"
        )
    else:
        for plan, days, price in sorted(period_code - period_oferta):
            errors.append(f"есть в коде, нет в оферте: {plan} {days} дней — {price} ₽")
        for plan, days, price in sorted(period_oferta - period_code):
            errors.append(f"есть в оферте, нет в коде: {plan} {days} дней — {price} ₽")

    # Состав тарифа (SPEC-2, шаг 7): оферта = экран доступа = сайт = бот. Все, кроме оферты, берут
    # `PLAN_INCLUDES` с сервера; оферта пишется руками и расходилась (2.1: «около 10» при 20).
    inc_code, inc_oferta = includes_from_code(), includes_from_oferta()
    for plan in sorted(set(inc_code) | set(inc_oferta)):
        a, b = inc_code.get(plan, []), inc_oferta.get(plan, [])
        if a != b:
            errors.append(f"состав {plan} в оферте ≠ в приложении: оферта {b}, приложение {a}")

    # Лендинг обязан брать каталог с бэка. Хардкод цифры = второй источник правды.
    price_values = {str(v["price_rub"]) for v in products.values()}
    price_values |= {str(v["price_rub"]) for v in periods.values()}
    for path in LANDING.rglob("*"):
        if path.suffix not in {".vue", ".ts"} or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), 1):
            if "₽" not in line:
                continue
            stripped = line.lstrip()
            if stripped.startswith(("//", "*", "/*", "<!--")):
                continue  # пример в комментарии ценой не является
            for price in price_values:
                # Хвост числа с разделителем разрядов — не цена тарифа: «12 990 ₽» у демо-карточки
                # товара на главной это 12 990, а не 990 (ложное срабатывание 2026-09-26).
                if re.search(rf"(?<!\d[   ])\b{price}\b", line):
                    rel = path.relative_to(ROOT)
                    errors.append(f"хардкод цены {price} ₽ на лендинге: {rel}:{line_no}")

    if errors:
        for e in errors:
            print(f"  {e}")
        return 1
    print(
        f"  цены сходятся: {len(from_code)} пакетов, код = оферта, на лендинге хардкода нет; "
        "состав тарифов в оферте = в приложении"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
