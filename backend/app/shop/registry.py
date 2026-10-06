"""Реестр коннекторов и выключатель по env (D-0.34).

`shop_disabled_connectors` — строка через запятую (`SHOP_DISABLED_CONNECTORS=admitad_sportmaster`).
Парсится здесь, а не в `config.py`: конфиг правится параллельной линией, и зависимость от чужого
хелпера дала бы конфликт. Настройки берём duck-typing'ом (`getattr`), чтобы модуль импортировался
и до того, как поле появится в `Settings`.
"""

from __future__ import annotations

from app.shop.connectors.admitad_2mood import Admitad2MoodConnector
from app.shop.connectors.admitad_befree import AdmitadBefreeConnector
from app.shop.connectors.admitad_ekonika import AdmitadEkonikaConnector
from app.shop.connectors.admitad_finn_flare import AdmitadFinnFlareConnector
from app.shop.connectors.admitad_gate31 import AdmitadGate31Connector
from app.shop.connectors.admitad_gloria_jeans import AdmitadGloriaJeansConnector
from app.shop.connectors.admitad_love_republic import AdmitadLoveRepublicConnector
from app.shop.connectors.admitad_ostin import AdmitadOstinConnector
from app.shop.connectors.admitad_sela import AdmitadSelaConnector
from app.shop.connectors.admitad_sportmaster import AdmitadSportmasterConnector
from app.shop.connectors.admitad_thecultt import AdmitadTheCulttConnector
from app.shop.connectors.base import StoreConnector
from app.shop.networks.admitad import AdmitadAdapter
from app.shop.networks.base import NetworkAdapter

CONNECTORS: dict[str, StoreConnector] = {
    c.key: c
    for c in (
        AdmitadFinnFlareConnector(),
        AdmitadOstinConnector(),
        AdmitadLoveRepublicConnector(),
        AdmitadSportmasterConnector(),
        AdmitadTheCulttConnector(),
        AdmitadSelaConnector(),
        AdmitadEkonikaConnector(),
        AdmitadGate31Connector(),
        AdmitadBefreeConnector(),
        Admitad2MoodConnector(),
        AdmitadGloriaJeansConnector(),
    )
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


class NetworkNotConfigured(RuntimeError):
    """У сети нет кредов в Settings: коннектор есть, а ходить в сеть нечем."""


def adapter_for(connector: StoreConnector, settings: object) -> NetworkAdapter:
    """Адаптер сети под коннектор из кредов `Settings` (`admitad_client_id/secret/website_id`).
    Один адаптер на вызов: воркер сам закрывает его после снятия. Сеть одна — Admitad (GdeSlon и
    Zarina выпилены 29.09: магазин на проде так и не включился)."""
    if connector.network == "admitad":
        client_id = str(getattr(settings, "admitad_client_id", "") or "")
        secret = str(getattr(settings, "admitad_client_secret", "") or "")
        website_id = getattr(settings, "admitad_website_id", 0) or 0
        if not (client_id and secret and website_id):
            raise NetworkNotConfigured("admitad: нет client_id/client_secret/website_id")
        return AdmitadAdapter(client_id, secret, str(website_id))
    raise NetworkNotConfigured(f"неизвестная сеть {connector.network!r}")
