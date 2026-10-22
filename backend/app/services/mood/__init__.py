"""Волна 5: коллаж мудборда (`docs/research/new-accent-2026-10-13/21-wave5-spec.md`)."""

from __future__ import annotations

from pathlib import Path
from typing import Final

#: Референсы владельца (3–4 файла, решение 22.10): уходят в генерацию примером «вау».
REFS_DIR: Final = Path(__file__).resolve().parents[3] / "assets" / "moodboard" / "collage-refs"
REF_SUFFIXES: Final = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
