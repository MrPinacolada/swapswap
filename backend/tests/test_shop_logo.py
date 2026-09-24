"""Широкий логотип магазина у нас в S3 (D-0.45, `services/shop_logo.py`): из логотипа сети
автоматически при снятии. Что заперто:

1. НОРМАЛИЗАЦИЯ: пустые поля срезаются (и по альфе, и по почти-белому фону), картинка вписывается
   в коробку по центру с полями, наружу PNG с альфой ровно размера коробки.
2. SVG: растрируется (Admitad отдаёт SVG у двух магазинов из трёх); битый SVG и не-картинка — 422.
3. ИДЕМПОТЕНТНОСТЬ снятия: тот же адрес логотипа — ничего не качаем; новый адрес — перекачиваем.
4. НАРУЖУ: широкий уходит только в `ShopStoreRead.logo_wide_url` (экран магазина) и в строку CRM;
   на карточке (`ShopStoreBrief`) логотипа нет — там строка бренда (амендмент 2).
"""

from __future__ import annotations

import base64
import io
from typing import Any

import httpx
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import create_access_token
from app.models.enums import ShopNetwork
from app.models.shop import ShopStore
from app.models.user import User
from app.schemas.shop import ShopStoreBrief
from app.services import shop_logo
from app.services.shop_logo import (
    WIDE_BOX,
    InvalidLogo,
    needs_wide_refresh,
    normalize_wide,
    refresh_store_logo,
)
from app.services.shop_service import store_wide_url
from app.services.storage import MemoryStorageProvider

SM = async_sessionmaker[AsyncSession]

SVG = (
    b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg" width="210" height="80" '
    b'viewBox="0 0 210 80"><rect x="40" y="30" width="130" height="20" fill="#000"/></svg>'
)


def _png_with_margins(inner: tuple[int, int], margin: int, *, alpha: bool) -> bytes:
    """Чёрный прямоугольник `inner` посреди прозрачных (или белых) полей `margin`."""
    w, h = inner[0] + 2 * margin, inner[1] + 2 * margin
    if alpha:
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    else:
        img = Image.new("RGB", (w, h), (255, 255, 255))
    box = Image.new("RGBA" if alpha else "RGB", inner, (10, 20, 30, 255) if alpha else (10, 20, 30))
    img.paste(box, (margin, margin))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def _content_bbox(png: bytes) -> tuple[int, int, int, int]:
    with Image.open(io.BytesIO(png)) as img:
        assert img.mode == "RGBA"
        bbox = img.getchannel("A").getbbox()
    assert bbox is not None
    return bbox


def test_wide_trims_margins_and_fits_box_centered() -> None:
    # 800×100 знак в полях по 300: без обрезки он занял бы треть коробки.
    wide = normalize_wide(_png_with_margins((800, 100), 300, alpha=True))
    with Image.open(io.BytesIO(wide)) as img:
        assert img.size == WIDE_BOX and img.format == "PNG"
    x0, y0, x1, y1 = _content_bbox(wide)
    inset = round(min(WIDE_BOX) * shop_logo.PAD_FRACTION)
    assert x0 == inset and x1 == WIDE_BOX[0] - inset, "вписан по ширине с полями"
    assert abs((y0 + y1) / 2 - WIDE_BOX[1] / 2) <= 1, "по центру по вертикали"


def test_wide_white_background_counts_as_margin() -> None:
    # PNG без альфы на белом (как логотип Love Republic): поля срезаются по почти-белому.
    wide = normalize_wide(_png_with_margins((800, 100), 200, alpha=False))
    x0, y0, x1, y1 = _content_bbox(wide)
    inset = round(min(WIDE_BOX) * shop_logo.PAD_FRACTION)
    assert x0 == inset and x1 == WIDE_BOX[0] - inset, "белые поля срезаны, вписан по ширине"


def test_svg_is_rasterized_and_trimmed() -> None:
    wide = normalize_wide(SVG)
    x0, y0, x1, y1 = _content_bbox(wide)
    # Прямоугольник 130×20 в SVG 210×80: после обрезки полей вписан по ширине
    # (6,5:1 шире коробки 3:1).
    inset = round(min(WIDE_BOX) * shop_logo.PAD_FRACTION)
    assert x0 == inset and x1 == WIDE_BOX[0] - inset
    assert 0 < (y1 - y0) < WIDE_BOX[1] // 2


@pytest.mark.parametrize(
    "raw",
    [
        b"definitely not an image",
        b"<svg xmlns='http://www.w3.org/2000/svg'><rect",  # оборванный SVG
        b"GIF89a" + b"\x00" * 40,
    ],
)
def test_garbage_is_rejected_with_422(raw: bytes) -> None:
    with pytest.raises(InvalidLogo) as exc:
        normalize_wide(raw)
    assert exc.value.status_code == 422


def test_oversized_logo_is_rejected_before_decoding() -> None:
    with pytest.raises(InvalidLogo):
        normalize_wide(b"\x89PNG" + b"\x00" * (shop_logo.MAX_LOGO_BYTES + 1))


# ── Гард SVG до resvg (security 24.09, M-3) ──────────────────────────────────────────────────

_NS = 'xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'


def _svg(body: str, attrs: str = 'width="210" height="80" viewBox="0 0 210 80"') -> bytes:
    return f"<svg {_NS} {attrs}>{body}</svg>".encode()


@pytest.fixture
def resvg_calls(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Ширины, с которыми дошли до resvg; сам рендер настоящий."""
    import resvg_py

    calls: list[int] = []
    real = resvg_py.svg_to_bytes

    def spy(**kwargs: Any) -> Any:
        calls.append(int(kwargs["width"]))
        return real(**kwargs)

    monkeypatch.setattr(resvg_py, "svg_to_bytes", spy)
    return calls


def _red_png(path: str) -> None:
    Image.new("RGBA", (40, 40), (255, 0, 0, 255)).save(path, format="PNG")


@pytest.mark.parametrize(
    "body",
    [
        '<image href="{png}" width="210" height="80"/>',
        '<image xlink:href="{png}" width="210" height="80"/>',
        '<image href="file://{png}" width="210" height="80"/>',
        '<image href="http://127.0.0.1:8000/x.png" width="210" height="80"/>',
        '<use href="other.svg#logo"/>',
        '<filter id="f"><feImage href="{png}"/></filter>'
        '<rect filter="url(#f)" width="9" height="9"/>',
        '<foreignObject width="210" height="80"><div xmlns="http://www.w3.org/1999/xhtml">x</div>'
        "</foreignObject>",
        '<rect width="9" height="9" style="fill: url({png})"/>',
        "<style>@import url(evil.css);</style>",
        "<style>rect {{ fill: url('{png}') }}</style>",
    ],
)
def test_svg_with_external_or_file_reference_is_refused_before_resvg(
    body: str, tmp_path: object, resvg_calls: list[int]
) -> None:
    png = f"{tmp_path}/secret.png"
    _red_png(png)
    with pytest.raises(InvalidLogo) as exc:
        normalize_wide(_svg(body.format(png=png)))
    assert exc.value.status_code == 422
    assert resvg_calls == [], "до resvg не дошли"


def test_svg_with_doctype_entities_is_refused(resvg_calls: list[int]) -> None:
    raw = b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaaaaaaaa">]>' + _svg(
        '<text x="0" y="40">&a;</text>'
    )
    with pytest.raises(InvalidLogo):
        normalize_wide(raw)
    assert resvg_calls == []


def test_svg_with_inline_image_and_internal_refs_still_renders(resvg_calls: list[int]) -> None:
    """`data:` у `<image>` и ссылки на свой `#id` — обычный экспорт из редакторов, их не режем."""
    buf = io.BytesIO()
    Image.new("RGBA", (4, 4), (0, 0, 0, 255)).save(buf, format="PNG")
    data = base64.b64encode(buf.getvalue()).decode()
    body = (
        '<defs><linearGradient id="g"><stop offset="0" stop-color="#000"/></linearGradient>'
        '<rect id="r" x="40" y="30" width="130" height="20"/></defs>'
        '<use href="#r" fill="url(#g)"/>'
        f'<image xlink:href="data:image/png;base64,{data}" x="0" y="0" width="10" height="10"/>'
    )
    wide = normalize_wide(_svg(body))
    with Image.open(io.BytesIO(wide)) as img:
        assert img.size == WIDE_BOX
    assert resvg_calls == [shop_logo.SVG_RASTER_WIDTH]


@pytest.mark.parametrize(
    "attrs",
    [
        'viewBox="0 0 1 60"',  # воспроизведение из отчёта: 1600×96000 до гарда
        'viewBox="0 0 60 1"',
        'width="1600" height="10"',
        'width="1" height="100" viewBox="0 0 1 1"',
        'viewBox="0 0 0 10"',
        'viewBox="0 0 -5 10"',
    ],
)
def test_svg_with_extreme_proportions_is_refused_before_resvg(
    attrs: str, resvg_calls: list[int]
) -> None:
    with pytest.raises(InvalidLogo):
        normalize_wide(_svg('<rect width="1" height="1"/>', attrs))
    assert resvg_calls == []


def test_tall_svg_raster_area_is_capped(resvg_calls: list[int]) -> None:
    """Высокий логотип в пределах пропорции рисуется уже, чтобы площадь не превысила потолок."""
    wide = normalize_wide(_svg('<rect width="1" height="15"/>', 'viewBox="0 0 1 15"'))
    with Image.open(io.BytesIO(wide)) as img:
        assert img.size == WIDE_BOX
    (width,) = resvg_calls
    assert width < shop_logo.SVG_RASTER_WIDTH
    assert width * width * 15 <= shop_logo.SVG_MAX_PIXELS


async def _store(sm: SM, logo_url: str | None, key: str = "admitad_a") -> int:
    async with sm() as s, s.begin():
        st = ShopStore(
            connector_key=key,
            network=ShopNetwork.ADMITAD,
            ready_for_feed=True,  # D-0.48: фикстура — выпущенный магазин
            external_id="1",
            name="Магазин А",
            logo_url=logo_url,
        )
        s.add(st)
        await s.flush()
        return st.id


async def test_refresh_is_idempotent_by_source_url(sm: SM) -> None:
    storage = MemoryStorageProvider()
    fetched: list[str] = []

    async def _fetch(url: str) -> bytes | None:
        fetched.append(url)
        return _png_with_margins((400, 100), 50, alpha=True)

    store_id = await _store(sm, "https://cdn.example/logo-v1.svg")
    assert await refresh_store_logo(sm, storage, store_id, fetch=_fetch) is True
    async with sm() as s:
        st = await s.get(ShopStore, store_id)
        assert st is not None
        assert st.logo_wide_key and st.logo_wide_key.startswith(
            f"shop/stores/{store_id}/logo-wide-"
        )
        assert st.logo_wide_src == "https://cdn.example/logo-v1.svg"
        assert st.logo_wide_key in storage.store
        assert needs_wide_refresh(st) is False

    # Тот же адрес — ни скачивания, ни записи.
    assert await refresh_store_logo(sm, storage, store_id, fetch=_fetch) is False
    assert fetched == ["https://cdn.example/logo-v1.svg"]

    # Сеть сменила адрес логотипа — перекачиваем, ключ новый (по содержимому).
    async with sm() as s, s.begin():
        st = await s.get(ShopStore, store_id)
        assert st is not None
        st.logo_url = "https://cdn.example/logo-v2.svg"
        assert needs_wide_refresh(st) is True
    assert await refresh_store_logo(sm, storage, store_id, fetch=_fetch) is True
    assert fetched[-1] == "https://cdn.example/logo-v2.svg"


async def test_refresh_survives_bad_download_and_bad_image(sm: SM) -> None:
    storage = MemoryStorageProvider()

    async def _none(url: str) -> bytes | None:
        return None

    async def _garbage(url: str) -> bytes | None:
        return b"not an image"

    store_id = await _store(sm, "https://cdn.example/logo.png")
    assert await refresh_store_logo(sm, storage, store_id, fetch=_none) is False
    assert await refresh_store_logo(sm, storage, store_id, fetch=_garbage) is False
    assert storage.store == {}
    # У сети логотипа нет вовсе — делать нечего.
    no_logo = await _store(sm, None, key="admitad_b")
    assert await refresh_store_logo(sm, storage, no_logo, fetch=_none) is False


def _auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


async def _moderator(sm: SM) -> int:
    async with sm() as s, s.begin():
        u = User(phone="+79995550099", name="Мод", is_moderator=True)
        s.add(u)
        await s.flush()
        return u.id


# ── Наружу ───────────────────────────────────────────────────────────────────────────────────


async def test_wide_logo_goes_to_store_screen_and_crm_but_not_to_card(
    api: httpx.AsyncClient, sm: SM
) -> None:
    storage = MemoryStorageProvider()

    async def _fetch(url: str) -> bytes | None:
        return _png_with_margins((400, 100), 50, alpha=True)

    store_id = await _store(sm, "https://cdn.example/logo.svg", key="admitad_finn_flare")
    assert await refresh_store_logo(sm, storage, store_id, fetch=_fetch) is True
    async with sm() as s:
        st = await s.get(ShopStore, store_id)
        assert st is not None and st.logo_wide_key
        assert store_wide_url(storage, st) == f"memory://{st.logo_wide_key}"
        # На карточке магазин — только имя: ни логотипа сети, ни какого-либо знака.
        assert set(ShopStoreBrief.model_fields) == {"id", "name"}

    mod = await _moderator(sm)
    r = await api.get("/admin/shop/stores", headers=_auth(mod))
    assert r.status_code == 200, r.text
    row = next(x for x in r.json() if x["connector_key"] == "admitad_finn_flare")
    assert row["logo_wide_url"] is not None
    assert "logo_mark_url" not in row
