"""D-114 (B-39 Phase 2) — редактирование живой вещи из «Моих вещей».

Три вещи, которые эти тесты стерегут, потому что каждая из них ломается тихо:

1. **Отказ нельзя снять правкой текста.** Вещь, отклонённую за фото, дешёвый текстовый проход
   не имеет права вернуть в ленту — иначе одно исправленное слово провозит снимок мимо модели.
2. **Правка живой вещи не тратит бюджет восстановления.** `resubmit_count` заведён как
   анти-инъекционный лимит на ОТКЛОНЁННУЮ вещь (B-53); списывать его за «поправила описание»
   значит оставить хозяйку без попыток ровно тогда, когда вещь реально отклонят.
3. **Подменённые кадры удаляются.** До 2026-08-21 замена фото не удаляла старые ключи никогда,
   а `purge_item_photos` подбирает только то, что лежит в массиве на момент терминала.
"""

from __future__ import annotations

import io

import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.models.category import Category
from app.models.deal import Deal
from app.models.enums import DealStatus, ItemCondition, ItemStatus
from app.models.item import Item
from app.models.user import User
from app.services.item_service import resubmit_item
from app.services.moderation import ModerationProvider, ModerationResult
from app.services.moderation_service import process_item_moderation
from app.services.storage import MemoryStorageProvider


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), (120, 60, 60)).save(buf, format="JPEG")
    return buf.getvalue()


class _ExplodingProvider(ModerationProvider):
    """Любой vision-вызов здесь — провал теста: дешёвый проход обязан обойтись без снимков."""

    async def moderate(self, *args: object, **kwargs: object) -> ModerationResult:
        raise AssertionError("дешёвый проход не должен ходить в vision")


async def _live_item(
    sm: async_sessionmaker[AsyncSession],
    *,
    phone: str,
    status: ItemStatus = ItemStatus.ACTIVE,
    photos: list[str] | None = None,
    condition: ItemCondition | None = ItemCondition.GOOD,
    price: int | None = 7,
    resubmit_count: int = 0,
) -> tuple[int, int, int]:
    """→ (item_id, owner_id, category_id). По умолчанию — вещь из ленты с ценой и состоянием."""
    async with sm() as s, s.begin():
        # Волна 7 (M-6): модерация зовёт модель только с согласием владельца.
        user = User(
            phone=phone, name="Аня", city="Москва", district="Хамовники", trans_border_consent=True
        )
        cat = Category(
            key=f"C{phone[-4:]}", name="Джинсы", group_key="BOTTOMS", base_price_points=6
        )
        s.add_all([user, cat])
        await s.flush()
        item = Item(
            owner_id=user.id,
            category_id=cat.id,
            photos=photos or ["items/a.jpg"],
            photo_blurhashes=["hashA"] * len(photos or ["items/a.jpg"]),
            title="Джинсы",
            description="Тёплые",
            declared_condition=ItemCondition.GOOD,
            condition=condition,
            price_points=price,
            status=status,
            resubmit_count=resubmit_count,
            moderation_meta={"target_gender": "female", "attempts": []},
        )
        s.add(item)
        await s.flush()
        return item.id, user.id, cat.id


async def test_text_edit_of_a_live_item_is_a_cheap_pass(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Фото и категория не тронуты → проход помечен «text», а состояние и цена ОСТАЮТСЯ на строке:
    они выведены из этих же снимков, и обнулять их — значит заставлять воркер выводить заново
    то, что уже выведено (и протечь «0 баллов» всем, кто вещь сохранил)."""
    item_id, uid, _ = await _live_item(sm, phone="+79990100001")
    async with sm() as s, s.begin():
        item, orphaned = await resubmit_item(
            s, item_id=item_id, owner_id=uid, photos_raw=None,
            storage=MemoryStorageProvider(), max_dim=1200, max_resubmits=3,
            title="Джинсы синие",
        )
        assert item.status == ItemStatus.PENDING
        assert item.moderation_meta["pass_kind"] == "text"
        assert item.condition == ItemCondition.GOOD
        assert item.price_points == 7
        assert orphaned == []


async def test_editing_a_live_item_never_burns_the_recovery_budget(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Бюджет попыток исчерпан, но вещь В ЛЕНТЕ — правка обязана пройти. Иначе хозяйка, трижды
    поправившая описание, теряет право чинить вещь тогда, когда её действительно отклонят."""
    item_id, uid, _ = await _live_item(sm, phone="+79990100002", resubmit_count=3)
    async with sm() as s, s.begin():
        item, _ = await resubmit_item(
            s, item_id=item_id, owner_id=uid, photos_raw=None,
            storage=MemoryStorageProvider(), max_dim=1200, max_resubmits=3,
            description="Почти новые",
        )
        assert item.status == ItemStatus.PENDING
        assert item.resubmit_count == 3  # не сдвинулся


async def test_rejected_item_text_edit_still_takes_the_full_ladder(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """ДЫРА, которую тут держим закрытой: вещь отклонена за фото, правится одно слово. Дешёвый
    проход вернул бы её в ленту, ни разу не взглянув на снимок. Отказ снимается только тем, что
    его вызвало, поэтому пересдача — всегда полная лестница, и она же тратит попытку (B-53)."""
    item_id, uid, _ = await _live_item(
        sm, phone="+79990100003", status=ItemStatus.REJECTED, condition=None, price=None
    )
    async with sm() as s, s.begin():
        item, _ = await resubmit_item(
            s, item_id=item_id, owner_id=uid, photos_raw=None,
            storage=MemoryStorageProvider(), max_dim=1200, max_resubmits=3,
            title="Джинсы синие",
        )
        assert item.moderation_meta["pass_kind"] == "full"
        assert item.resubmit_count == 1


async def test_new_photos_force_the_full_ladder(sm: async_sessionmaker[AsyncSession]) -> None:
    """Сменились снимки → состояние по ним больше не выведено, цену обязан назначить вердикт."""
    item_id, uid, _ = await _live_item(sm, phone="+79990100004")
    async with sm() as s, s.begin():
        item, orphaned = await resubmit_item(
            s, item_id=item_id, owner_id=uid, photos_raw=[_jpeg()],
            storage=MemoryStorageProvider(), max_dim=1200, max_resubmits=3,
        )
        assert item.moderation_meta["pass_kind"] == "full"
        assert item.condition is None
        assert item.resubmit_count == 0  # правка живой вещи, не восстановление
        assert orphaned == ["items/a.jpg"]


async def test_category_change_forces_the_full_ladder(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Категория двигает цену (D-02) и
    обязана быть сверена со снимком — дешёвый проход тут не годится."""
    item_id, uid, _ = await _live_item(sm, phone="+79990100005")
    async with sm() as s, s.begin():
        other = Category(key="C_OUT", name="Куртки", group_key="OUTERWEAR", base_price_points=12)
        s.add(other)
        await s.flush()
        item, _ = await resubmit_item(
            s, item_id=item_id, owner_id=uid, photos_raw=None,
            storage=MemoryStorageProvider(), max_dim=1200, max_resubmits=3,
            category_id=other.id,
        )
        assert item.moderation_meta["pass_kind"] == "full"
        assert item.condition is None


async def test_keep_photo_idx_composes_the_set_and_reports_orphans(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Оставленные кадры идут первыми в порядке владелицы, доснятые — следом; выпавший ключ
    возвращается наружу на удаление, а его блюрхэш не съезжает на чужой кадр."""
    item_id, uid, _ = await _live_item(
        sm, phone="+79990100006", photos=["items/a.jpg", "items/b.jpg"]
    )
    async with sm() as s, s.begin():
        item, orphaned = await resubmit_item(
            s, item_id=item_id, owner_id=uid, photos_raw=[_jpeg()],
            storage=MemoryStorageProvider(), max_dim=1200, max_resubmits=3,
            keep_photo_idx=[1],
        )
        assert item.photos[0] == "items/b.jpg" and len(item.photos) == 2
        assert len(item.photo_blurhashes) == 2
        assert orphaned == ["items/a.jpg"]


async def test_keep_photo_idx_out_of_range_is_dropped(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Позиция, которой на вещи нет, отбрасывается. Здесь после фильтра не остаётся ни одного
    кадра и новых фото нет → 422, а не карточка без единого снимка."""
    item_id, uid, _ = await _live_item(sm, phone="+79990100007")
    async with sm() as s, s.begin():
        with pytest.raises(AppError) as exc:
            await resubmit_item(
                s, item_id=item_id, owner_id=uid, photos_raw=None,
                storage=MemoryStorageProvider(), max_dim=1200, max_resubmits=3,
                keep_photo_idx=[7],
            )
        assert exc.value.error == "photos_required"


async def test_edit_is_blocked_while_a_deal_is_live(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Статус умеет врать (история на проверке живой сделки в item_service) — спрашиваем СДЕЛКИ."""
    item_id, uid, _ = await _live_item(sm, phone="+79990100008")
    async with sm() as s, s.begin():
        taker = User(phone="+79990100088", name="Оля")
        s.add(taker)
        await s.flush()
        s.add(
            Deal(item_id=item_id, giver_id=uid, receiver_id=taker.id, status=DealStatus.REQUESTED)
        )
    async with sm() as s, s.begin():
        with pytest.raises(AppError) as exc:
            await resubmit_item(
                s, item_id=item_id, owner_id=uid, photos_raw=None,
                storage=MemoryStorageProvider(), max_dim=1200, max_resubmits=3, title="Новое",
            )
        assert exc.value.error == "item_in_deal"


async def test_reserved_item_is_not_editable(sm: async_sessionmaker[AsyncSession]) -> None:
    """Сделочные статусы вне allow-list: там уже висит чужой HOLD на снятой с ленты вещи."""
    item_id, uid, _ = await _live_item(sm, phone="+79990100009", status=ItemStatus.RESERVED)
    async with sm() as s, s.begin():
        with pytest.raises(AppError) as exc:
            await resubmit_item(
                s, item_id=item_id, owner_id=uid, photos_raw=None,
                storage=MemoryStorageProvider(), max_dim=1200, max_resubmits=3, title="Новое",
            )
        assert exc.value.error == "item_not_editable"


async def test_cheap_pass_returns_the_item_to_the_feed_without_a_vision_call(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Сквозной: правка текста → воркер → вещь снова в ленте, ни одного vision-вызова, цена та же.
    Провайдер взрывается при любом обращении — это и есть проверка стоимости прохода."""
    item_id, uid, _ = await _live_item(sm, phone="+79990100010")
    async with sm() as s, s.begin():
        await resubmit_item(
            s, item_id=item_id, owner_id=uid, photos_raw=None,
            storage=MemoryStorageProvider(), max_dim=1200, max_resubmits=3,
            title="Джинсы синие",
        )

    await process_item_moderation(sm, item_id, _ExplodingProvider(), threshold=0.8)

    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        assert item.status == ItemStatus.ACTIVE
        assert item.price_points == 7 and item.condition == ItemCondition.GOOD
        assert item.moderation_meta["vision_calls"] == 0
        assert item.moderation_meta["attempts"][-1]["pass"] == "text_only"


async def test_a_second_save_while_the_check_runs_is_refused(
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Двойной тап «Сохранить» на плохой сети: первая правка уже увела вещь в PENDING, вторая
    получает 409 и НЕ загружает второй набор фото. Клиент обязан читать этот код как «уже
    отправлено», а не как сбой."""
    item_id, uid, _ = await _live_item(sm, phone="+79990100011")
    async with sm() as s, s.begin():
        await resubmit_item(
            s, item_id=item_id, owner_id=uid, photos_raw=None,
            storage=MemoryStorageProvider(), max_dim=1200, max_resubmits=3, title="Правка",
        )
    async with sm() as s, s.begin():
        with pytest.raises(AppError) as exc:
            await resubmit_item(
                s, item_id=item_id, owner_id=uid, photos_raw=None,
                storage=MemoryStorageProvider(), max_dim=1200, max_resubmits=3, title="Правка",
            )
        assert exc.value.error == "item_not_editable"
        assert exc.value.status_code == 409


async def test_cheap_pass_respects_a_newer_edit(sm: async_sessionmaker[AsyncSession]) -> None:
    """Одобрение от ПРОШЛОГО прохода не имеет права примениться. Реальная последовательность:
    правка → проверка идёт → владелица правит ещё раз, уже после вердикта, — и запоздавший ответ
    первого прохода прилетает поверх второй правки. Эпоха его отбрасывает; без неё вещь вернулась
    бы в ленту тем, чего на ней уже нет."""
    item_id, uid, _ = await _live_item(sm, phone="+79990100012")
    async with sm() as s, s.begin():
        await resubmit_item(
            s, item_id=item_id, owner_id=uid, photos_raw=None,
            storage=MemoryStorageProvider(), max_dim=1200, max_resubmits=3, title="Первая правка",
        )
    async with sm() as s, s.begin():
        item = await s.get(Item, item_id)
        assert item is not None
        stale_epoch = item.moderation_epoch
        item.status = ItemStatus.ACTIVE  # первый проход одобрил
    # Вторая правка — эпоха сдвинулась, вещь снова на проверке.
    async with sm() as s, s.begin():
        await resubmit_item(
            s, item_id=item_id, owner_id=uid, photos_raw=None,
            storage=MemoryStorageProvider(), max_dim=1200, max_resubmits=3, title="Вторая правка",
        )

    from app.services.moderation_service import _apply_text_only_approval

    await _apply_text_only_approval(sm, item_id, uid, {"skipped": True}, stale_epoch)

    async with sm() as s:
        item = await s.get(Item, item_id)
        assert item is not None
        assert item.status == ItemStatus.PENDING  # устаревшее одобрение не применилось
        assert item.title == "Вторая правка"
