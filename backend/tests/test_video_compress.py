"""Сжатие видео образа (services/video_compress.py, владелец 03.11): пережимает, а при любой беде
отдаёт исходник — видео не должно пропасть из-за сжатия."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from app.services import video_compress


def _heavy_mp4(tmp_path: Path) -> bytes:
    """2 с шума 640×480 с почти без сжатия — заведомо тяжелее, чем выйдет на CRF 26."""
    out = tmp_path / "heavy.mp4"
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    subprocess.run(  # noqa: S603 — аргументы постоянные, свой тестовый ролик
        [ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x480:rate=24",
         "-t", "2", "-c:v", "libx264", "-crf", "4", "-pix_fmt", "yuv420p", str(out)],
        check=True,
    )  # fmt: skip
    return out.read_bytes()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="нет ffmpeg на машине")
async def test_shrinks_heavy_mp4(tmp_path: Path) -> None:
    src = _heavy_mp4(tmp_path)
    out = await video_compress.shrink_mp4(src)
    assert len(out) < len(src)
    # Заголовок `moov` до данных (`faststart`): плеер стартует, не докачав файл.
    assert 0 <= out.find(b"moov") < out.find(b"mdat")


async def test_no_ffmpeg_keeps_original(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(video_compress, "FFMPEG", "ffmpeg-нет-такого")
    data = b"\x00\x00\x00\x18ftypmp42 not really a video"
    assert await video_compress.shrink_mp4(data) is data


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="нет ffmpeg на машине")
async def test_broken_input_keeps_original() -> None:
    data = b"definitely not an mp4"
    assert await video_compress.shrink_mp4(data) is data
