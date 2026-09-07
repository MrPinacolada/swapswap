"""Background removal behind a swappable provider (D-66). Self-host on the CPU box via onnxruntime
+ a vendored U2Net ONNX model (app/ml/*.onnx, U2Net Apache-2.0).

Про трансграницу. Изначально вырезка была самописной ИМЕННО чтобы фото гардероба не покидало РФ
(в кадре бывает квартира). С 2026-09-04 перед вырезкой опционально стоит fashn `packshot`
(`services/packshot.py`, воркер `workers/wardrobe.py`) — он убирает вешалку и комнату, чего
маска не умеет. Говорить об этом надо точно: за границу уезжает ОРИГИНАЛ кадра (с той самой
квартирой), автоматически на каждой добавленной вещи. Это НЕ то же, что цепочка примерки: та
шлёт вырез (`wardrobe_service.display_key`) и только по явному запросу человека. Поэтому шаг
гейтится единым трансграничным согласием (`User.trans_border_consent`; pd-consent.md, Цель 4
«включая трансграничную передачу», она же покрывает Цель 7) — ровно как детект в `api/vision.py`
на том же активе; без галочки внешнего вызова нет, режем оригинал локально. Текст обеих целей
описывает проверку и примерку, а не перерисовку кадра гардероба — расхождение владелец знает и
риск принял явно 2026-09-07 (D-135), поднимать заново не надо. Выключатель —
`BG_REMOVAL_PACKSHOT_ENABLED`; без него модуль работает как раньше.

Why not the rembg library: its dependency tree hard-caps Python <3.10 (a transitive guard), and our
stack is 3.12 (prod Dockerfile) / 3.13 (dev). So we run the U2Net ONNX graph directly — exactly the
light path the license gate recommended (onnxruntime + pillow + numpy, no heavy tree).

Kill-switch BG_REMOVAL_PROVIDER: "stub" (dev/test + revert: no cutout, reuse the original) | "onnx"
(real; model per BG_REMOVAL_MODEL — default u2netp: ~4.6 MB, ~0.15 GB peak, light for the shared
8 GB box). onnxruntime/numpy are imported lazily so the stub path stays import-light.
"""

from __future__ import annotations

import asyncio
import io
from pathlib import Path
from typing import Protocol

from PIL import Image, ImageFilter

from app.core.config import Settings

# Vendored ONNX models live next to the app package (offline-safe: RF prod can't rely on GitHub).
_MODELS_DIR = Path(__file__).resolve().parent.parent / "ml"

# U2Net input normalization (ImageNet mean/std), fixed 320×320 net input — the standard recipe.
_NET_SIZE = (320, 320)
_MEAN = (0.485, 0.456, 0.406)
_STD = (0.229, 0.224, 0.225)

# Пост-обработка маски (owner 2026-09-04: «вырезатель накладывает тени по контуру»).
#
# Сеть отдаёт МЯГКУЮ маску: у края она полупрозрачна, и через эту полупрозрачность просвечивает
# фон — на тёмной двери шкафа это читается как тёмная кайма вокруг вещи. Два приёма, оба дешёвые:
# кривая (ниже LO — прозрачно, выше HI — непрозрачно, между — линейно) убирает саму кайму, а
# сжатие на ERODE_PX отдаёт крайние пиксели, которые на снимке и так смешаны с фоном камерой.
# Замер на живом кадре (рубашка на тёмной двери): доля полупрозрачных пикселей 3.1% → 0.7%,
# остаток на треть светлее. Полностью тёмный контур так не снять — это физика съёмки, лечится
# только матированием с расцеплением цвета или моделью тяжелее u2netp.
_EDGE_LO = 90
_EDGE_HI = 170
_ERODE_PX = 2


def finish_mask(soft: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Мягкая маска сети (320×320, L) → альфа-канал под кадр `size`.

    Порядок важен: сначала растянуть, потом кривая. Кривая до растяжения дала бы ступенчатый край
    (интерполяция жёсткой маски), после — гладкий, но плотный.
    """
    mask = soft.resize(size, Image.Resampling.BICUBIC)
    span = _EDGE_HI - _EDGE_LO
    mask = mask.point(
        lambda a: 0 if a < _EDGE_LO else (255 if a > _EDGE_HI else int((a - _EDGE_LO) * 255 / span))
    )
    # Сжатие — в пикселях ВЫХОДА, поэтому масштабируется от размера кадра: замер «3.1% → 0.7%»
    # снят на ширине ~1000 при 2 px, и ровно эту долю края надо отдавать на любом размере. Без
    # масштабирования 2 px на 1600 срезали бы вдвое меньше, чем на 800 (ревью 2026-09-04, F5).
    erode_px = max(1, round(_ERODE_PX * max(size) / 1000))
    for _ in range(erode_px):
        mask = mask.filter(ImageFilter.MinFilter(3))
    return mask


class BgRemovalProvider(Protocol):
    async def remove_background(self, *, image: bytes) -> bytes | None:
        """Return a PNG (w/ alpha) cutout, or None to reuse the original as-is (stub / no-op).
        Raise on failure — the worker marks the item FAILED and the UI falls back to original."""
        ...


class StubBgRemovalProvider:
    """Dev/test + kill-switch: no cutout. Returns None → the worker points cutout_photo_key at the
    original (bg_status→DONE, cutout == original), so the wardrobe loop runs without the model."""

    async def remove_background(self, *, image: bytes) -> bytes | None:
        return None


class OnnxU2NetBgRemovalProvider:
    """Self-host U2Net segmentation via onnxruntime (CPU). Downscales the input to `input_px` first
    (lower RAM/compositing cost), runs the ONNX graph to get a foreground mask, and returns the
    subject on a transparent background (RGBA PNG). The InferenceSession is built per call and GC'd
    after — the model is not held resident between (rare) wardrobe adds."""

    def __init__(self, model_path: str, input_px: int) -> None:
        self._model_path = model_path
        self._input_px = input_px

    async def remove_background(self, *, image: bytes) -> bytes | None:
        return await asyncio.to_thread(self._run, image)

    def _run(self, image: bytes) -> bytes | None:
        import numpy as np
        import onnxruntime as ort  # type: ignore[import-untyped]

        with Image.open(io.BytesIO(image)) as im:
            orig = im.convert("RGB")
            # `input_px` — ПОТОЛОК размера, а не размер (owner 2026-09-04: «вырезатель шакалит»).
            # Раньше здесь стояло 512 «ради RAM», и кадр 960×1280 выходил вырезом 384×512. Но
            # сеть в любом случае смотрит на фиксированные 320×320 — ужимание исходника точности
            # маске не добавляло, оно только резало выход. Теперь маска считается на 320, а
            # накладывается на кадр до потолка (1024: вырез — RGBA-PNG без потерь, сетка тянет их
            # десятками; тумбнейлы — отдельный заход).
            if max(orig.size) > self._input_px:
                scale = self._input_px / max(orig.size)
                orig = orig.resize(
                    (max(round(orig.width * scale), 1), max(round(orig.height * scale), 1)),
                    Image.Resampling.LANCZOS,
                )
            orig_size = orig.size

            net_in = np.asarray(orig.resize(_NET_SIZE, Image.Resampling.LANCZOS), dtype=np.float32)
            mx = float(net_in.max())
            if mx > 0:
                net_in = net_in / mx
            norm = (net_in - np.array(_MEAN, dtype=np.float32)) / np.array(_STD, dtype=np.float32)
            tensor = norm.transpose(2, 0, 1)[np.newaxis].astype(np.float32)  # (1,3,320,320)

            session = ort.InferenceSession(self._model_path, providers=["CPUExecutionProvider"])
            pred = session.run(None, {session.get_inputs()[0].name: tensor})[0][0, 0]  # (320,320)
            lo, hi = float(pred.min()), float(pred.max())
            norm = (pred - lo) / (hi - lo) if hi > lo else np.zeros_like(pred, dtype=np.float32)
            mask_arr = (norm * 255).astype("uint8")

            mask = finish_mask(Image.fromarray(mask_arr, mode="L"), orig_size)
            cutout = Image.new("RGBA", orig_size, (0, 0, 0, 0))
            cutout.paste(orig, (0, 0), mask)  # mask as alpha → transparent background

            # Trim the transparent margins (alpha bbox + 4% padding): rembg-style full-canvas
            # cutouts made grid silhouettes wildly different visual sizes (subject fills 20–90%
            # of the frame). A tight canvas → `contain` renders every garment comparably.
            # Порог 16 исторический: после `finish_mask` всё ниже 90 уже обнулено, так что он
            # равносилен «> 0» и остался как страховка от единичных призрачных пикселей.
            bbox = mask.point(lambda a: 255 if a > 16 else 0).getbbox()
            if bbox is None:
                # Вырожденный ответ сети (однородное предсказание → нулевая маска). Раньше это
                # сохранялось как ПОЛНОСТЬЮ ПРОЗРАЧНЫЙ PNG с bg_status=DONE — пустая плитка без
                # «Повторить». Честный ответ — «выреза нет», воркер тогда показывает оригинал
                # (ревью 2026-09-04, F10).
                return None
            pad_x = round((bbox[2] - bbox[0]) * 0.04)
            pad_y = round((bbox[3] - bbox[1]) * 0.04)
            cutout = cutout.crop(
                (
                    max(bbox[0] - pad_x, 0),
                    max(bbox[1] - pad_y, 0),
                    min(bbox[2] + pad_x, cutout.width),
                    min(bbox[3] + pad_y, cutout.height),
                )
            )

        out = io.BytesIO()
        cutout.save(out, format="PNG")
        return out.getvalue()


def make_bg_removal_provider(settings: Settings) -> BgRemovalProvider:
    if settings.bg_removal_provider == "onnx":
        model_path = _MODELS_DIR / f"{settings.bg_removal_model}.onnx"
        if model_path.exists():  # missing model → graceful stub, not every-item-FAILED
            return OnnxU2NetBgRemovalProvider(str(model_path), settings.bg_removal_input_px)
    return StubBgRemovalProvider()
