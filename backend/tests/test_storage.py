"""Two-bucket storage routing (D-06): items/ + events/ → PUBLIC bucket (direct URL, no presign);
everything else → PRIVATE bucket (presigned GET). Routing is by key prefix, private-by-default."""

from __future__ import annotations

import boto3
import pytest

from app.core.config import Settings
from app.services.storage import S3StorageProvider, is_public_key


def test_is_public_key_is_private_by_default() -> None:
    assert is_public_key("items/abc.jpg")
    assert is_public_key("events/cover.jpg")
    for k in ("avatars/x.jpg", "tryon/x.jpg", "tryon-src/x.jpg", "chat/x.jpg", "misc/x.jpg"):
        assert not is_public_key(k)  # faces / body / chat / unknown → private


def test_autopost_prefixes_public_only_for_channel_files() -> None:
    """Security L-1 (07.10): в канал уходят подложки и креативы — они публичные; копия фото вещи
    Даром для поста о сделке — приватная, как и любой другой `tgpost/`-ключ вне этих четырёх.
    §12.1: пэкшоты вещей образа — фото товаров магазинов, тоже публичные; §14.4: собранная из
    них сцена (приложению прямой ссылкой) — тоже."""
    assert is_public_key("tgpost/templates/look-3.png")
    assert is_public_key("tgpost/posts/abc.jpg")
    assert is_public_key("tgpost/packshots/12/345.png")
    assert is_public_key("tgpost/scenes/12-ab12cd34ef56.png")
    for k in ("autopost-src/deals/abc.jpg", "tgpost/deals/abc.jpg", "tgpost/other.jpg"):
        assert not is_public_key(k)


def _s3_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        storage_backend="s3",
        s3_endpoint="http://minio:9000",
        s3_public_bucket="swap-public",
        s3_private_bucket="swap-private",
        s3_public_url_base="https://cdn.example/swap-public",
    )


class _FakeS3Client:
    def generate_presigned_url(self, *_a: object, **_k: object) -> str:
        return "PRESIGNED"


def test_s3_url_public_direct_private_presigned(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(boto3, "client", lambda *_a, **_k: _FakeS3Client())
    s = S3StorageProvider(_s3_settings())

    # PUBLIC keys → stable direct URL off the public base, NO presigning
    assert s.url("items/abc.jpg") == "https://cdn.example/swap-public/items/abc.jpg"
    assert s.url("events/c.jpg") == "https://cdn.example/swap-public/events/c.jpg"
    # PRIVATE keys → presigned
    assert s.url("avatars/a.jpg") == "PRESIGNED"
    assert s.url("tryon/t.jpg") == "PRESIGNED"
    # an already-absolute URL (dev-seeded) passes through untouched
    assert s.url("https://x/y.jpg") == "https://x/y.jpg"

    # put/get/delete land in the correct bucket
    assert s._bucket("items/a.jpg") == "swap-public"
    assert s._bucket("events/a.jpg") == "swap-public"
    assert s._bucket("avatars/a.jpg") == "swap-private"
    assert s._bucket("chat/a.jpg") == "swap-private"


class _FakePresignClient:
    def generate_presigned_url(self, *_a: object, **_k: object) -> str:
        return (
            "https://s3.twcstorage.ru/swap-private/avatars/a.jpg"
            "?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Signature=deadbeef"
        )


def test_s3_presigned_host_override(monkeypatch: pytest.MonkeyPatch) -> None:
    """D-64 фаза 2: подменяется ТОЛЬКО хост (клиент → наш гео-домен), путь и подпись нетронуты —
    Traefik восстанавливает Host исходного endpoint'а, SigV4 остаётся валидной."""
    monkeypatch.setattr(boto3, "client", lambda *_a, **_k: _FakePresignClient())
    settings = _s3_settings()
    settings.s3_presigned_host_override = "uploads.swapswap.ru"
    s = S3StorageProvider(settings)

    assert s.url("avatars/a.jpg") == (
        "https://uploads.swapswap.ru/swap-private/avatars/a.jpg"
        "?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Signature=deadbeef"
    )
    # публичные и абсолютные URL подмена не касается
    assert s.url("items/abc.jpg") == "https://cdn.example/swap-public/items/abc.jpg"
    assert s.url("https://x/y.jpg") == "https://x/y.jpg"
