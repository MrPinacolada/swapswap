"""Состояние пэкшотов вещей образа дня на посте (спека tg-autopost §12.1).

Чистые функции над `AutopostPost.packshots` — без базы и сети: их читают и сериализация поста
для CRM (`service.posts_out`), и одобрение, и задача воркера (`packshots.py`).

Запись по вещи — `{"<product_id>": {status, key, error, token, started_at, attempts}}`:
- нет записи → `none` (пэкшот не запускали);
- `pending` → воркер работает. Дольше `STALE` — прогон считается прерванным и показывается как
  `failed` (воркер остановили посреди работы; иначе кнопка «Пэкшотить заново» была бы заперта
  навсегда);
- `done` → `key` указывает на PNG в `tgpost/packshots/<post_id>/<product_id>.png`;
- `failed` → `error` словами для CRM.

Служебный ключ `_rendered` — `image_key` креатива, нарисованного из пэкшотов ВСЕХ вещей. Образ
готов к публикации, только когда пэкшоты готовы И текущий креатив — именно этот: иначе между
последним пэкшотом и перерисовкой (или при её сбое) ушёл бы креатив с сырыми фото.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.core.config import Settings
from app.services.storage import StorageProvider

#: Публичный префикс пэкшотов (`storage._PUBLIC_PREFIXES`): фото товаров магазинов, ПД нет.
PREFIX = "tgpost/packshots/"
#: `pending` дольше этого — прогон прерван. С запасом над таймаутом fashn (60 с по умолчанию)
#: и очередью медиа-воркера.
STALE = timedelta(minutes=15)
STALE_ERROR = "прогон прервался, повтори"

#: Запас задачи сверх бюджета fashn: кадр с CDN, обработка, S3, рендер креатива.
JOB_MARGIN_SEC = 120
#: Минимум на ожидание в медиа-очереди между постановкой и стартом задачи.
QUEUE_WAIT_MIN_SEC = 300


def job_timeout_sec(s: Settings) -> int:
    """Таймаут ARQ задачи пэкшота (§12.4, security L): бюджет fashn + запас, но так, чтобы
    постановка + ожидание + работа целиком укладывались в `STALE`. Иначе CRM показала бы вещь
    «прервался», модератор нажал бы «заново» (новый кредит), а прежняя задача ещё платила бы
    fashn. По умолчанию 60 + 120 = 180 с; потолок — 900 − 300 = 600 с."""
    stale = int(STALE.total_seconds())
    want = max(int(s.bg_removal_packshot_timeout_sec or 60), 1) + JOB_MARGIN_SEC
    return min(want, stale - QUEUE_WAIT_MIN_SEC)


def queue_expires_sec(s: Settings) -> int:
    """`_expires` постановки: задача, не начатая к этому сроку, выбрасывается очередью — и
    задача, начатая в срок, кончается (сама или по `job_timeout_sec`) раньше `STALE`."""
    return int(STALE.total_seconds()) - job_timeout_sec(s)


NONE, PENDING, DONE, FAILED = "none", "pending", "done", "failed"
#: Служебный ключ в `packshots`: креатив, нарисованный из пэкшотов всех вещей.
RENDERED = "_rendered"
#: §14.2: отпечаток раскладки (`scene.signature`), из которой нарисован `_rendered`. У шаблона
#: со слотами (без холста) — None.
RENDERED_LAYOUT = "_rendered_layout"


@dataclass(frozen=True)
class MemberState:
    status: str
    key: str | None = None
    error: str | None = None
    attempts: int = 0
    #: Размер готового пэкшота (§14.2: автораскладка считается от него). None у записей до §14 —
    #: перерисовка дописывает его из файла.
    w: int | None = None
    h: int | None = None


def key_for(post_id: int, product_id: int) -> str:
    return f"{PREFIX}{post_id}/{product_id}.png"


def _parse_at(raw: Any) -> datetime | None:
    if not isinstance(raw, str):
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def member(packshots: dict[str, Any] | None, product_id: int, now: datetime) -> MemberState:
    entry = (packshots or {}).get(str(product_id))
    if not isinstance(entry, dict):
        return MemberState(NONE)
    status = str(entry.get("status") or NONE)
    attempts = int(entry.get("attempts") or 0)
    key = entry.get("key") if isinstance(entry.get("key"), str) else None
    error = entry.get("error") if isinstance(entry.get("error"), str) else None
    if status == PENDING:
        started = _parse_at(entry.get("started_at"))
        if started is None or now - started > STALE:
            return MemberState(FAILED, key=key, error=STALE_ERROR, attempts=attempts)
        return MemberState(PENDING, key=key, attempts=attempts)
    if status == DONE and key:
        w, h = entry.get("w"), entry.get("h")
        dims = isinstance(w, int) and isinstance(h, int) and w > 0 and h > 0
        return MemberState(
            DONE, key=key, attempts=attempts, w=w if dims else None, h=h if dims else None
        )
    if status == FAILED:
        return MemberState(FAILED, key=key, error=error or "не получилось", attempts=attempts)
    return MemberState(NONE)


def member_ids(members: list[dict[str, Any]] | None) -> list[int]:
    return [int(m["product_id"]) for m in members or [] if m.get("product_id") is not None]


def all_done(packshots: dict[str, Any] | None, ids: list[int], now: datetime) -> bool:
    """У всех вещей образа готов пэкшот. Образ без вещей — нет: публиковать нечего."""
    return bool(ids) and all(member(packshots, pid, now).status == DONE for pid in ids)


def ready(
    packshots: dict[str, Any] | None, ids: list[int], now: datetime, image_key: str | None
) -> bool:
    """Образ можно публиковать: пэкшоты всех вещей готовы и креатив нарисован из них."""
    return (
        all_done(packshots, ids, now)
        and image_key is not None
        and (packshots or {}).get(RENDERED) == image_key
    )


def snapshot(packshots: dict[str, Any] | None, ids: list[int], now: datetime) -> list[Any]:
    """Отпечаток состояния вещей: перерисовка применяется, только если за время рендера он не
    сдвинулся (никто не запустил повтор по вещи)."""
    out: list[Any] = []
    for pid in ids:
        st = member(packshots, pid, now)
        out.append((pid, st.status, st.key, st.attempts))
    return out


def any_pending(packshots: dict[str, Any] | None, ids: list[int], now: datetime) -> bool:
    return any(member(packshots, pid, now).status == PENDING for pid in ids)


def url(storage: StorageProvider, st: MemberState) -> str | None:
    """Публичная ссылка на готовый пэкшот. Ключ у вещи постоянный, а повтор перезаписывает файл,
    поэтому `?v=` с номером попытки: иначе CDN и браузер показали бы прежний кадр."""
    if st.status != DONE or not st.key:
        return None
    return f"{storage.url(st.key)}?v={st.attempts}"
