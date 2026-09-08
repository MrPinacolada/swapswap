"""D-138 (амендмент 2026-09-07): бэкфилл `feature_usage(daily_look)` из живых образов дня.

Зачем. Журнал расхода пишется воркером с `USAGE_SINCE` (2026-09-08), а образы дня рендерились
с 2026-08-25. За эти две недели их вызовы fashn сидят в анонимных событиях прогона вместе с ручной
примеркой, и сетка «Фичи» показывала «Образ дня» нулём, а его рендеры — в «Примерке образа».
Единственный источник, который различает образ дня и ручную примерку, — строка `looks` с
`daily_on IS NOT NULL`, и она живёт 14 дней (`daily_look_service._prune`). То есть окно, в
котором раздельный счёт восстановим точно, закрывается само, день за днём. Отсюда — миграция
данных, а не расчёт на лету: расчёт «худел» бы задним числом (ревью 14 W-4), миграция ловит
момент один раз и кладёт результат туда, откуда он уже не исчезнет.

Что считается вызовом. Ровно то, что делал воркер (`api/wardrobe._enqueue_renders` →
`look_tryon.build_plan` → срез по капу): надеваемые слоты образа в порядке цепочки
(BOTTOM → TOP → DRESS → OUTERWEAR → FOOTWEAR), не больше `cap` штук; BAG/ACCESSORY в fashn не
уходят. Частичный кадр (`tryon_failed_slot`) — шаги до упавшего включительно: упавший у
провайдера шаг тоже оплачен (06 §2.6). Образы без кадра (`tryon_result_key IS NULL`) не
восстанавливаются: у них либо не было ни одного вызова, либо упал первый шаг — различить нечем,
и на проде таких за окно нет (`look_tryon_failed` = 0).

Момент вызова — `looks.created_at`: образ дня ставится на отрисовку в том же запросе, что его
создал, и рендерится в пределах минут. `updated_at` не годится — его двигают `shown_at` и
`hidden_at`.

Идемпотентность — `NOT EXISTS` по `(feature, ref_id)`: второй прогон не вставляет ничего; строка,
записанная воркером на тот же образ (журнал включили вечером 07.09), тоже блокирует бэкфилл.
Откат удаляет только то, что вставил бэкфилл: строки `daily_look` до границы, у которых либо
образа уже нет, либо `created_at` совпадает с `looks.created_at` (воркер пишет `now()` спустя
секунды после создания образа — совпасть до микросекунды он не может).

Показы (`daily_look_revealed`) НЕ восстанавливаются: `users.daily_look_revealed_on` держит только
последний день, а `looks.shown_at` — момент выдачи слейта, не полноэкранного показа. Поэтому
«впустую» считается только с `USAGE_SINCE` (`money_monthly._daily_waste_by_month`), иначе каждый
восстановленный рендер выглядел бы как рендер без показа.

Модуль — лист: только SQLAlchemy, без настроек и моделей, чтобы миграция могла импортировать
текст запроса, не поднимая приложение. Параметры (`since`, `cap`) миграция передаёт своими
замороженными литералами: миграция — снимок момента, за движением констант приложения она
следовать не должна.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import TextClause, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

#: Позиция слота в цепочке — зеркало `services/look_tryon._CHAIN_ORDER`. Слоты вне списка
#: (BAG, ACCESSORY) дают NULL и отсекаются условием `IS NOT NULL`.
_CHAIN_POS = (
    "CASE {col} WHEN 'BOTTOM' THEN 1 WHEN 'TOP' THEN 2 WHEN 'DRESS' THEN 3 "
    "WHEN 'OUTERWEAR' THEN 4 WHEN 'FOOTWEAR' THEN 5 END"
)

# S608: запрос собирается из константных фрагментов (`_CHAIN_POS` подставляет имена колонок из
# литералов), пользовательского ввода в строке нет, `since`/`cap` едут bind-параметрами — тот же
# довод, что у `scripts/money_crosscheck.py`.
_ITEM_POS = _CHAIN_POS.format(col="li.slot::text")
_FAILED_POS = _CHAIN_POS.format(col="l.tryon_failed_slot")
_BACKFILL_SQL = f"""
INSERT INTO feature_usage (feature, user_id, calls, ref_id, created_at)
SELECT 'daily_look', l.user_id, GREATEST(1, LEAST(:cap, count(li.id))), l.id, l.created_at
FROM looks l JOIN look_items li ON li.look_id = l.id
WHERE l.daily_on IS NOT NULL AND l.tryon_result_key IS NOT NULL
  AND l.created_at < :since
  AND {_ITEM_POS} IS NOT NULL
  AND (l.tryon_failed_slot IS NULL OR {_ITEM_POS} <= {_FAILED_POS})
  AND NOT EXISTS (SELECT 1 FROM feature_usage fu
                  WHERE fu.feature = 'daily_look' AND fu.ref_id = l.id)
GROUP BY l.id, l.user_id, l.created_at
RETURNING id
"""  # noqa: S608
BACKFILL_DAILY_LOOK_SQL: TextClause = text(_BACKFILL_SQL)

ROLLBACK_DAILY_LOOK_SQL: TextClause = text(
    "DELETE FROM feature_usage fu WHERE fu.feature = 'daily_look' AND fu.created_at < :since "
    "AND NOT EXISTS (SELECT 1 FROM looks l "
    "WHERE l.id = fu.ref_id AND l.created_at <> fu.created_at) "
    "RETURNING id"
)


async def backfill_daily_look_usage(
    session: AsyncSession | AsyncConnection, *, since: datetime, cap: int
) -> int:
    """Вставить недостающие строки `daily_look` по живым образам дня, созданным до `since`.
    Возвращает число вставленных строк; повторный вызов — 0. Транзакцию держит вызывающий."""
    result = await session.execute(BACKFILL_DAILY_LOOK_SQL, {"since": since, "cap": cap})
    return len(result.all())


async def rollback_daily_look_usage(
    session: AsyncSession | AsyncConnection, *, since: datetime
) -> int:
    """Удалить то, что вставил `backfill_daily_look_usage` (см. докстринг модуля про маркер)."""
    result = await session.execute(ROLLBACK_DAILY_LOOK_SQL, {"since": since})
    return len(result.all())
