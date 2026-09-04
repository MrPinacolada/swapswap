#!/usr/bin/env python3
"""Дамп образов дня (§3.3) с разбором состава — для разговора «вот картинка, тут не по погоде».

ЗАЧЕМ. Кадр образа дня рисуется на фигуре и стоит денег, а решение о составе принимается один раз
в сутки и нигде не объясняется. Когда владелец смотрит на готовую картинку и говорит «это не по
погоде», ответить нечего: в БД лежит только результат (`looks` + `look_items`), а входы подбора —
баллы вещей, пороги, утепление — считаются на лету и умирают вместе с запросом. Скрипт
восстанавливает разбор: по каждому образу печатает состав с ТЕМИ ЖЕ функциями, которыми его
собирали (`outfit_service.item_score`, `weather_score.score`), плюс ссылку на сам кадр.

ЧЕГО ЗДЕСЬ НЕТ, И ЭТО ВАЖНО ЧИТАТЬ ДО ВЫВОДОВ: погоды на МОМЕНТ СБОРКИ. Снимок провайдера живёт в
Валки час и в БД не пишется — восстановить, при каком именно t_ref собрался вчерашний образ,
нечем. Поэтому печатаются две разные вещи:

  1. Погода СЕЙЧАС (из кэша Валки, тот же ключ, что читает приложение) — честна для сегодняшнего
     образа и приблизительна для вчерашнего.
  2. Кривая вещи по температуре — балл на сетке от −10 до +30. Она провайдера не требует вовсе и
     отвечает на вопрос «почему эта вещь вообще прошла» при ЛЮБОЙ погоде: видно и порог отбора
     (30), и порог комфорта (62), и в какую сторону вещь промахивается.

ЗАПУСК В КОНТЕЙНЕРЕ (Coolify → терминал ресурса backend):

    python scripts/daily_looks_dump.py          # все образы дня за 7 дней
    DAYS=14 python scripts/daily_looks_dump.py  # окно шире
    LOOK=431 python scripts/daily_looks_dump.py # разбор одного образа по id с картинки
    GALLERY=1 python scripts/daily_looks_dump.py  # + HTML-галерея одной ссылкой

GALLERY кладёт страницу в ПРИВАТНЫЙ бакет под `tryon/` и отдаёт подписанную ссылку на час. Префикс
выбран не случайно: свип `purge_orphan_tryon_composites` удаляет из него всё, на что не ссылается
ни одна строка и что старше суток, — страница уберётся сама, руками чистить нечего.

Ссылки на кадры подписаны на `presigned_url_ttl_sec` (час). Протухли — просто перезапустить.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

# Корень проекта — в путь поиска модулей, руками. Без этой пары строк скрипт падает на
# `ModuleNotFoundError: No module named 'app'` при полностью живом окружении, и выглядит это как
# поломка контейнера. Причин две, и обе неочевидны:
#
# 1. В образ проект КОПИРУЕТСЯ папкой, а не устанавливается: `uv sync --no-dev --no-install-project`
#    в Dockerfile кладёт в venv только зависимости. Значит `app` импортируется исключительно
#    потому, что `/app` оказался в пути, а не потому, что это пакет.
# 2. При запуске ФАЙЛОМ Python кладёт в `sys.path[0]` папку самого скрипта (`/app/scripts`), а
#    текущую директорию не кладёт никогда. Поэтому `cd /app` не помогает — проверено на проде
#    2026-09-04, ошибка повторилась один в один.
#
# Сервер этого не замечает: `uvicorn app.main:app` стартует модулем из WORKDIR, там путь другой.
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

#: Сетка разбора кривой. Шире рабочего диапазона городов запуска: важно видеть не только балл
#: сегодня, но и в какую сторону вещь падает — направление промаха и есть диагноз.
LADDER = (-10.0, 0.0, 5.0, 10.0, 15.0, 20.0, 25.0, 30.0)

#: Сетка расчёта температурного окна образа, полградуса — как в `outfit_service.comfort_band`.
_GRID = tuple(t / 2 for t in range(-60, 81))

#: Значок чипа по тону баджа (`LookViewer.BADGE_ICON`). У «ok» значка нет намеренно.
_BADGE_ICON = {"ok": "", "cold": "❄", "hot": "☀", "wet": "☂"}


def _profile(wear: list, score_at) -> list[tuple[float, float]]:
    """Худший балл среди НАДЕТЫХ вещей на сетке температур.

    Худший, а не средний: образ хорош настолько, насколько хороша его слабейшая вещь. Ровно так
    же решают бадж и полоса комфорта — образ не спасает то, что три вещи из четырёх в порядке.
    """
    return [(t, min(score_at(wi, t) for wi in wear)) for t in _GRID]


def _band_text(prof: list[tuple[float, float]], comfort: float) -> str:
    """Окно, в котором образ держит порог комфорта. Границы сетки означают открытый край."""
    ok = [t for t, v in prof if v >= comfort]
    if not ok:
        return "окна комфорта нет ни при какой температуре"
    lo, hi = ok[0], ok[-1]
    if lo <= _GRID[0] and hi >= _GRID[-1]:
        return "комфортно при любой температуре"
    if lo <= _GRID[0]:
        return f"до {hi:+.0f}°"
    if hi >= _GRID[-1]:
        return f"от {lo:+.0f}°"
    return f"{lo:+.0f}°…{hi:+.0f}°"


def _sweet_spot(prof: list[tuple[float, float]]) -> float:
    """Температура, при которой образ лучше всего. Середина плато, а не первая его точка: у
    ровного участка левый край назвать «лучшей температурой» значит соврать на несколько градусов.
    """
    best = max(v for _, v in prof)
    top = [t for t, v in prof if v >= best - 1e-9]
    return (top[0] + top[-1]) / 2


def _resolve_url() -> str | None:
    """Адрес базы: переменная окружения, иначе настройки приложения (тот же приём, что в
    `wardrobe_baseline.py` — в контейнере DATABASE_URL уже есть, но имя может отличаться)."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        try:
            from app.core.config import get_settings

            url = get_settings().database_url
        except Exception:  # noqa: BLE001 — вне контейнера пакета app просто нет
            return None
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    return url


async def main() -> int:  # noqa: C901, PLR0912, PLR0915 — линейный отчёт, дробить нечего
    url = _resolve_url()
    if not url:
        print("не нашёл адрес базы: ни DATABASE_URL, ни настроек приложения", file=sys.stderr)
        return 2

    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.core.config import get_settings
    from app.models.look import Look
    from app.models.look_item import LookItem
    from app.models.user import User
    from app.models.wardrobe_item import WardrobeItem
    from app.services import look_caption, outfit_service, wardrobe_service
    from app.services import weather as weather_mod
    from app.services.storage import make_storage
    from app.services.weather_score import Conditions, conditions_from

    settings = get_settings()
    days = int(os.environ.get("DAYS", "7"))
    only = os.environ.get("LOOK")
    since = datetime.now(UTC).date() - timedelta(days=days)

    engine = create_async_engine(url)
    sm = async_sessionmaker(engine, expire_on_commit=False)
    async with sm() as session:
        q = select(Look, User).join(User, User.id == Look.user_id)
        q = q.where(Look.daily_on.is_not(None), Look.daily_on >= since)
        if only:
            q = q.where(Look.id == int(only))
        if os.environ.get("SEED") != "1":
            q = q.where(User.is_seed.is_(False))
        rows = (await session.execute(q.order_by(Look.daily_on.desc(), Look.id))).all()
        ids = [lk.id for lk, _ in rows]

        members: dict[int, list[tuple[str, WardrobeItem]]] = {}
        saved: set[int] = set()
        if ids:
            mq = (
                select(LookItem.look_id, LookItem.slot, WardrobeItem)
                .join(WardrobeItem, WardrobeItem.id == LookItem.wardrobe_item_id)
                .where(LookItem.look_id.in_(ids))
                .order_by(LookItem.look_id, LookItem.slot)
            )
            for look_id, slot, wi in (await session.execute(mq)).all():
                members.setdefault(look_id, []).append((str(slot), wi))
            # Копия в лукбуке = человек оставил образ себе. Самый сильный сигнал «попали».
            saved = {
                int(x)
                for x in (
                    await session.scalars(select(Look.src_look_id).where(Look.src_look_id.in_(ids)))
                ).all()
                if x is not None
            }
    await engine.dispose()

    # Погода СЕЙЧАС по городам — из того же ключа Валки, который читает приложение. Провайдера НЕ
    # дёргаем: вызов платный, а для разбора хватает того, что уже посчитано для живых запросов.
    snaps: dict[str, tuple[object, bool]] = {}
    try:
        from redis.asyncio import Redis

        redis = Redis.from_url(settings.redis_url, decode_responses=True)
        for city in {u.city for _, u in rows if u.city}:
            base = weather_mod._CACHE_KEY.format(city=city)  # noqa: SLF001 — ops-скрипт
            for key, stale in ((base, False), (f"stale:{base}", True)):
                raw = await redis.get(key)
                if raw:
                    try:
                        snaps[city] = (weather_mod.WeatherSnapshot(**json.loads(raw)), stale)
                        break
                    except (ValueError, TypeError):
                        pass
        await redis.aclose()
    except Exception as e:  # noqa: BLE001 — без погоды отчёт остаётся полезным
        print(f"[погода из кэша недоступна: {type(e).__name__}]\n", file=sys.stderr)

    storage = make_storage(settings)
    gate, comfort = outfit_service.WEATHER_GATE, outfit_service.COMFORT_GATE

    print(f"═══ ОБРАЗЫ ДНЯ за {days} дн. (с {since}) — {len(rows)} шт. ═══")
    print(
        f"пороги: отбор {gate:.0f} · комфорт {comfort:.0f} · "
        "балл вещи в [0,100], больше = уместнее\n"
    )
    if not rows:
        print("пусто. Штатные причины: шкаф не набирает 2 разных образа (MIN_VARIETY), не хватает")
        print("групп на скелет, ротация исчерпана на сегодня, либо погода срезала весь шкаф.")
        return 0

    cards: list[
        tuple[int, str, str, str, str, str, str]
    ] = []  # id, url, чип, off, окно, мета, состав
    for look, user in rows:
        snap, stale = snaps.get(user.city or "", (None, False))
        c = conditions_from(snap) if snap is not None else None
        items = members.get(look.id, [])
        flags = []
        if look.off_weather:
            flags.append("СОБРАН МИМО ПОГОДЫ (ослабленный проход)")
        if look.hidden_at:
            flags.append(f"скрыт {look.hidden_at:%d.%m %H:%M}")
        if look.id in saved:
            flags.append("СОХРАНЁН в лукбук")
        if look.tryon_failed_slot:
            flags.append(f"кадр частичный, не надет слот {look.tryon_failed_slot}")

        # ПОД КАКУЮ ТЕМПЕРАТУРУ СОБРАН. Погоды на момент сборки в базе нет, поэтому окно считается
        # по самому составу: температуры, на которых слабейшая НАДЕТАЯ вещь держит порог комфорта.
        #
        # Сумки и аксессуары исключены тем же списком, что у баджа (`_BADGE_GROUPS`). Без этого
        # ответа не будет вовсе: у сумки кривая ровная 60, порог комфорта 62 — значит НИ ОДНА
        # температура не проходит, и `comfort_band` возвращает пустоту у любого образа с сумкой.
        # На проде 2026-09-04 так и вышло: у всех образов с розовой сумкой полоса пустая, у
        # образов без сумки — нормальная. Штатное значение печатается рядом, чтобы расхождение
        # между «что показало бы приложение» и «что на самом деле» было видно, а не заглажено.
        # Предупреждение ставится СРАВНЕНИЕМ двух профилей, а не по `comfort_band() is None`:
        # штатная функция отдаёт `None` и когда окна нет вовсе, и когда образ хорош всюду. Эти
        # два случая противоположны по смыслу, и на dev-данных проверка по `None` уже обвинила
        # аксессуар в образе, где аксессуара не было. Считаем сами: окно есть по надетому и
        # исчезает, стоит добавить остальное, — значит съел его именно плоский аксессуар.
        def _score_at(wi: WardrobeItem, t: float) -> float:
            return outfit_service.item_score(wi, Conditions(t_ref=t))

        auto = [
            wi for _, wi in items if (wi.group_key or "") in wardrobe_service.AUTO_SUGGEST_GROUPS
        ]
        wear = [wi for _, wi in items if (wi.group_key or "") in outfit_service._BADGE_GROUPS]  # noqa: SLF001
        if wear:
            prof = _profile(wear, _score_at)
            band_txt = f"{_band_text(prof, comfort)} · лучше всего {_sweet_spot(prof):+.0f}°"
            has_window = any(v >= comfort for _, v in prof)
            all_window = auto and any(v >= comfort for _, v in _profile(auto, _score_at))
            if has_window and not all_window:
                band_txt += " · ШТАТНАЯ ПОЛОСА ПУСТА (её съел плоский аксессуар)"
        else:
            band_txt = "надетых вещей нет, оценивать нечего"

        # ПОДПИСЬ, КОТОРУЮ ПРОЧИТАЛ ЧЕЛОВЕК. Сначала ищем СОХРАНЁННУЮ (`looks.shown_as`, пишется
        # на выдаче) — она историческая и единственно верная. Пересчёт остаётся только запасным
        # путём для образов, показанных до появления колонки, и помечается как пересчёт: две
        # разные вещи не должны выглядеть на экране одинаково.
        #
        # Порядок именно такой, чтобы скрипт и CRM не спорили. Раньше здесь был только пересчёт по
        # ТЕКУЩЕЙ погоде, и для вчерашнего образа он отвечал на другой вопрос: не «что человек
        # прочитал», а «что прочитал бы, открой он его сейчас».
        shown: dict[str, Any] = look.shown_as or {}
        if shown.get("caption"):
            icon = _BADGE_ICON.get(str(shown.get("badge_tone") or ""), "")
            user_caption = f"{icon} {shown['caption']}".strip()
            off_caption = shown.get("off_weather_line") or ""
            caption_src = "снимок показа"
        else:
            user_caption = "погоды нет — чип не показывается"
            if c is not None and wear:
                tone, text = outfit_service.weather_badge([wi for _, wi in items], c)
                icon = _BADGE_ICON.get(tone, "")
                line = (
                    look_caption.weather_line(snap.feels_like_c, snap.condition)
                    if snap is not None
                    else ""
                )
                user_caption = f"{icon} Сейчас {line} · {text}".strip()
            band_now = outfit_service.comfort_band([wi for _, wi in items])
            off_caption = (
                look_caption.off_weather_line(*(band_now or (None, None)))
                if look.off_weather
                else ""
            )
            caption_src = "ПЕРЕСЧЁТ по погоде сейчас, снимка нет"

        who = f"user {user.id} «{user.name or '—'}» · {user.city or 'город не указан'}"
        tail = f" · {' · '.join(flags)}" if flags else ""
        print(f"─── look {look.id} · {look.daily_on} · {who}")
        print(f"    собран {look.created_at:%d.%m %H:%M} UTC{tail}")
        print(f"    ПОДПИСЬ У ЮЗЕРА: «{user_caption}»  [{caption_src}]")
        if off_caption:
            print(f"    ВТОРАЯ СТРОКА:   «{off_caption}»")
        print(f"    СОБРАН ПОД ТЕМПЕРАТУРУ: {band_txt}")

        if look.tryon_result_key:
            print(f"    кадр: {storage.url(look.tryon_result_key)}")
        else:
            print("    кадр: НЕ ОТРИСОВАН (задача не дошла или упала — см. логи look_tryon)")

        if snap is not None and c is not None:
            src = "протухший кэш" if stale else "кэш"
            print(
                f"    погода СЕЙЧАС ({src}, {user.city}): {snap.temp_c:+.1f}° "
                f"ощ {snap.feels_like_c:+.1f}° · окно {snap.window_hours}ч "
                f"{snap.window_min_feels_c}…{snap.window_max_feels_c} · "
                f"осадки max {snap.precip_max_mm_h} мм/ч · ветер max {snap.wind_max_ms} м/с · "
                f"{snap.condition}"
            )
            print(f"    → t_ref {c.t_ref:+.1f}° (по нему и считается балл)")
            wis = [wi for _, wi in items]
            if wis:
                tone, text = outfit_service.weather_badge(wis, c)
                band = outfit_service.comfort_band(wis)
                print(f"    → бадж сейчас: {tone} «{text}» · полоса комфорта {band}")
        else:
            print("    погода: в кэше нет (город пуст / вне CITY_CENTERS / Валки недоступна)")
            print("    → баллы ниже посчитаны только по кривой, столбца «сейчас» не будет")

        print(f"    состав ({len(items)} вещей):")
        for slot, wi in items:
            now = f"{outfit_service.item_score(wi, c):5.1f}" if c is not None else "  —  "
            warmth = wi.warmth.value if wi.warmth else "—"
            title = (wi.title or "—")[:28]
            print(
                f"      {slot:<9} wi{wi.id:<6} {(wi.group_key or '—'):<12} "
                f"{(wi.category_key or '—'):<18} warmth={warmth:<6} {wi.source_type.value:<10} "
                f"«{title}» → сейчас {now}"
            )
            ladder = " ".join(
                f"{t:+.0f}:{outfit_service.item_score(wi, Conditions(t_ref=t)):.0f}" for t in LADDER
            )
            print(f"                кривая: {ladder}")
            if wi.visual_attrs:
                attrs = ", ".join(f"{k}={v}" for k, v in sorted(wi.visual_attrs.items()))
                print(f"                вид: {attrs[:150]}")
        print()

        if look.tryon_result_key:
            comp = "; ".join(f"{s} wi{wi.id} {wi.title or '—'}" for s, wi in items)
            cards.append(
                (
                    look.id,
                    storage.url(look.tryon_result_key),
                    user_caption,
                    off_caption,
                    f"под температуру: {band_txt}",
                    f"{look.daily_on} · user {user.id} · {user.city or '—'}"
                    + (f" · {' · '.join(flags)}" if flags else ""),
                    comp,
                )
            )

    print("ЧИТАТЬ ТАК: балл < 30 — вещь в подбор не проходит вовсе; 30…62 — прошла отбор, но по")
    print("комфорту уже предупреждение; кривая падает вправо — вещь для холода, влево — для тепла.")
    print("warmth=— значит утепление неизвестно и вещь считается по кривой ГРУППЫ (это штатно).")

    if os.environ.get("GALLERY") == "1" and cards:
        from html import escape as esc

        html = [
            "<!doctype html><meta charset=utf-8><title>Образы дня</title>",
            "<style>body{font:14px/1.5 system-ui;background:#111;color:#eee;margin:24px}"
            ".g{display:grid;gap:20px;grid-template-columns:repeat(auto-fill,minmax(260px,1fr))}"
            ".c{background:#1c1c1c;border-radius:12px;overflow:hidden}"
            ".c img{width:100%;display:block;background:#000}"
            ".m{padding:12px}.id{font:600 18px system-ui;color:#fff}"
            # Чип нарисован как в приложении: тёмная плашка со скруглением, ровно под кадром.
            # Это единственная строка на карточке, которую человек действительно читает, поэтому
            # она стоит первой и крупнее диагностики.
            ".chip{display:inline-block;background:rgba(255,255,255,.14);color:#fff;"
            "border-radius:999px;padding:4px 10px;font-size:13px;margin-top:8px}"
            ".off{color:#d9c08a;font-size:12px;margin-top:6px}"
            ".t{color:#8fb8c9;font-size:12px;margin-top:8px;"
            "border-top:1px solid #2b2b2b;padding-top:8px}"
            ".s{color:#8a8a8a;font-size:12px;margin-top:4px}</style>",
            f"<h1>Образы дня · {len(cards)} шт.</h1>"
            "<p style='color:#9a9a9a;max-width:66ch'>Плашка под кадром — то, что читает человек: "
            "она собрана как на клиенте и пересчитана по ПОГОДЕ СЕЙЧАС, ровно как в приложении. "
            "У образов прошлых дней такой плашки в приложении уже нет, для них это ответ на "
            "вопрос «что бы он увидел, открой он образ сейчас». Ниже, за чертой, служебное: "
            "погоды на момент сборки в базе нет, поэтому окно считается по составу.</p>"
            "<div class=g>",
        ]
        for look_id, src, cap, off, temp, meta, comp in cards:
            # Экранируем ВСЁ, что пришло из БД: название вещи пишет человек, и «<» в нём — не
            # экзотика, а обычный размер («платье <M>»). Без escape такая строка молча съедает
            # кусок разметки, а в худшем случае вносит в страницу чужой тег.
            off_html = f"<div class=off>{esc(off)}</div>" if off else ""
            html.append(
                f'<div class=c><img src="{esc(src)}" loading=lazy>'
                f"<div class=m><div class=id>look {look_id}</div>"
                f"<div class=chip>{esc(cap)}</div>{off_html}"
                f"<div class=t>{esc(temp)}</div>"
                f"<div class=s>{esc(meta)}</div><div class=s>{esc(comp)}</div></div></div>"
            )
        html.append("</div>")
        from app.services.storage import storage_key

        key = storage_key("html", "tryon")
        await storage.put(key, "".join(html).encode(), "text/html; charset=utf-8")
        print("\nГАЛЕРЕЯ (ссылка живёт час, файл уберёт свип сирот через сутки):")
        print(storage.url(key))

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
