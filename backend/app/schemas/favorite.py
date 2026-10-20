"""Favorites contract (D-18). `state` drives the card badge + button on the client."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.models.enums import ItemCondition, ItemSize
from app.schemas.shop import ShopProductCard


class FavoriteItemRead(BaseModel):
    item_id: int
    title: str
    photos: list[str]
    price_points: int
    condition: ItemCondition | None
    # B-80 (D-52): размер — зеркало `FeedItemRead.size`. В шторке избранного его не было ВОВСЕ:
    # человек видел размер на карточке ленты, сохранял вещь, открывал её из избранного — и главный
    # для одежды параметр исчезал. None = вещь безразмерная либо размер не указали при загрузке.
    size: ItemSize | None = None
    # B-84 (B-05 / D-54): изъяны — зеркало `FeedItemRead.defect_flags` / `condition_note`. Их не
    # было в контракте избранного ВОВСЕ, и это не косметика: под фото в ленте изъяны показаны, а
    # заявка «Хочу забрать» (с ней и резерв цены, D-97) оформляется ИЗ ЭТОЙ шторки — то есть с
    # экрана, где про катышки и пятно не сказано ни слова. Пустой список = «изъянов не нашли»,
    # `condition_note` = None — «хозяйка ничего не приписала»; выдумывать ни то, ни другое нельзя.
    defect_flags: list[str] = []
    condition_note: str | None = None
    category_name: str
    distance_bucket: str
    # available → «Хочу забрать»; pending → «На рассмотрении»; reserved → «Забронировано»;
    # paused → хозяйка обновляет вещь, она вернётся; gone → «Отдано»;
    # mine → у тебя активная сделка (показывается в «Активные сделки»).
    state: str
    # B-55: obfuscated pickup zone («примерно здесь»), shown in the detail sheet. The true point is
    # NEVER sent — only the circle (approx_* set iff has_precise_location; centre shifted off it).
    has_precise_location: bool = False
    approx_lat: float | None = None
    approx_lon: float | None = None
    approx_radius_m: int | None = None
    # PM-gate 2026-07-15: «есть кадр, пригодный для примерки»; false → дисклеймер в detail-шите.
    tryon_photo_ok: bool | None = None
    # D-57: type-group — detail-шит гейтит try-on по fit-группам (KIDS/обувь/сумки — нельзя),
    # зеркало FeedItemRead.group_key.
    group_key: str | None = None
    # UX-gate (item 4): владелец вещи → переход в профиль отдающего из detail-шита. None, если
    # профиль скрыт opt-out'ом #41 (public_hidden) — строки «профиль отдающего» тогда нет.
    owner_id: int | None = None
    owner_name: str | None = None
    owner_avatar_url: str | None = None
    # D-86: сервисный профиль платформы — та же пометка, что на карточке ленты.
    owner_is_seed: bool = False
    # B-80: вещь УЖЕ лежит в гардеробе этого человека (D-66, `wardrobe_items`, FEED_ITEM).
    #
    # Состояние кнопки «В гардероб» до этого поля жило только в локальном стейте шторки и умирало
    # вместе с ней: закрыл карточку, открыл заново — и «Добавить в гардероб» предлагалось второй
    # раз. Данным вреда не было (`add_feed_item` идемпотентен партиал-юником), но интерфейс врал
    # про уже сделанную работу (owner 2026-08-29).
    #
    # Считается ОДНИМ запросом на страницу (`item_id IN (…)`), а не подзапросом на элемент.
    # При выключенном мастер-флаге гардероба (`WARDROBE_ENABLED`) всегда false: весь роутер
    # `/wardrobe` в этом режиме отвечает 404, строки «В гардероб» на клиенте нет, и лишний запрос
    # ради заведомо пустого ответа не нужен.
    in_wardrobe: bool = False


# ── D-0.36: единое избранное «вещи + товары» (08-ui-final §1.5, экран 17) ──────────────────


class FavoriteProductRead(ShopProductCard):
    """Сохранённый товар (D-0.21). Карточка та же, что в ленте, плюс цена на момент сохранения:
    `price_drop` = saved − current, только если > 0 — чип «Дешевле на N ₽» без зачёркнутой цены
    (D-0.25). `sold_out` — штамп «РАСПРОДАНО»: товара нет в фиде два снятия подряд или магазин
    выключен; строка остаётся, кнопка «Смотреть» гаснет."""

    saved_price: int
    current_price: int
    price_drop: int | None = None
    sold_out: bool
    # false = ещё не просмотрен во вкладке (входил в счётчик на сердце до `POST /favorites/seen`).
    seen: bool
    # Шкаф 2.0, «Из магазинов» (волна 2, 1.1): атомик для чипов категорий и «В образах · N».
    # Необязательные: старые клиенты их не читают.
    category_key: str | None = None
    looks_count: int = 0


class FavoriteEntryRead(BaseModel):
    """Элемент `GET /favorites/all`: ровно одно из `item` / `product` заполнено по `kind`.
    Порядок — по `saved_at`, новые первыми; вещи и товары вперемешку."""

    kind: Literal["item", "product"]
    saved_at: datetime
    item: FavoriteItemRead | None = None
    product: FavoriteProductRead | None = None


class FavoritesUnseenRead(BaseModel):
    # Счётчик на сердце в баре (D-0.21): сохранённые товары, не просмотренные во вкладке.
    # Гасится `POST /favorites/seen`. 0 при выключенном Shop.
    count: int = Field(ge=0)
