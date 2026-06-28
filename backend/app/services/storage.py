"""Photo storage behind a swappable interface (D-06: Timeweb S3 prod / MinIO dev / memory
in tests). Objects are PRIVATE; reads go through short-lived presigned URLs."""

from __future__ import annotations

import asyncio
from typing import Protocol
from uuid import uuid4

from app.core.config import Settings


class StorageProvider(Protocol):
    async def put(self, key: str, data: bytes, content_type: str) -> None: ...
    async def get(self, key: str) -> bytes: ...
    async def delete(self, key: str) -> None: ...
    def url(self, key: str) -> str: ...


class MemoryStorageProvider:
    """In-process storage for tests (no MinIO/docker needed)."""

    def __init__(self) -> None:
        self.store: dict[str, bytes] = {}

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        self.store[key] = data

    async def get(self, key: str) -> bytes:
        return self.store[key]

    async def delete(self, key: str) -> None:
        self.store.pop(key, None)

    def url(self, key: str) -> str:
        return key if key.startswith("http") else f"memory://{key}"


class S3StorageProvider:
    """S3-compatible (MinIO / Timeweb). Private objects + presigned GET URLs."""

    def __init__(self, settings: Settings) -> None:
        import boto3
        from botocore.config import Config

        self._bucket = settings.s3_bucket
        self._ttl = settings.presigned_url_ttl_sec
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint,
            region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self._bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )

    async def get(self, key: str) -> bytes:
        def _read() -> bytes:
            obj = self._client.get_object(Bucket=self._bucket, Key=key)
            return bytes(obj["Body"].read())

        return await asyncio.to_thread(_read)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._client.delete_object, Bucket=self._bucket, Key=key)

    def url(self, key: str) -> str:
        if key.startswith("http"):  # already a full URL (e.g. dev-seeded) — pass through
            return key
        return str(
            self._client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self._bucket, "Key": key},
                ExpiresIn=self._ttl,
            )
        )


def storage_key(ext: str, prefix: str = "items") -> str:
    """Server-generated opaque key — client filename is never trusted (no path traversal).
    `prefix` segments the bucket: "items" (default) or "avatars" (B-04)."""
    return f"{prefix}/{uuid4().hex}.{ext}"


def make_storage(settings: Settings) -> StorageProvider:
    if settings.storage_backend == "s3":
        return S3StorageProvider(settings)
    return MemoryStorageProvider()
