"""Сжатие ролика видео образа перед заливкой (владелец 03.11).

fashn `image-to-video` отдаёт 5 с 720p на ~18 Мбит/с — 11,5 МБ. На мобильной сети iPhone не успевал
начать такой ролик за всё раскрытие и показывал фото (вход 30.10: видео готово, `reveal_shown
kind=video`, движения нет). H.264 CRF 26 на том же файле — 1,1 МБ при SSIM 0,97: на экране
телефона разницы не видно.

Сжатие — улучшение, а не условие: нет `ffmpeg` в образе, упал, не уложился в потолок или вышло не
меньше исходника — заливаем ролик как есть. Бинарь вызывается отдельным процессом, без линковки;
в образе воркера он из пакета Debian (`Dockerfile.worker`).
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
from pathlib import Path

_log = logging.getLogger("swap.video_compress")

FFMPEG = "ffmpeg"
#: Качество H.264: 26 — 1,1 МБ на 5 с 720p при SSIM 0,97 (замер 03.11); 23 — 1,9 МБ, 28 — 0,8 МБ.
CRF = 26
#: Потолок на одно сжатие: 5 с ролика на воркере — секунды; дольше — что-то не так, льём исходник.
TIMEOUT_SEC = 60.0


async def shrink_mp4(data: bytes) -> bytes:
    """Пережатый mp4 (H.264 Main, `faststart` — заголовок в начале, без звука) или исходник."""
    if shutil.which(FFMPEG) is None:
        return data
    with tempfile.TemporaryDirectory(prefix="swap-video-") as tmp:
        src, dst = Path(tmp) / "in.mp4", Path(tmp) / "out.mp4"
        src.write_bytes(data)
        # Гейт лицензий 03.11: только локальный файл на входе (никаких сетевых протоколов в
        # разборщике), метаданные провайдера не тащим.
        proc = await asyncio.create_subprocess_exec(
            FFMPEG, "-nostdin", "-v", "error", "-y", "-protocol_whitelist", "file", "-i", str(src),
            "-map_metadata", "-1", "-c:v", "libx264", "-preset", "medium", "-crf", str(CRF),
            "-profile:v", "main", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an",
            str(dst),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )  # fmt: skip
        try:
            _, err = await asyncio.wait_for(proc.communicate(), TIMEOUT_SEC)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            _log.warning("video compress: дольше %.0f с, льём исходник", TIMEOUT_SEC)
            return data
        if proc.returncode != 0 or not dst.exists():
            tail = (err or b"")[-300:].decode(errors="replace")
            _log.warning("video compress: ffmpeg %s: %s", proc.returncode, tail)
            return data
        out = dst.read_bytes()
    if not out or len(out) >= len(data):
        return data
    _log.info("video compress: %d → %d байт", len(data), len(out))
    return out
