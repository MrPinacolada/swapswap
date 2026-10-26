"""Выгрузка каталога Shop для симуляции ленты (`scripts/shop_catalog_export.py`, 28.09).

Держится тестами: людей в выгрузке нет (ссылки на пользователя уходят пустыми, и новая такая
колонка в выгружаемой таблице без записи в `NULL_COLUMNS` роняет тест), каталог замкнут сам на
себя (ссылки только внутрь выгрузки), в снимке настроек нет адресов и ключей.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models.base import Base
from app.models.enums import ShopNetwork, ShopPlacement, ShopProductStatus
from app.models.shop import ShopProduct, ShopStore
from app.models.user import User
from app.scripts import shop_catalog_export as export

SM = async_sessionmaker[AsyncSession]


def test_user_links_are_nulled_and_catalogue_is_closed() -> None:
    exported = set(export.TABLES)
    for name in export.TABLES:
        table = Base.metadata.tables[name]
        for col in table.columns:
            for fk in col.foreign_keys:
                target = fk.column.table.name
                if target == "users":
                    assert col.name in export.NULL_COLUMNS.get(name, frozenset()), (
                        f"{name}.{col.name} ссылается на пользователя — в NULL_COLUMNS"
                    )
                else:
                    assert target in exported, f"{name}.{col.name} → {target} вне выгрузки"


def test_settings_snapshot_has_flags_and_no_addresses() -> None:
    snap = export.settings_snapshot(get_settings())
    assert "shop_feed_enabled" in snap and "shop_w_size" in snap and "shop_profile_v2" in snap
    assert all(k.startswith(("feed_", "shop_")) for k in snap)
    assert not [k for k in snap if export._SENSITIVE.search(k)]
    json.dumps(snap)  # сериализуется как есть


async def test_dump_writes_catalogue_without_people(sm: SM, tmp_path: Path) -> None:
    async with sm() as s, s.begin():
        mod = User(phone="+79990000001", name="Модератор")
        s.add(mod)
        await s.flush()
        st = ShopStore(
            connector_key="admitad_x",
            network=ShopNetwork.ADMITAD,
            external_id="1",
            name="Магазин",
            placement=ShopPlacement.MAIN,
            ready_for_feed=True,
            ready_for_feed_by=mod.id,
        )
        s.add(st)
        await s.flush()
        s.add(
            ShopProduct(
                store_id=st.id,
                external_key="p1",
                title="Платье",
                price=2500,
                pictures=["https://cdn.example/p1.jpg"],
                out_url="https://ad.example/?subid={subid}",
                status=ShopProductStatus.ACTIVE,
            )
        )

    engine = sm.kw["bind"]
    manifest = await export.dump(engine, get_settings(), tmp_path)

    assert manifest["tables"]["shop_stores"]["rows"] == 1
    assert manifest["tables"]["shop_products"]["rows"] == 1
    assert "ready_for_feed_by" in manifest["tables"]["shop_stores"]["columns"]
    stores = list(csv.DictReader((tmp_path / "shop_stores.csv").open()))
    assert stores[0]["name"] == "Магазин" and stores[0]["ready_for_feed_by"] == ""
    products = list(csv.DictReader((tmp_path / "shop_products.csv").open()))
    assert products[0]["title"] == "Платье"
    assert "users" not in manifest["tables"]
    assert json.loads((tmp_path / "settings.json").read_text())["shop_w_size"] is not None
