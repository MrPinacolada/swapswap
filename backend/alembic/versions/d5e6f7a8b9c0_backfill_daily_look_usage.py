"""D-138 (амендмент 2026-09-07): бэкфилл журнала `feature_usage(daily_look)` из живых образов дня.

Миграция ДАННЫХ, схема не меняется. Журнал расхода пишется воркером с `USAGE_SINCE`
(2026-09-08), а образы дня рендерились с 2026-08-25; за это окно их вызовы fashn лежат в
анонимных событиях прогона вперемешку с ручной примеркой, и сетка «Деньги → Фичи» показывала
«Образ дня» нулём (прод 2026-09-07: 17 вызовов за 1–7 сентября — все в «Примерке образа»).
Строки образов дня различают виды точно, но живут 14 дней — окно точного счёта закрывается
само. Поэтому одноразовая миграция, а не расчёт на лету: см. докстринг
`app/services/feature_usage_backfill.py` (там же — что считается вызовом и как устроен откат).

Текст запроса импортируется из сервиса, чтобы тест и миграция гоняли ОДИН SQL; параметры
заморожены здесь литералами: миграция — снимок момента, за движением `USAGE_SINCE` и капа
цепочки в приложении она следовать не должна.

На пустой базе — no-op. Повторный прогон — no-op (`NOT EXISTS` по образу).

Revision ID: d5e6f7a8b9c0
Revises: d1e2f3a4b5c6
Create Date: 2026-09-08
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from alembic import op

from app.services.feature_usage_backfill import BACKFILL_DAILY_LOOK_SQL, ROLLBACK_DAILY_LOOK_SQL

revision = "d5e6f7a8b9c0"
down_revision = "d1e2f3a4b5c6"
branch_labels = None
depends_on = None

_log = logging.getLogger("alembic.runtime.migration")

#: `money_monthly.USAGE_SINCE` = 2026-09-08 00:00 МСК на момент написания. Образы, созданные с
#: этого момента, журналирует воркер; строки раньше него — восстанавливаемая история.
_USAGE_SINCE_UTC = datetime(2026, 9, 7, 21, 0, tzinfo=UTC)
#: `Settings.wardrobe_tryon_chain_max_garments` на момент написания (owner 2026-08-26, D-122).
_CHAIN_MAX_GARMENTS = 4


def upgrade() -> None:
    rows = op.get_bind().execute(
        BACKFILL_DAILY_LOOK_SQL, {"since": _USAGE_SINCE_UTC, "cap": _CHAIN_MAX_GARMENTS}
    )
    _log.info("daily_look backfill: вставлено строк журнала — %s", len(rows.all()))


def downgrade() -> None:
    rows = op.get_bind().execute(ROLLBACK_DAILY_LOOK_SQL, {"since": _USAGE_SINCE_UTC})
    _log.info("daily_look backfill: удалено строк журнала — %s", len(rows.all()))
