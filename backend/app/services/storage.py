"""Photo storage behind a swappable interface (D-06: Timeweb S3 prod / MinIO dev / memory
in tests). TWO buckets, routed by KEY PREFIX (private-by-default):

- PUBLIC bucket (`items/`, `events/`, `models/`) — card photos, event covers, готовые фигуры для
  примерки. Bucket-level public-read → served by a direct, stable URL (no presigning). Not PD
  (things / venues / наш сток), EXIF-stripped, moderation rejects people-photos, keys are opaque.
- PRIVATE bucket (everything else: `avatars/`, `tryon/`, `tryon-src/`, `chat/`, `wardrobe/`,
  `moodboard/` — фото лица и фигуры из анкеты мудборда, D-182) — faces
  / body photos / private chat / personal wardrobe (own-garment photos may include home interiors,
  D-66). Read ONLY through a short-TTL presigned GET URL.

§3.3: граница «общее / личное» проходит здесь и тянет за собой ещё два следствия — режим рендера
(готовая фигура дешёвый, своё фото дорогой) и трансграничное согласие (D-122: сток его не требует).

⚠️ Способ передачи провайдеру к этой границе НЕ привязан: **fashn обе получает БАЙТАМИ**, и
готовую фигуру тоже — воркер читает её через `storage.get(body_key)` и кладёт в тело запроса
(`workers/look_tryon.py`). Здесь раньше было написано, что сток уходит ССЫЛКОЙ, раз лежит в
публичном бакете с постоянным адресом; правку про байты донесли до `model_presets.py` и
`tryon_model.py`, а этот файл пропустили — а открывают его как раз под вопросы про ПД. Ссылкой не
отдаём потому, что образ собирается цепочкой: модель шага N+1 — это выход шага N, то есть байты в
памяти, и ссылка сгодилась бы только на первый вызов из четырёх ради ~135 КБ тела запроса. Для
СВОЕГО фото байты вдобавок обязательны по существу: подписанная ссылка означала бы, что зарубежный
сервис выкачивает фотографию тела со своей стороны, мимо контролируемого выхода, — и что доступный
снаружи адрес личного фото вообще существует.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Protocol
from uuid import uuid4

from app.core.config import Settings

# Key prefixes served from the PUBLIC bucket (direct URL). Everything else → private (presigned).
#
# `guide/` — иллюстрации инструкций (пара «так / не так» для фото модели, §3.3). Отдельный
# префикс, а НЕ `models/`: под `models/` живут готовые фигуры, и `model_presets.is_preset_key`
# опознаёт их именно по нему. Положить туда картинки инструкции значило бы, что они считаются
# выбираемой фигурой — со всеми следствиями (удаление аккаунта их пощадит, а вот выбор человека
# мог бы на них указать).
#
# `shop/` — превью и пред-размытые полосы товаров магазинов (D-0.20, `services/shop_media.py`).
# Товарные фото с CDN магазина — не ПД и не наш пользовательский контент, ключ опаковый
# (`shop/{store_id}/{product_id}/{digest(src)}`), поэтому публичный бакет как у вещей.
#
# `tgpost/templates/`, `tgpost/posts/` — автопостинг в Telegram-канал (D-175/D-176): подложки
# шаблонов и готовые креативы. Они уходят в открытый канал, то есть публичны по назначению; ключи
# опаковые. Публичны ровно эти два подпрефикса, не весь `tgpost/`: копия фото вещи Даром для поста
# (`autopost-src/…`) — исходник с чужим фото, которое может так и не уйти в канал
# (отклонили, сгорел, аккаунт удалён), поэтому она живёт в приватном бакете (security L-1, 07.10).
_PUBLIC_PREFIXES: tuple[str, ...] = (
    "items/",
    "events/",
    "models/",
    "guide/",
    # Картинки 28 стилей анкеты v4 (наши, меняются без OTA): заливка scripts/upload_style4.py.
    "style4/",
    "shop/",
    "tgpost/templates/",
    "tgpost/posts/",
    # §12.1: пэкшоты вещей образа дня — фото товаров магазинов, ПД нет.
    "tgpost/packshots/",
    # §14.4: собранная сцена образа (те же пэкшоты на одном холсте) — для приложения.
    "tgpost/scenes/",
)


def is_public_key(key: str) -> bool:
    return key.startswith(_PUBLIC_PREFIXES)


# Security L-3 (D-182): фото лица и фигуры из анкеты мудборда смотрит только супер-админ по
# 10-минутной ссылке, и через 30 дней они удаляются. Годовой immutable-кэш оставлял бы копию в
# кэше браузера CRM на год после удаления — здесь `no-store`.
# Волна 5 (спека 4.1): коллаж, где может быть её лицо, картинка шеринга и копия её фото —
# без кэша на диске клиента и браузера CRM (security 22.10, L-1; тот же класс, что D-182 L-3).
# Фото из вопросов Нити — тоже (гейт 26.10, LOW-3): на них бывает она сама в примерочной.
_NO_STORE_PREFIXES: tuple[str, ...] = (
    "moodboard/",
    "mood/",
    "mood-share/",
    "mood-face/",
    # Мудборд v4: её фото лица и в рост (шаг 2.3) — как копии её фото волны 5.
    "mood4/",
    "stylist/",
)


def cache_control_for(key: str) -> str:
    """Заголовок `Cache-Control` объекта, задаётся при заливке. Ключи неизменяемые (opaque UUID,
    новая версия = новый ключ) → агрессивный immutable-кэш: клиент скачивает фото ровно один раз
    за всю жизнь установки (D-64 perf). private — для presigned-объектов (аватары/чат): шаред-кэшам
    хранить нельзя, диску клиента можно. Исключение — `_NO_STORE_PREFIXES`."""
    if key.startswith(_NO_STORE_PREFIXES):
        return "private, no-store"
    scope = "public" if is_public_key(key) else "private"
    return f"{scope}, max-age=31536000, immutable"


class StorageProvider(Protocol):
    async def put(self, key: str, data: bytes, content_type: str) -> None: ...
    async def get(self, key: str) -> bytes: ...
    async def delete(self, key: str) -> None: ...
    async def copy(self, src: str, dst: str) -> None: ...
    # `ttl_sec` — свой срок presigned-ссылки вместо `presigned_url_ttl_sec` (D-182: фото анкеты
    # мудборда в CRM живут 10 минут). На публичные ключи не влияет.
    def url(self, key: str, *, ttl_sec: int | None = None) -> str: ...
    async def list_keys(self, prefix: str) -> list[tuple[str, datetime]]: ...


def is_missing_object(exc: BaseException) -> bool:
    """Различает «объекта нет» и «хранилище недоступно» (D-142).

    Разница не педантичная: первое — состояние данных, за него честно просят перефотографировать;
    второе — НАШ сбой, и выдавать его за действие пользователя значит просить человека чинить нашу
    поломку, а заодно прятать отказ хранилища от мониторинга (422 не выглядит инцидентом).

    Классифицируем ЗДЕСЬ, а не у вызывающего: коды ошибок botocore — знание слоя хранилища, и
    вторая его копия в роутере разъехалась бы с первой.
    """
    if isinstance(exc, KeyError):  # MemoryStorageProvider
        return True
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return False
    code = response.get("Error", {}).get("Code")
    status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return code in {"NoSuchKey", "NoSuchBucket", "404"} or status == 404


class MemoryStorageProvider:
    """In-process storage for tests (no MinIO/docker needed)."""

    def __init__(self) -> None:
        self.store: dict[str, bytes] = {}
        # put-times для list_keys (ретеншн-свипы); ключи, положенные в store напрямую тестами,
        # получают "сейчас" на первом list_keys.
        self.put_at: dict[str, datetime] = {}

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        self.store[key] = data
        self.put_at[key] = datetime.now(UTC)

    async def get(self, key: str) -> bytes:
        return self.store[key]

    async def delete(self, key: str) -> None:
        self.store.pop(key, None)
        self.put_at.pop(key, None)

    async def copy(self, src: str, dst: str) -> None:
        self.store[dst] = self.store[src]
        self.put_at[dst] = datetime.now(UTC)

    def url(self, key: str, *, ttl_sec: int | None = None) -> str:
        return key if key.startswith("http") else f"memory://{key}"

    async def list_keys(self, prefix: str) -> list[tuple[str, datetime]]:
        out: list[tuple[str, datetime]] = []
        for key in self.store:
            if key.startswith(prefix):
                out.append((key, self.put_at.setdefault(key, datetime.now(UTC))))
        return out


class S3StorageProvider:
    """S3-compatible (MinIO / Timeweb, D-06). Two buckets routed by prefix: PUBLIC objects get a
    direct URL off `s3_public_url_base`, PRIVATE objects a short-TTL presigned GET. One client + one
    credential pair for both buckets (Timeweb: canonical path-style on the API host)."""

    def __init__(self, settings: Settings) -> None:
        import boto3
        from botocore.config import Config

        self._public_bucket = settings.s3_public_bucket
        self._private_bucket = settings.s3_private_bucket
        self._public_base = settings.s3_public_url_base.rstrip("/")
        self._ttl = settings.presigned_url_ttl_sec
        self._presigned_host = settings.s3_presigned_host_override
        # Таймауты заданы ЯВНО. Без них botocore берёт свои 60 с на соединение и 60 на чтение,
        # умножает на повторы — и недоступный эндпоинт молча висит минутами: ни строки в лог, ни
        # исключения. На проде это залипший обработчик запроса, в скриптах — «завис чот»
        # (2026-08-25: заливка стока с эндпоинтом, до которого нет маршрута).
        #
        # Соединение обязано устанавливаться быстро — 10 с с запасом; чтение/запись держим
        # длинными, через этот же клиент едут фото до 8 МБ.
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint,
            region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=10,
                read_timeout=60,
                retries={"max_attempts": 3, "mode": "standard"},
            ),
        )

    def _bucket(self, key: str) -> str:
        return self._public_bucket if is_public_key(key) else self._private_bucket

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self._bucket(key),
            Key=key,
            Body=data,
            ContentType=content_type,
            CacheControl=cache_control_for(key),  # immutable на год, кроме `moodboard/`
        )

    async def get(self, key: str) -> bytes:
        def _read() -> bytes:
            obj = self._client.get_object(Bucket=self._bucket(key), Key=key)
            return bytes(obj["Body"].read())

        return await asyncio.to_thread(_read)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._client.delete_object, Bucket=self._bucket(key), Key=key)

    async def copy(self, src: str, dst: str) -> None:
        """Копия объекта внутри хранилища. Нужна там, где один и тот же кадр обязан принадлежать
        ДВУМ строкам сразу (D-119: образ дня, сохранённый к себе).

        Почему копия, а не общий ключ: и `delete_look`, и ретеншн-свип старых слейтов удаляют файл
        по своему ключу и о втором владельце не знают. Общий ключ означал бы, что удаление одного
        образа молча ломает картинку у другого.

        Копирование на стороне провайдера: байты не ходят через нас. Оба ключа обязаны жить в одном
        бакете — здесь так и есть, кадры примерки все приватные."""
        await asyncio.to_thread(
            self._client.copy_object,
            Bucket=self._bucket(dst),
            Key=dst,
            CopySource={"Bucket": self._bucket(src), "Key": src},
        )

    async def list_keys(self, prefix: str) -> list[tuple[str, datetime]]:
        """Ключи под префиксом + LastModified (для ретеншн-свипов, напр. осиротевшие tryon-src/).
        Бакет выбирается префиксом, как везде; пагинация — до конца листинга."""

        def _list() -> list[tuple[str, datetime]]:
            out: list[tuple[str, datetime]] = []
            paginator = self._client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self._bucket(prefix), Prefix=prefix):
                for obj in page.get("Contents", []):
                    out.append((str(obj["Key"]), obj["LastModified"]))
            return out

        return await asyncio.to_thread(_list)

    def url(self, key: str, *, ttl_sec: int | None = None) -> str:
        if key.startswith("http"):  # already a full URL (e.g. dev-seeded) — pass through
            return key
        if is_public_key(key):  # bucket-level public → stable direct URL, no presigning
            return f"{self._public_base}/{key}"
        presigned = str(
            self._client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self._private_bucket, "Key": key},
                ExpiresIn=ttl_sec or self._ttl,
            )
        )
        # D-64 фаза 2: клиенту отдаём наш гео-ведомый хост (VPN-юзеры едут через релей);
        # подпись остаётся валидной — Traefik восстанавливает исходный Host при проксировании.
        # Подменяется ТОЛЬКО netloc: путь и query (сама подпись) не трогаются.
        if self._presigned_host:
            scheme_end = presigned.index("://") + 3
            host_end = presigned.index("/", scheme_end)
            presigned = f"https://{self._presigned_host}{presigned[host_end:]}"
        return presigned


def storage_key(ext: str, prefix: str) -> str:
    """Server-generated opaque key — client filename is never trusted (no path traversal). `prefix`
    both segments the object namespace AND picks the bucket (see _PUBLIC_PREFIXES): "events" →
    public bucket; "wardrobe"/"tryon"/"tryon-src" → private bucket. Без значения по умолчанию:
    прежний дефолт `items` (вещи Даром) клал в ПУБЛИЧНЫЙ бакет всё, что забыло назвать префикс."""
    return f"{prefix}/{uuid4().hex}.{ext}"


def make_storage(settings: Settings) -> StorageProvider:
    if settings.storage_backend == "s3":
        return S3StorageProvider(settings)
    return MemoryStorageProvider()
