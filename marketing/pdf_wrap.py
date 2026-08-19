"""PDF-обёртка для печати: готовый растр → одностраничный PDF с боксами реза.

Зачем. Печатники просят PDF (owner 2026-08-19), и их аргумент — не «качество», а то, что в PDF
физический размер страницы и линия реза зашиты в файл: PNG-метка «120 dpi» теряется половиной
препресс-софта, и масштаб полотна начинают выяснять в переписке. Здесь MediaBox/BleedBox — полный
формат с вылетом, TrimBox — обрезной; RIP видит рез сам.

Почему рукописный PDF, а не библиотека. В venv нет ни одной PDF-библиотеки, а тянуть новую
зависимость ради ~ста строк детерминированного синтаксиса — лишний гейт по лицензиям
(img2pdf — LGPL). Одностраничный растровый PDF — это шесть объектов и xref, здесь нет места
для «умного» поведения библиотеки.

Почему Flate, а не JPEG. Pillow сам умеет `save("*.pdf")`, но кладёт RGB внутрь как JPEG —
кольца на кромках плашек и типографики, ровно то, что нельзя отдавать в печать. Здесь пиксели
идут в поток без потерь (zlib), картинка в PDF бит-в-бит равна PNG-рендеру, который уже проверен
превьюшками. Цвет — тот же sRGB-профиль, что вшит в PNG, ICCBased-колорспейсом: конверсию в CMYK
делает печатник перцепционным рендером (см. печатный протокол в banner.py).
"""

from __future__ import annotations

import zlib
from pathlib import Path

from PIL import Image, ImageCms

PT_PER_CM = 72 / 2.54


def save_print_pdf(png: Path, *, dpi: int, bleed_cm: float) -> Path:
    """Заворачивает готовый PNG-рендер в печатный PDF рядом с ним (тот же stem)."""
    im = Image.open(png).convert("RGB")
    w_px, h_px = im.size
    # Размер страницы — из пикселей и dpi, а не из «знаемых» сантиметров: если рендер и обёртка
    # разойдутся в габарите, пусть разойдётся и страница — это заметят, а тихий подгон нет.
    w_pt = w_px / dpi * 72
    h_pt = h_px / dpi * 72
    bleed_pt = bleed_cm * PT_PER_CM

    icc = zlib.compress(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    pixels = zlib.compress(im.tobytes(), level=9)

    objs: list[bytes] = []
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objs.append(
        (
            f"<< /Type /Page /Parent 2 0 R "
            f"/MediaBox [0 0 {w_pt:.2f} {h_pt:.2f}] "
            f"/BleedBox [0 0 {w_pt:.2f} {h_pt:.2f}] "
            f"/TrimBox [{bleed_pt:.2f} {bleed_pt:.2f} {w_pt - bleed_pt:.2f} {h_pt - bleed_pt:.2f}] "
            f"/Resources << /XObject << /Im0 5 0 R >> >> /Contents 4 0 R >>"
        ).encode()
    )
    content = f"q {w_pt:.2f} 0 0 {h_pt:.2f} 0 0 cm /Im0 Do Q".encode()
    objs.append(
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content)
    )
    objs.append(
        (
            f"<< /Type /XObject /Subtype /Image /Width {w_px} /Height {h_px} "
            f"/ColorSpace 6 0 R /BitsPerComponent 8 /Filter /FlateDecode "
            f"/Length {len(pixels)} >>"
        ).encode()
        + b"\nstream\n"
        + pixels
        + b"\nendstream"
    )
    objs.append(b"[/ICCBased 7 0 R]")
    objs.append(
        (f"<< /N 3 /Filter /FlateDecode /Length {len(icc)} >>").encode()
        + b"\nstream\n"
        + icc
        + b"\nendstream"
    )

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref_at = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets[1:]:
        out += b"%010d 00000 n \n" % off
    out += (
        b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
        % (len(objs) + 1, xref_at)
    )

    path = png.with_suffix(".pdf")
    path.write_bytes(out)
    return path
