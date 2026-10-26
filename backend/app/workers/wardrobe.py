"""ARQ task: удаление фона у одной вещи гардероба (D-66) — теперь в два шага.

1. **Пэкшот** (необязательный; fashn `packshot`, ЗАРУБЕЖНЫЙ, ~1 кредит ≈ 6 ₽, ~15–25 с). Превращает
   снимок в товарный кадр: убирает вешалку и комнату, выпрямляет вещь — маска ничего из этого не
   умеет. Шаг СЕТЕВОЙ и идёт ВНЕ семафора CPU: ждать чужой сервер под замком значило бы выстроить
   партию из пяти вещей в очередь по двадцать секунд на каждую. Любой отказ или таймаут → шаг
   молча пропускается, дальше идёт оригинал. Это фолбэк, а не ошибка: модель недокументирована и
   может исчезнуть в любой день (`services/packshot.py`). Товар магазина (SHOP_PRODUCT, 22.09)
   платит за этот шаг ровно тогда, когда его кадр НЕ пэкшотный, — то есть вещь на модели, с
   лицом и интерьером (подробности — у `shop_frame_packshot` в коде).
2. **Вырезка** (локальный ONNX U2Net, CPU): альфа-маска по тому, что дал шаг 1. На белом пэкшоте
   маска режет заметно чище, чем по вещи на тёмной двери. Под семафором (RAM) и под таймаутом.

Идемпотентно: повтор (реплей после падения, двойная постановка) не трогает не-PENDING вещь.
Провал вырезки не фатален: bg_status→FAILED, интерфейс показывает оригинал и даёт «Повторить».

Логика — в `process_bg_removal(sm, ...)` (тестируется с памятью вместо БД и S3); ARQ-обёртка
`remove_background(ctx, id)` — тонкая, поверх модульной SessionFactory (как у модерации).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.db import SessionFactory
from app.models.enums import BgStatus
from app.models.feature_usage import FeatureUsage
from app.models.user import User
from app.models.wardrobe_item import WardrobeItem
from app.services import analytics, fashn_credits
from app.services.bg_removal import BgRemovalProvider
from app.services.packshot import GarmentHint, PackshotProvider
from app.services.storage import StorageProvider, storage_key

_log = logging.getLogger("swap.bg_removal")

# Один инференс на процесс воркера — потолок пика RAM независимо от ARQ max_jobs (коробка на 8 ГБ
# уже держит postgres+valkey+backend). Лишние задачи ждут на семафоре. Пэкшот семафор НЕ держит.
# D-142: сколько раз мы готовы ЗАПЛАТИТЬ за пэкшот одной вещи. Первый заход плюс один ручной
# повтор; дальше вырезка идёт только локальным ONNX. Не настройка: число живёт рядом с
# `bg_removal_max_retries`, и разъехаться им нельзя — при потолке повторов 2 третьей попытки
# просто не существует, и лишняя ручка в Coolify была бы ловушкой.
PACKSHOT_PAID_ATTEMPTS = 2

_BG_SEMAPHORE = asyncio.Semaphore(1)


async def process_bg_removal(
    sm: async_sessionmaker[AsyncSession],
    provider: BgRemovalProvider,
    storage: StorageProvider,
    wardrobe_item_id: int,
    timeout_sec: int | None = None,
    *,
    packshot: PackshotProvider | None = None,
    packshot_timeout_sec: int | None = None,
) -> None:
    # 1) Прочитать работу БЕЗ удержания строки на время медленных шагов.
    async with sm() as session:
        item = await session.get(WardrobeItem, wardrobe_item_id)
        if item is None or item.bg_status != BgStatus.PENDING:
            return  # удалена / уже DONE|FAILED (идемпотентность)
        original_key = item.original_photo_key
        # D-142 (владелец 2026-09-09): «две попытки платно, с третьей бесплатно». Пэкшот — платный
        # внешний вызов; если он не помог дважды, третий раз платить за него незачем, и вырезка
        # идёт только локальным ONNX (он и так стоит фолбэком). `bg_retry_count` растёт лишь на
        # РУЧНОМ повторе, поэтому первый заход всегда с пэкшотом, а урезаются именно повторы.
        retries_done = item.bg_retry_count
        # Единое трансграничное согласие (152-ФЗ; legal/pd-consent.md, Цель 4, она же покрывает
        # Цель 7). Пэкшот шлёт ОРИГИНАЛ кадра зарубежному провайдеру — а в оригинале домашней
        # вещи бывает квартира. Тот же флаг и на том же активе уже гейтит детект
        # (`api/vision.py`: без согласия — ни одного внешнего вызова). Читается ЗДЕСЬ, в момент
        # задачи, а не при загрузке: отзыв согласия обязан остановить и вещи, уже стоящие в
        # очереди (security review 2026-09-04, HIGH-1).
        allow_foreign = bool(
            await session.scalar(select(User.trans_border_consent).where(User.id == item.user_id))
        )
        # Товар магазина (22.09, владелец: «пэкшот должен быть в том числе и на магазинные
        # товары»). Платим ли за него — решает не источник, а КАДР.
        #
        # Пэкшот в этой линии оплачивается за одно: убрать вешалку и комнату, выпрямить вещь. Если
        # `shop_frames.wardrobe_frame` нашла у карточки готовый пэкшот (`packshot_fit ≥ 2` — вещь
        # одна на ровном фоне), платить ~6 ₽ за перерисовку товарного кадра в товарный кадр не за
        # что. Но пэкшота у карточки может не быть вовсе, и тогда в шкаф уехал кадр НА МОДЕЛИ —
        # ровно та работа, за которую мы платим на своих вещах, и силуэт без неё выходит с
        # руками и куском студии.
        #
        # NULL = «не знаем» (строки до 22.09) → не платим: это поведение до правки, и ошибка в
        # эту сторону стоит одного кривого силуэта, а в обратную — денег по всему чужому
        # ассортименту в десятки тысяч позиций.
        #
        # Согласия это не касается: трансграничный гейт выше защищает КВАРТИРУ в кадре, а
        # каталожное фото ПД не несёт — но галочка одна на всю линию, и второго смысла ей здесь
        # не заводим (нет согласия → внешних вызовов нет, точка).
        # По ссылке на товар, а не по виду строки: после «В шкаф» вещь уже её (`OWN`, 26.10), а
        # кадр всё тот же магазинный — путь пэкшота прежний.
        from_shop = item.shop_product_id is not None
        skip_paid_packshot = from_shop and item.shop_frame_packshot is not False
        # D-138: расход на чужой ассортимент виден в «Деньгах» ОТДЕЛЬНОЙ строкой (владелец должен
        # понимать, сколько платит за товары магазинов, а не за вещи людей). Различать источники
        # задним числом нельзя: `wardrobe_items` удаляются человеком и ретеншном, а журнал —
        # append-only, и `ref_id` после удаления вещи ни на что не указывает.
        usage_feature = "wardrobe_add_shop" if from_shop else "wardrobe_add"
        # 23.09 (владелец): пэкшоту говорят, какую вещь вытаскивать — на кадре магазина модель
        # в полном образе. Название и категория товара, ничего о человеке.
        garment = GarmentHint(title=item.title, category_key=item.category_key)
        # Срезан ли кадр до рамки вещи (D-0.46) — в аналитику вырезки: по доле откатов и
        # провалов у срезанных против целых видно, помогают ли рамки. NULL — не из магазина.
        cropped = item.shop_frame_cropped

    original = await storage.get(original_key)

    # 2) Пэкшот — сеть, вне семафора, под СВОИМ бюджетом. `asyncio.timeout` на выходе превращает
    # отмену в TimeoutError, то есть обычный Exception — ловится ниже вместе с ошибками
    # провайдера. Настоящую внешнюю отмену (остановка воркера) НЕ глотаем: она уходит наверх,
    # вещь остаётся PENDING, и её подбирают два штатных механизма — ARQ перезапускает задачу
    # (max_tries), а `sweep_stuck_wardrobe_bg` через 30 минут переводит хвосты в FAILED с
    # «Повторить». Помечать FAILED прямо здесь было бы неверно: воркер не упал, его остановили.
    #
    # Без согласия шаг не «падает», а НЕ НАЧИНАЕТСЯ: это не отказ провайдера, и в линию откатов
    # (сторож модели) он не попадает — иначе доля откатов росла бы от числа людей без галочки.
    #
    # mime — по расширению ключа: оригинал может быть PNG (скриншот из галереи, `images.py`
    # хранит PNG как PNG), а data-URL с чужим mime провайдер вправе отклонить (ревью, F2).
    shot: bytes | None = None
    # D-136: кредит потрачен ровно тогда, когда провайдер ВЕРНУЛ кадр. Дальше `shot` обнуляется
    # ещё в одном месте — когда маска не взяла выход модели (ниже), — и там деньги уже списаны.
    # Поэтому для отчёта нужен отдельный флаг, а не `shot is not None` на коммите: иначе расход
    # на fashn занижался бы ровно на те случаи, где мы заплатили и ничего не получили.
    packshot_paid = False
    mime = "image/png" if original_key.lower().endswith(".png") else "image/jpeg"
    # Одно выражение на оба места ниже (попытка и запись итога): разъехавшись, они дали бы вещь с
    # `bg_packshot = False` там, где пэкшот и не начинался.
    paid_attempts_left = retries_done < PACKSHOT_PAID_ATTEMPTS and not skip_paid_packshot
    if packshot is not None and allow_foreign and paid_attempts_left:
        try:
            async with asyncio.timeout(packshot_timeout_sec or 60):
                shot = await packshot.run(image=original, mime=mime, garment=garment)
            packshot_paid = shot is not None
        except Exception as exc:  # noqa: BLE001 — любой отказ пэкшота = режем оригинал
            _log.warning(
                "bg-removal: packshot failed for item %s (%s) → cutout on original",
                wardrobe_item_id,
                type(exc).__name__,
            )
            shot = None

    # 3) Медленная CPU-вырезка, последовательно (семафор), вне транзакции, ПОД ТАЙМАУТОМ.
    # Прод-инцидент 2026-08-16: обычная вырезка 1-2 с, одна уехала на 134 с и держала семафором
    # всю очередь; юзер смотрел на бесконечный шиммер. Патология обязана падать быстро:
    # FAILED → интерфейс честно показывает оригинал и даёт «Повторить».
    #
    # Две попытки, когда есть пэкшот: сначала по его выходу, при провале — по оригиналу. Провал
    # маски на чужом кадре — это отказ ПЭКШОТА, а не вещи (ревью 2026-09-04, F1): без второй
    # попытки любая странность в выходе провайдера роняла бы вещь в FAILED, минуя обещанный
    # фолбэк и минуя аналитику откатов.
    async def _cut(source: bytes) -> bytes | None:
        async with _BG_SEMAPHORE:
            if timeout_sec is not None and timeout_sec > 0:
                async with asyncio.timeout(timeout_sec):
                    return await provider.remove_background(image=source)
            return await provider.remove_background(image=source)

    cutout: bytes | None = None
    try:
        if shot is not None:
            try:
                cutout = await _cut(shot)
            except TimeoutError:
                # Таймаут НЕ повторяем: вторая попытка удвоила бы удержание семафора до
                # 2 × timeout_sec — ровно ту гарантию, которую купил инцидент 2026-08-16.
                # Нечитаемый выход пэкшота падает за миллисекунды и сюда не доходит.
                raise
            except (Exception, asyncio.CancelledError):  # noqa: BLE001 — выход пэкшота не режется
                _log.warning(
                    "bg-removal: cutout failed on packshot output for item %s → retry on original",
                    wardrobe_item_id,
                )
                cutout = None
            if cutout is None:
                # «Выреза нет» (`bg_removal._run` → None на вырожденной маске) — на выходе
                # пэкшота это тот же провал, что исключение: перерисованный кадр сеть могла не
                # взять. Без повтора вещь стала бы DONE с вешалкой в кадре и записью об успехе.
                shot = None
                cutout = await _cut(original)
        else:
            cutout = await _cut(original)
    except (Exception, asyncio.CancelledError):  # noqa: BLE001 — фейл/таймаут → FAILED, UI на оригинале
        # CancelledError ловим намеренно: asyncio.timeout отменяет задачу изнутри, и без этого
        # отмена ушла бы наверх, оставив вещь в PENDING навсегда (тот самый вечный шиммер).
        await _mark_failed(sm, wardrobe_item_id)
        return

    if cutout is None:  # stub / no-op — оригинал и есть «вырез»
        cutout_key = original_key
    else:
        cutout_key = storage_key("png", "wardrobe")
        await storage.put(cutout_key, cutout, "image/png")

    # 4) Коммит под строковым локом с перепроверкой PENDING (параллельный прогон не клобберит DONE).
    async with sm() as session, session.begin():
        item = await session.get(WardrobeItem, wardrobe_item_id, with_for_update=True)
        if item is None or item.bg_status != BgStatus.PENDING:
            return
        item.cutout_photo_key = cutout_key
        item.bg_status = BgStatus.DONE
        # D-136. Пишем факт, а не «был ли включён флаг»: считать задним числом по текущему
        # состоянию окружения нельзя — оно меняется, а строка остаётся (урок `rendered_on_preset`,
        # D-135). NULL остаётся у вещей, обработанных без пэкшота вовсе: в отчёте это «не знаем».
        if packshot is not None and allow_foreign and paid_attempts_left:
            item.bg_packshot = packshot_paid
            if packshot_paid:
                # D-138: журнал расхода — в момент оплаты кадра, а не по `bg_packshot` задним
                # числом: вещь удалят (человек или ретеншн) — и «расход за август» худел бы
                # (ревью 14 W-4). Сетка «Фичи» после `USAGE_SINCE` читает эту строку.
                settings = get_settings()
                credits = settings.packshot_credits
                session.add(
                    FeatureUsage(
                        feature=usage_feature,
                        user_id=item.user_id,
                        calls=1,
                        ref_id=item.id,
                        # Волна 0 SWAP 2.0 (§2.1): кредиты по режиму пэкшота.
                        provider="fashn",
                        credits=credits,
                        part="packshot",
                        funding="free",
                        cost_usd_micro=fashn_credits.cost_usd_micro(credits, settings),
                    )
                )
            # Две линии в аналитике — «доля вырезов через пэкшот» и «доля откатов». Вторая и есть
            # сторожевой пёс недокументированной модели: подскочила — значит, её переименовали,
            # кончились кредиты, лёг туннель ЛИБО маска перестала брать выход модели (откат
            # считается по итогу «резали оригинал», а не по факту отказа провайдера). Какая из
            # причин — в логе воркера: у каждой своя строка.
            analytics.emit(
                session,
                "wardrobe_bg_packshot" if shot is not None else "wardrobe_bg_packshot_fallback",
                # Ключ только когда факт известен: «всегда null» в потоке читался бы как мёртвое
                # поле (см. `entry` у `wardrobe_item_added`).
                props={"cropped": cropped} if cropped is not None else None,
            )


async def _mark_failed(sm: async_sessionmaker[AsyncSession], wardrobe_item_id: int) -> None:
    """FAILED — фолбэк, не фатал: вещь полностью рабочая на оригинале. bg_retry_count не трогаем
    (это счётчик РУЧНЫХ повторов, кап — в API-ручке повтора)."""
    async with sm() as session, session.begin():
        item = await session.get(WardrobeItem, wardrobe_item_id, with_for_update=True)
        if item is not None and item.bg_status == BgStatus.PENDING:
            item.bg_status = BgStatus.FAILED
            # D-115: провал вырезки — единственный измеримый признак КАЧЕСТВА исходника. Источник
            # кадра на строке не хранится, так что привязать провал к камере поимённо нельзя —
            # но линия по дням отвечает на главный вопрос: подскочила ли доля провалов после
            # выката камеры. Домашний кадр на ковре режется хуже галерейного, и если это станет
            # массовым, увидим здесь, а не по жалобам.
            cropped = item.shop_frame_cropped
            analytics.emit(
                session,
                "wardrobe_bg_failed",
                props={"cropped": cropped} if cropped is not None else None,
            )


async def remove_background(ctx: dict[str, Any], wardrobe_item_id: int) -> None:
    s = get_settings()
    await process_bg_removal(
        SessionFactory,
        ctx["bg_removal_provider"],
        ctx["storage"],
        wardrobe_item_id,
        timeout_sec=s.bg_removal_timeout_sec,
        packshot=ctx.get("packshot_provider"),
        packshot_timeout_sec=s.bg_removal_packshot_timeout_sec,
    )


# D-66 (tester LOW-1): вырезка в PENDING без живой джобы (воркер упал, постановка потерялась) —
# вечный скелетон «убираем фон…» без выхода (повтор разрешён только из FAILED). Ключ — по
# updated_at: ручной повтор снова ставит PENDING и двигает updated_at, свежий не свипнется.
_STUCK_BG_MINUTES = 30


async def run_wardrobe_bg_sweep(ctx: dict[str, Any], *_args: Any, **_kwargs: Any) -> int:
    """Крон: зависшие вырезки фона Шкафа → FAILED, чтобы появился «Повторить». Идемпотентен."""
    return await sweep_stuck_wardrobe_bg(SessionFactory, minutes=_STUCK_BG_MINUTES)


async def sweep_stuck_wardrobe_bg(sm: async_sessionmaker[AsyncSession], *, minutes: int) -> int:
    cutoff = datetime.now(UTC) - timedelta(minutes=minutes)
    swept = 0
    async with sm() as session, session.begin():
        rows = await session.scalars(
            select(WardrobeItem)
            .where(WardrobeItem.bg_status == BgStatus.PENDING, WardrobeItem.updated_at < cutoff)
            .with_for_update(skip_locked=True)  # не клоббер живой джобы, дорабатывающей рядом
        )
        for wi in rows:
            wi.bg_status = BgStatus.FAILED
            swept += 1
    return swept
