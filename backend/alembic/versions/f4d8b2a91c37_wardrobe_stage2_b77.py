"""B-77 этап 2: looks.off_weather + бэкфилл warmth дефолтом по атомику.

Написана руками, не autogenerate (см. b4d2f0916ae7 — автогенерация здесь предлагает сносить
посторонние индексы). Два действия: колонка и одноразовый data-backfill.

Бэкфилл — SQL-ЗЕРКАЛО таблицы `weather_score.default_warmth()`, и источник правды — ОНА, а не
этот файл: миграция — одноразовый снимок для строк, заведённых до этапа 2 (в основном импорт из
ленты, где vision-warmth недостижим структурно). Новые записи получают дефолт в
`wardrobe_service`; менять правила надо там, эта миграция задним числом не правится.

Атомики с сознательным «дефолта нет» (FOOTWEAR_HOME, ACC_BELTS, ACC_JEWELRY) в CASE и WHERE
отсутствуют намеренно — их warmth остаётся NULL, это значение, а не пропуск.

Revision ID: f4d8b2a91c37
Revises: e7f2a9c45d18
Create Date: 2026-08-28
"""

import sqlalchemy as sa
from alembic import op

revision = "f4d8b2a91c37"
down_revision = "e7f2a9c45d18"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # §5 п.1: образ собран МИМО погоды — честная подпись вместо молчания. Бэкфилл легаси-строкам
    # не нужен (BA FR-3.1): образы дня живут ≤ 14 дней, а сохранённые до колонки образы погодных
    # полей не имели вовсе — server_default=false и есть правда о них.
    op.add_column(
        "looks",
        sa.Column("off_weather", sa.Boolean(), nullable=False, server_default="false"),
    )
    # WHERE warmth IS NULL — живой vision-warmth дефолт не перетирает никогда (FR-1.3).
    op.execute(
        """
        UPDATE wardrobe_items SET warmth = CASE category_key
            WHEN 'TOPS_TSHIRTS' THEN 'LIGHT'
            WHEN 'TOPS_SHIRTS' THEN 'MID'
            WHEN 'TOPS_SWEATERS' THEN 'WARM'
            WHEN 'TOPS_HOODIES' THEN 'WARM'
            WHEN 'TOPS_TOPS' THEN 'LIGHT'
            WHEN 'BOTTOMS_JEANS' THEN 'MID'
            WHEN 'BOTTOMS_PANTS' THEN 'MID'
            WHEN 'BOTTOMS_SKIRTS' THEN 'LIGHT'
            WHEN 'BOTTOMS_SHORTS' THEN 'LIGHT'
            WHEN 'BOTTOMS_LEGGINGS' THEN 'MID'
            WHEN 'DRESSES_DRESSES' THEN 'MID'
            WHEN 'DRESSES_JUMPSUITS' THEN 'MID'
            WHEN 'DRESSES_SUNDRESSES' THEN 'LIGHT'
            WHEN 'OUTERWEAR_JACKETS' THEN 'MID'
            WHEN 'OUTERWEAR_COATS' THEN 'WARM'
            WHEN 'OUTERWEAR_PUFFERS' THEN 'WARM'
            WHEN 'OUTERWEAR_RAINCOATS' THEN 'LIGHT'
            WHEN 'OUTERWEAR_VESTS' THEN 'MID'
            WHEN 'FOOTWEAR_SNEAKERS' THEN 'MID'
            WHEN 'FOOTWEAR_BOOTS' THEN 'WARM'
            WHEN 'FOOTWEAR_SHOES' THEN 'MID'
            WHEN 'FOOTWEAR_SANDALS' THEN 'LIGHT'
            WHEN 'ACC_HATS' THEN 'WARM'
            WHEN 'ACC_SCARVES' THEN 'WARM'
            WHEN 'ACC_GLOVES' THEN 'WARM'
            WHEN 'ACC_GLASSES' THEN 'LIGHT'
        END::wardrobe_warmth
        WHERE warmth IS NULL AND category_key IN (
            'TOPS_TSHIRTS', 'TOPS_SHIRTS', 'TOPS_SWEATERS', 'TOPS_HOODIES', 'TOPS_TOPS',
            'BOTTOMS_JEANS', 'BOTTOMS_PANTS', 'BOTTOMS_SKIRTS', 'BOTTOMS_SHORTS',
            'BOTTOMS_LEGGINGS', 'DRESSES_DRESSES', 'DRESSES_JUMPSUITS', 'DRESSES_SUNDRESSES',
            'OUTERWEAR_JACKETS', 'OUTERWEAR_COATS', 'OUTERWEAR_PUFFERS', 'OUTERWEAR_RAINCOATS',
            'OUTERWEAR_VESTS', 'FOOTWEAR_SNEAKERS', 'FOOTWEAR_BOOTS', 'FOOTWEAR_SHOES',
            'FOOTWEAR_SANDALS', 'ACC_HATS', 'ACC_SCARVES', 'ACC_GLOVES', 'ACC_GLASSES'
        )
        """
    )


def downgrade() -> None:
    op.drop_column("looks", "off_weather")
    # Бэкфилл warmth не откатывается: дефолт от живого vision-значения задним числом не отличить,
    # а обнулить всё значило бы стереть и настоящие данные. Ошибку в таблице чинит следующая
    # data-миграция, не даунгрейд.
