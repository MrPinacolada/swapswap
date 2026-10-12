"""Состояние картинки GPT у поста образа дня (спека tg-autopost §16, D-180).

Чистые функции над `AutopostPost.data["gpt_image"]` без базы и сети: их читают сериализация
поста для CRM (`service.posts_out`), кнопка и крон (`gpt_image.start`) и задача воркера
(`gpt_image.run`). Отдельный модуль по той же причине, что `packshot_state`: `service`
импортирует его, а `gpt_image` импортирует `service` — в одном модуле вышел бы цикл.

Запись — `{status, error, started_at, token}`:
- нет ключа → не запускали (в CRM `null`);
- `pending` → воркер рисует. Дольше `STALE` — считается `failed` при чтении («не дождались
  ответа»), в базу не пишется: иначе остановленный посреди работы воркер запер бы кнопку
  «Нарисовать GPT» навсегда. Задача, стартовавшая после порога, ничего не делает и не платит;
- `done` → картинка применена: она в `custom_image_key` поста (§15), в CRM бейдж «картинка GPT»;
- `failed` → `error` словами для CRM, повтор той же кнопкой.

`token` — метка запуска: воркер пишет итог, только если метка та же. «Своя картинка» руками и
«Вернуть собранный» снимают запись целиком, и поздний результат воркера выбрасывается.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.core.config import Settings
from app.models.autopost import AutopostPost

#: Ключ записи в `AutopostPost.data`.
KEY = "gpt_image"
PENDING, DONE, FAILED = "pending", "done", "failed"
#: `pending` дольше этого — прогон прерван (владелец 08.10: «как пэкшоты»). С запасом над двумя
#: запросами по таймауту (один повтор) и очередью медиа-воркера.
STALE = timedelta(minutes=15)
STALE_ERROR = "не дождались ответа, повтори"
#: Качество из перечня OpenAI Images API (`quality` у `gpt-image-1`, типы python-SDK на 08.10).
QUALITIES = frozenset({"low", "medium", "high", "xhigh", "max", "auto"})

#: Запас задачи сверх двух запросов к OpenAI: фото вещей с CDN, S3, JPEG.
JOB_MARGIN_SEC = 60
#: Минимум на ожидание в медиа-очереди между постановкой и стартом задачи.
QUEUE_WAIT_MIN_SEC = 300


def job_timeout_sec(s: Settings) -> int:
    """Таймаут ARQ задачи: два запроса по `autopost_gpt_image_timeout_sec` (один повтор) плюс
    запас, но так, чтобы постановка + ожидание + работа уложились в `STALE`: иначе CRM показала
    бы «не дождались», модератор нажал бы снова (новая картинка, новые деньги), а прежняя задача
    ещё рисовала бы. По умолчанию 2 × 120 + 60 = 300 с; потолок 900 − 300 = 600 с."""
    stale = int(STALE.total_seconds())
    want = 2 * max(int(s.autopost_gpt_image_timeout_sec or 120), 1) + JOB_MARGIN_SEC
    return min(want, stale - QUEUE_WAIT_MIN_SEC)


def queue_expires_sec(s: Settings) -> int:
    """`_expires` постановки: задача, не начатая к сроку, выбрасывается очередью, а начатая в
    срок кончается (сама или по `job_timeout_sec`) раньше `STALE`."""
    return int(STALE.total_seconds()) - job_timeout_sec(s)


@dataclass(frozen=True)
class State:
    status: str
    error: str | None = None
    started_at: datetime | None = None
    token: str | None = None
    #: Текущая своя картинка поста нарисована GPT (tester §16 L-1): повтор поверх неё
    #: (`pending`/`failed`) флаг сохраняет, а ручная загрузка снимает запись целиком. По нему
    #: CRM выбирает бейдж «картинка GPT», а не по самому наличию записи.
    applied: bool = False


def entry(p: AutopostPost) -> dict[str, Any] | None:
    raw = (p.data or {}).get(KEY)
    return raw if isinstance(raw, dict) else None


def _parse_at(raw: Any) -> datetime | None:
    if not isinstance(raw, str):
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def read_state(p: AutopostPost, now: datetime) -> State | None:
    """Состояние для CRM и для проверки «уже рисует». Зависший `pending` (старше `STALE`) —
    `failed` с `STALE_ERROR`, без записи в базу."""
    e = entry(p)
    if e is None:
        return None
    status = str(e.get("status") or "")
    token = e.get("token") if isinstance(e.get("token"), str) else None
    started = _parse_at(e.get("started_at"))
    error = e.get("error") if isinstance(e.get("error"), str) else None
    applied = bool(e.get("applied"))
    if status == PENDING:
        if started is None or now - started > STALE:
            return State(
                FAILED, error=STALE_ERROR, started_at=started, token=token, applied=applied
            )
        return State(PENDING, started_at=started, token=token, applied=applied)
    if status == DONE:
        return State(DONE, started_at=started, token=token, applied=applied)
    if status == FAILED:
        return State(
            FAILED,
            error=error or "не получилось",
            started_at=started,
            token=token,
            applied=applied,
        )
    return None


def public_data(p: AutopostPost) -> dict[str, Any]:
    """`data` поста для CRM: без метки запуска `token` (security §16 L-2) — это внутренняя
    ограда итога воркера, модератору она ни к чему."""
    data = dict(p.data or {})
    e = data.get(KEY)
    if isinstance(e, dict) and "token" in e:
        data[KEY] = {k: v for k, v in e.items() if k != "token"}
    return data


def with_entry(p: AutopostPost, value: dict[str, Any] | None) -> None:
    """Записать (или снять, `None`) запись в `data` поста. JSONB не видит правку вложенного
    dict на месте — только копию целиком и присваивание."""
    data = dict(p.data or {})
    if value is None:
        data.pop(KEY, None)
    else:
        data[KEY] = value
    p.data = data


def unavailable_reason(s: Settings) -> str | None:
    """Почему картинку GPT сейчас не нарисовать (кнопка показывает причину) — по env API, как
    `packshots.unavailable_reason`; воркер рисует по своему env, ему нужны те же флаг и ключ.
    Чужое качество закрывает кнопку до запроса, а не падает на старте: это не прод-гард."""
    if not s.autopost_gpt_image_enabled:
        return "Картинки GPT выключены (AUTOPOST_GPT_IMAGE_ENABLED)."
    if not s.openai_api_key:
        return "OpenAI не настроен: нет ключа OPENAI_API_KEY."
    if not s.openai_base_url.lower().startswith("https://"):
        # Ключ едет в заголовке: по http его увидит и прокси, и любой по пути (security §16 L-1).
        return "OPENAI_BASE_URL должен начинаться с https://."
    if s.autopost_gpt_image_quality not in QUALITIES:
        return (
            f"Неизвестное качество «{s.autopost_gpt_image_quality}» "
            f"(AUTOPOST_GPT_IMAGE_QUALITY): нужно одно из {', '.join(sorted(QUALITIES))}."
        )
    return None


# ── подпись под вещами на картинке ───────────────────────────────────────────────────────────
#
# Владелец 12.10: правка текста поста в CRM в картинку не попадала, на неё уходила фраза
# стилиста как есть. Теперь подпись картинки — отдельное поле поста: пока его не трогали, это
# фраза стилиста с заглавной; модератор может переписать её или стереть (тогда строки на
# картинке нет) до запуска GPT.

#: Ключ в `AutopostPost.data`: строка (пустая — «без подписи»); нет ключа — фраза стилиста.
SUBTITLE_KEY = "image_subtitle"
#: Одна строка курсивом под заголовком постера; длиннее подпись ужимается кеглем, ещё длиннее не
#: влезет в ширину холста.
SUBTITLE_MAX_CHARS = 90


def image_subtitle(p: AutopostPost) -> str | None:
    """Подпись под вещами, которая уйдёт в картинку GPT: правка модератора, иначе фраза
    стилиста (`data.values.mood`) с заглавной. `None` — строки на картинке не будет."""
    data = p.data or {}
    if SUBTITLE_KEY in data:
        edited = data.get(SUBTITLE_KEY)
        return edited if isinstance(edited, str) and edited else None
    mood = (data.get("values") or {}).get("mood")
    if not isinstance(mood, str) or not mood:
        return None
    return mood[:1].upper() + mood[1:]


def subtitle_edited(p: AutopostPost) -> bool:
    return SUBTITLE_KEY in (p.data or {})
