"""Константы коллажа мудборда (`21-wave5-spec.md`). В env — только то, что меняется от
окружения: выключатель `MOOD_COLLAGE_ENABLED`, провайдер `MOOD_IMAGE_PROVIDER` (запасной OpenAI
переключением env, решение 22.10) и ключ `HIGGSFIELD_CREDENTIALS`. Остальное правится кодом
(владелец 23.10).
"""

from __future__ import annotations

from typing import Final

#: Модель Higgsfield — выбор eval 22.10 (шаг 10): Qwen Image 3 edit с текстом `mp-3`.
MODEL: Final = "alibaba/qwen-image-3/edit"
HIGGSFIELD_BASE_URL: Final = "https://api.higgsfield.ai"
#: Запасной OpenAI — свои модель и качество, не `autopost_gpt_image_*`.
OPENAI_MODEL: Final = "gpt-image-1"
OPENAI_QUALITY: Final = "medium"

#: Генерация: опрос до этого срока, потом отмена в очереди или «оплачено» в работе (3.2).
GEN_TIMEOUT_SEC: Final = 120
#: Не больше N генераций одновременно на весь сервис: у Higgsfield около 4, сверх — 400 (3.4).
GEN_CONCURRENCY: Final = 3
#: Суточный потолок расхода на генерацию по всем, $ по оценке провайдера (решение 22.10).
USD_PER_DAY: Final = 5
#: Платных генераций на человека за сутки — и удачных, и брака. Сбой лимит не тратит, но и не
#: даёт одному человеку жечь суточный потолок сервиса без конца (security 22.10, M-1).
GEN_PER_USER_DAY: Final = 8
#: Цена генерации, когда `/estimate` суммы не дал (Flare отдаёт описание, сбой сети): потолок в
#: сутки не должен молча выключаться на нуле (security 22.10, M-2). По верхней цене eval.
USD_FALLBACK_MICRO: Final = 200_000

#: Сборка дольше — свип ставит `failed(timeout)` без списания (2.7). В работе — от старта:
#: худший путь (текст, проверка снимка, место 30 с, две генерации по 120 с с ожиданием на 400,
#: проверки) ~370 с — 480 с запасом (tester 22.10, L-7).
BUILD_STALE_SEC: Final = 480
#: Демо-логин сторов: свой суточный потолок на общий аккаунт, всегда без её фото (5.5).
DEMO_PER_DAY: Final = 3
#: Версия текста экрана «Нарисовать с тобой?» (M10⁰): пишется в журнал согласий и в сборку.
FACE_CONSENT_V: Final = "mf-1"
