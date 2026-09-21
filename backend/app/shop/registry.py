"""Реестр коннекторов и выключатель по env (D-0.34).

`shop_disabled_connectors` — строка через запятую (`SHOP_DISABLED_CONNECTORS=gdeslon_zarina`).
Парсится здесь, а не в `config.py`: конфиг правится параллельной линией, и зависимость от чужого
хелпера дала бы конфликт. Настройки берём duck-typing'ом (`getattr`), чтобы модуль импортировался
и до того, как поле появится в `Settings`.
"""

from __future__ import annotations

from app.shop.connectors.admitad_finn_flare import AdmitadFinnFlareConnector
from app.shop.connectors.base import StoreConnector
from app.shop.connectors.gdeslon_zarina import GdeSlonZarinaConnector

CONNECTORS: dict[str, StoreConnector] = {
    c.key: c for c in (AdmitadFinnFlareConnector(), GdeSlonZarinaConnector())
}


def parse_disabled(raw: str | None) -> frozenset[str]:
    """«a, B ,,c» → {a, b, c}. Регистр и пробелы не значимы, пустые куски отбрасываются."""
    if not raw:
        return frozenset()
    return frozenset(part.strip().lower() for part in raw.split(",") if part.strip())


def enabled_connectors(settings: object) -> list[StoreConnector]:
    """Коннекторы, не перечисленные в `settings.shop_disabled_connectors` (поля нет — все)."""
    raw = getattr(settings, "shop_disabled_connectors", "")
    disabled = parse_disabled(raw if isinstance(raw, str) else "")
    return [c for c in CONNECTORS.values() if c.key not in disabled]
