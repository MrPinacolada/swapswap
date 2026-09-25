# ruff: noqa: E501, ASYNC240 — одноразовый лист «было / стало», HTML-шаблон строками
"""Пилот D-0.46: порядок кадров от нейронки на N позициях одного магазина.

Запускать из `backend/` с тем же окружением, что у воркера (DATABASE_URL, S3, NEURO_API_KEY):

    .venv/bin/python scripts/shop_frames_pilot.py --store admitad_finn_flare --limit 100 \
        --report ../tmp-frames-pilot/report.html

Что делает: включает D-0.46 ТОЛЬКО в этом процессе (настройки переопределяются в памяти, env
не трогает), отправляет одну партию через Message Batches, ждёт её завершения (опрос каждые
30 с, потолок `--wait-min`), применяет результаты штатным `collect_batches` и пишет HTML-лист
«было / стало» по каждой позиции партии: первый кадр магазина рядом с первым кадром нейронки,
уверенность, флаги примерки и пэкшота по кадрам, а с 23.09 — кадр, который уехал бы в шкаф, с
нарисованной рамкой вещи и сам кроп по этой рамке (с отступом `SHOP_FRAMES_CROP_PAD`). Лист —
для владельца, смотреть глазами: рамки vision-модели надо увидеть до того, как по ним начнут
резать кадры для пэкшота и примерки.

Ничего не публикует и ничего не включает на постоянно: крон в воркере остаётся выключенным,
пока `SHOP_FRAMES_ENABLED` не выставлен в окружении.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import html
import io
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageDraw, ImageOps
from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _load_env_file(path: Path) -> None:
    """KEY=VALUE из файла окружения в `os.environ` (значения не печатаются). Зовётся ДО импорта
    `app.*`: движок базы и настройки создаются при импорте."""
    import os

    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), value)


if "--env-file" in sys.argv:
    _load_env_file(Path(sys.argv[sys.argv.index("--env-file") + 1]))

from app.core.config import get_settings  # noqa: E402
from app.core.db import SessionFactory  # noqa: E402
from app.models.shop import ShopFrameBatch, ShopProduct, ShopStore  # noqa: E402
from app.services import shop_frames  # noqa: E402
from app.services.shop_media import DOWNLOAD_TIMEOUT_SEC, make_fetch  # noqa: E402
from app.services.shop_media import url_allowed_resolved as media_url_allowed  # noqa: E402
from app.services.shop_sync_service import picture_src  # noqa: E402
from app.services.storage import make_storage  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
_log = logging.getLogger("pilot")


def _thumb(
    raw: bytes,
    height: int = 240,
    *,
    box: tuple[int, int, int, int] | None = None,
    crop: tuple[float, float, float, float] | None = None,
) -> str:
    """Миниатюра; `box` — нарисовать рамку вещи (проценты), `crop` — вырезать по долям кадра
    (то, что реально уедет в шкаф). Поворот EXIF тот же, что у разбора и импорта."""
    with Image.open(io.BytesIO(raw)) as img:
        rgb = (ImageOps.exif_transpose(img) or img).convert("RGB")
        if crop is not None:
            fw, fh = rgb.size
            rgb = rgb.crop(
                (round(crop[0] * fw), round(crop[1] * fh), round(crop[2] * fw), round(crop[3] * fh))
            )
        elif box is not None:
            fw, fh = rgb.size
            ImageDraw.Draw(rgb).rectangle(
                (box[0] * fw / 100, box[1] * fh / 100, box[2] * fw / 100, box[3] * fh / 100),
                outline=(214, 40, 90),
                width=max(2, fw // 150),
            )
        w = max(round(rgb.width * height / rgb.height), 1)
        rgb = rgb.resize((w, height), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        rgb.save(out, format="JPEG", quality=72)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")


async def _report(batch: ShopFrameBatch, path: Path, fetch: Any, storage: Any) -> None:
    settings = get_settings()
    async with SessionFactory() as s:
        ids = [int(v["product_id"]) for v in batch.items.values()]
        rows = (
            await s.execute(
                select(ShopProduct, ShopStore)
                .join(ShopStore, ShopStore.id == ShopProduct.store_id)
                .where(ShopProduct.id.in_(ids))
                .order_by(ShopProduct.id)
            )
        ).all()
    cards: list[str] = []
    changed = 0
    boxed_n = 0
    for prod, store in rows:
        fa = prod.frame_analysis or {}
        store_first = list(prod.pictures or [])[:1]
        shown = shop_frames.ordered_pictures(prod, settings)
        new_first = shown[:1]
        moved = picture_src(store_first[0]) != picture_src(new_first[0]) if new_first else False
        changed += int(moved)

        async def _img(entry: Any) -> str:
            raw = await shop_frames._frame_bytes(storage, entry, fetch)  # noqa: SLF001
            return _thumb(raw) if raw else ""

        before = await _img(store_first[0]) if store_first else ""
        after = await _img(new_first[0]) if new_first else ""
        # Кадр для шкафа с рамкой вещи и кроп по ней (23.09): именно это увидят пэкшот и примерка.
        wardrobe_box = wardrobe_crop = ""
        wf = shop_frames.wardrobe_frame(prod, settings)
        if wf is not None and wf.box is not None:
            raw = await shop_frames._frame_bytes(storage, wf.entry, fetch)  # noqa: SLF001
            if raw:
                boxed_n += 1
                wardrobe_box = _thumb(raw, box=wf.box)
                frac = shop_frames.crop_fraction(wf.box, pad=settings.shop_frames_crop_pad)
                wardrobe_crop = _thumb(raw, crop=frac) if frac else wardrobe_box
        frames = fa.get("frames") or {}
        flags = []
        for i, entry in enumerate(prod.pictures or [], start=1):
            f = frames.get(picture_src(entry) or "", {})
            if not f:
                continue
            flags.append(
                f"{i}: {f.get('view')} · вещь {f.get('item_visible')} · fit {f.get('item_fit')} "
                f"· try-on {f.get('tryon_fit')} · packshot {f.get('packshot_fit')}"
            )
        box_st = shop_frames.box_state(prod) or {}
        if box_st:
            flags.append(
                f"рамка: {box_st.get('box') or box_st.get('error')} (кадр для шкафа: "
                f"{'этот' if wf is not None and box_st.get('src') == wf.src else 'другой'})"
            )
        status = (
            f"уверенность {fa.get('confidence'):.2f}"
            if isinstance(fa.get("confidence"), int | float)
            else f"ошибка: {fa.get('error')}"
        )
        order = fa.get("order") or []
        srcs = [picture_src(e) for e in prod.pictures or []]
        order_idx = [srcs.index(x) + 1 for x in order if x in srcs]
        cards.append(
            f"""<article class="{"moved" if moved else ""}">
  <div class="pair">
    <figure><img src="{before}" alt=""><figcaption>магазин</figcaption></figure>
    <figure><img src="{after}" alt=""><figcaption>{"нейронка" if moved else "то же"}</figcaption></figure>
    {f'<figure><img src="{wardrobe_box}" alt=""><figcaption>кадр в шкаф, рамка</figcaption></figure><figure><img src="{wardrobe_crop}" alt=""><figcaption>кроп для пэкшота</figcaption></figure>' if wardrobe_box else ""}
  </div>
  <h3>{html.escape(prod.title)}</h3>
  <p class="meta">{html.escape(store.name)} · id {prod.id} · {status} · порядок {order_idx or "—"}</p>
  <ul>{"".join(f"<li>{html.escape(x)}</li>" for x in flags)}</ul>
</article>"""
        )
    counts = batch.counts or {}
    usage = batch.usage or {}
    usd = shop_frames.batch_usd(settings, usage.get("in", 0), usage.get("out", 0))
    head = (
        f"<p class='sum'>Партия {html.escape(batch.batch_id)} · позиций {len(rows)} · "
        f"первый кадр сменился у <b>{changed}</b> · рамка вещи на кадре для шкафа у <b>{boxed_n}</b> · применено {counts.get('applied', 0)}, "
        f"ниже порога {counts.get('kept', 0)}, отброшено {counts.get('discarded', 0)}, "
        f"кривых {counts.get('invalid', 0)}, ошибок {counts.get('errored', 0) + counts.get('expired', 0)} · "
        f"токены {usage.get('in', 0)} / {usage.get('out', 0)} ≈ ${usd:.3f}</p>"
    )
    path.write_text(
        f"""<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>Пилот порядка кадров</title>
<style>
body{{font:14px/1.45 -apple-system,system-ui,sans-serif;margin:24px;background:#f4ebef;color:#272128}}
h1{{font-size:22px;margin:0 0 6px}} .sum{{color:#6b5f66;margin:0 0 18px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(560px,1fr));gap:14px}}
article{{background:#fff;border-radius:14px;padding:12px;border:1px solid #e6d9df}}
article.moved{{border-color:#a84563}}
.pair{{display:flex;gap:8px}} figure{{margin:0;flex:1}} figure img{{width:100%;height:240px;object-fit:contain;background:#ece0e5;border-radius:8px;display:block}}
figcaption{{font-size:12px;color:#6b5f66;margin-top:4px;text-align:center}}
h3{{font-size:15px;margin:10px 0 2px}} .meta{{font-size:12px;color:#6b5f66;margin:0 0 6px}}
ul{{font-size:11px;color:#6b5f66;padding-left:16px;margin:0}}
</style></head><body><h1>Пилот D-0.46: порядок кадров</h1>{head}<div class="grid">{"".join(cards)}</div></body></html>""",
        encoding="utf-8",
    )
    _log.info("report: %s (%s products, %s moved)", path, len(rows), changed)


# ── Пилот атрибутов a{pid} (план ленты 25.09, Ф3) ─────────────────────────────────────────────
#
# Только чтение базы: выборка, кадры, партия, разбор — и отчёт в файлы. В `shop_product_features`
# ничего не пишется (на деве этой таблицы может ещё не быть), партия после сбора удаляется у
# Anthropic. Выборка явно включает склейки Ostin и модельные кадры — там путается «главная вещь».

#: Соседние семьи цвета для диагностики сверки с фидом (план ленты 25.09, «Словарь»).
_NEIGHBOURS: dict[str, set[str]] = {
    "BEIGE": {"WHITE", "BROWN"},
    "WHITE": {"BEIGE", "GREY"},
    "BROWN": {"BEIGE"},
    "BLUE": {"LIGHT_BLUE", "DENIM"},
    "LIGHT_BLUE": {"BLUE", "DENIM"},
    "DENIM": {"BLUE", "LIGHT_BLUE"},
    "GREY": {"WHITE", "BLACK"},
    "BLACK": {"GREY"},
    "PINK": {"RED", "PURPLE"},
    "RED": {"PINK"},
    "PURPLE": {"PINK"},
}


async def _attr_sample(n: int) -> list[tuple[int, str]]:
    """(id, группа выборки): четверть — склейки Ostin, четверть — модельные кадры по разбору
    кадров, четверть — магазины без цвета в фиде (SELA, Love Republic), остальное — прочие."""
    from sqlalchemy import text

    quarter = max(n // 4, 1)
    groups = {
        "stitched": """
            SELECT p.id FROM shop_products p JOIN shop_stores s ON s.id = p.store_id
             WHERE p.status = 'ACTIVE' AND s.connector_key = 'admitad_ostin'
               AND (p.attrs->>'head_frames')::int < jsonb_array_length(p.pictures)
             ORDER BY random() LIMIT :k""",
        "model": """
            SELECT p.id FROM shop_products p JOIN shop_stores s ON s.id = p.store_id
             WHERE p.status = 'ACTIVE' AND s.connector_key <> 'admitad_ostin'
               AND p.frame_analysis::text LIKE '%"view": "model_%'
             ORDER BY random() LIMIT :k""",
        "no_feed_colour": """
            SELECT p.id FROM shop_products p JOIN shop_stores s ON s.id = p.store_id
             WHERE p.status = 'ACTIVE'
               AND s.connector_key IN ('admitad_sela', 'admitad_love_republic')
             ORDER BY random() LIMIT :k""",
        "other": """
            SELECT p.id FROM shop_products p JOIN shop_stores s ON s.id = p.store_id
             WHERE p.status = 'ACTIVE'
               AND s.connector_key IN ('admitad_sportmaster', 'admitad_thecultt',
                                       'admitad_finn_flare')
             ORDER BY random() LIMIT :k""",
    }
    out: list[tuple[int, str]] = []
    seen: set[int] = set()
    async with SessionFactory() as s:
        for i, (name, sql) in enumerate(groups.items()):
            k = n - len(out) if i == len(groups) - 1 else quarter
            for (pid,) in (await s.execute(text(sql), {"k": k})).all():
                if pid not in seen:
                    seen.add(pid)
                    out.append((int(pid), name))
    return out[:n]


async def attrs_pilot(args: argparse.Namespace, fetch: Any, storage: Any) -> int:  # noqa: PLR0915
    from app.services import shop_color_map

    settings = get_settings()
    out_dir: Path = args.report.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(exist_ok=True)
    api = shop_frames.make_client(settings)
    meta_path = out_dir / "attrs_meta.json"

    if args.attrs_batch:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        batch_id = args.attrs_batch
    else:
        sample = await _attr_sample(args.attrs)
        async with SessionFactory() as s:
            rows = (
                await s.execute(
                    select(ShopProduct, ShopStore.connector_key, ShopStore.name)
                    .join(ShopStore, ShopStore.id == ShopProduct.store_id)
                    .where(ShopProduct.id.in_([pid for pid, _ in sample]))
                )
            ).all()
        by_id = {p.id: (p, key, name) for p, key, name in rows}
        requests: list[dict[str, Any]] = []
        meta = {}
        for pid, group in sample:
            prod, key, store_name = by_id[pid]
            entry = shop_frames.attr_frame(prod, settings)
            raw = await shop_frames._frame_bytes(storage, entry, fetch) if entry else None  # noqa: SLF001
            img = shop_frames.prepare_image(raw, settings.shop_frames_image_width) if raw else None
            if img is None:
                _log.warning("attrs: no frame for %s", pid)
                continue
            (frames_dir / f"{pid}.jpg").write_bytes(base64.b64decode(img[0]))
            cid = shop_frames.custom_id_for_attrs(pid)
            requests.append(
                shop_frames.build_attr_request(
                    custom_id=cid,
                    model=settings.shop_frames_model,
                    title=prod.title,
                    category_key=prod.category_key,
                    image_b64=img[0],
                )
            )
            word = (prod.attrs or {}).get("color")
            meta[cid] = {
                "id": pid,
                "group": group,
                "store": key,
                "store_name": store_name,
                "title": prod.title,
                "category_key": prod.category_key,
                "feed_word": word,
                "feed_family": shop_color_map.color_family(word) if isinstance(word, str) else None,
                "head_frames": (prod.attrs or {}).get("head_frames"),
                "n_pictures": len(prod.pictures or []),
                "frame_src": shop_frames.picture_src(entry),
            }
        est = shop_frames.estimate_attr_usd(settings, positions=len(requests))
        _log.info("attrs: %s requests, estimate ~$%.3f", len(requests), est)
        if est > args.max_usd:
            _log.error(
                "оценка $%.2f выше потолка --max-usd $%.2f — не отправляю", est, args.max_usd
            )
            return 2
        created = await api.create(requests)
        batch_id = str(created.get("id") or "")
        meta_path.write_text(
            json.dumps({"batch_id": batch_id, "items": meta}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        meta = {"batch_id": batch_id, "items": meta}
        _log.info("attrs: batch %s created", batch_id)

    deadline = time.monotonic() + args.wait_min * 60
    while True:
        status = await api.status(batch_id)
        if status.get("processing_status") == "ended":
            break
        if time.monotonic() > deadline:
            _log.error(
                "партия %s не завершилась за %s мин; дособрать: --attrs-batch %s",
                batch_id,
                args.wait_min,
                batch_id,
            )
            return 1
        _log.info("attrs: %s", status.get("request_counts"))
        await asyncio.sleep(30)
    result_rows = await api.results(str(status["results_url"]))
    try:
        await api.delete(batch_id)
    except httpx.HTTPError as exc:
        _log.warning("attrs: delete failed: %s", type(exc).__name__)

    items: dict[str, Any] = meta["items"]
    usage = {"in": 0, "out": 0, "cache_read": 0, "cache_write": 0}
    results: list[dict[str, Any]] = []
    for row in result_rows:
        cid = str(row.get("custom_id"))
        info = items.get(cid)
        if info is None:
            continue
        res = row.get("result") or {}
        parsed = None
        if res.get("type") == "succeeded":
            msg = res.get("message") or {}
            u = msg.get("usage") or {}
            usage["in"] += int(u.get("input_tokens") or 0)
            usage["out"] += int(u.get("output_tokens") or 0)
            usage["cache_read"] += int(u.get("cache_read_input_tokens") or 0)
            usage["cache_write"] += int(u.get("cache_creation_input_tokens") or 0)
            payload = shop_frames.extract_tool_input(msg)
            parsed = (
                shop_frames.parse_attr_result(payload, info["category_key"]) if payload else None
            )
        sonnet = (parsed or {}).get("color_primary")
        feed = info["feed_family"]
        agree = None
        if sonnet and feed:
            agree = (
                "exact"
                if sonnet == feed
                else ("neighbour" if feed in _NEIGHBOURS.get(sonnet, set()) else "differ")
            )
        results.append({**info, "type": res.get("type"), "attrs": parsed, "agree": agree})
    # Цена: вход целиком по ставке входа (запись в кэш промпта у Batch дороже ×1,25, чтение
    # ×0,1 — поправка ниже, чтобы оценка не врала в обе стороны).
    price_in, price_out = shop_frames._batch_prices(settings)  # noqa: SLF001
    usd = (
        usage["in"] * price_in
        + usage["cache_write"] * price_in * 1.25
        + usage["cache_read"] * price_in * 0.1
        + usage["out"] * price_out
    ) / 1e6
    ok = [r for r in results if r["attrs"]]
    compared = [r for r in ok if r["agree"]]
    by_group: dict[str, dict[str, int]] = {}
    for r in results:
        g = by_group.setdefault(r["group"], {"n": 0, "ok": 0, "compared": 0, "exact": 0, "near": 0})
        g["n"] += 1
        g["ok"] += int(bool(r["attrs"]))
        if r["agree"]:
            g["compared"] += 1
            g["exact"] += int(r["agree"] == "exact")
            g["near"] += int(r["agree"] == "neighbour")
    summary = {
        "batch_id": batch_id,
        "requests": len(items),
        "results": len(results),
        "with_attrs": len(ok),
        "with_colour": sum(1 for r in ok if r["attrs"].get("color_primary")),
        "compared_with_feed": len(compared),
        "exact": sum(1 for r in compared if r["agree"] == "exact"),
        "neighbour": sum(1 for r in compared if r["agree"] == "neighbour"),
        "by_group": by_group,
        "usage": usage,
        "usd": round(usd, 4),
        "usd_per_item": round(usd / max(len(results), 1), 5),
    }
    (out_dir / "attrs_results.json").write_text(
        json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    cards = []
    for r in results:
        a = r["attrs"] or {}
        pic = frames_dir / f"{r['id']}.jpg"
        src = _thumb(pic.read_bytes(), 200) if pic.exists() else ""
        cards.append(
            f"<article class='{r['agree'] or ''}'><img src='{src}' alt=''>"
            f"<h3>{html.escape(r['title'])}</h3>"
            f"<p>{html.escape(r['store_name'])} · id {r['id']} · {r['group']} · "
            f"{html.escape(str(r['category_key']))}</p>"
            f"<p>фид: {html.escape(str(r['feed_word']))} → {r['feed_family']} · Sonnet: "
            f"{a.get('color_primary')} / {a.get('color_secondary')} "
            f"(conf {a.get('color_confidence')}) · {r['agree'] or '—'}</p>"
            f"<p>{a.get('print')} · {a.get('silhouette')} · {a.get('length')} · "
            f"{a.get('style_tags')} · {a.get('warmth')} · пол {a.get('kids_gender')}</p></article>"
        )
    args.report.write_text(
        "<!doctype html><meta charset='utf-8'><title>Пилот атрибутов</title><style>"
        "body{font:13px system-ui;margin:20px}.g{display:grid;grid-template-columns:"
        "repeat(auto-fill,minmax(300px,1fr));gap:10px}article{border:1px solid #ddd;"
        "border-radius:10px;padding:8px}article.differ{border-color:#c33}img{height:200px}"
        f"</style><h1>Пилот атрибутов a{{pid}}</h1><pre>{html.escape(json.dumps(summary, ensure_ascii=False, indent=1))}</pre>"
        f"<div class='g'>{''.join(cards)}</div>",
        encoding="utf-8",
    )
    _log.info("attrs: %s", json.dumps(summary, ensure_ascii=False))
    return 0


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", default="admitad_finn_flare", help="ключ коннектора или all")
    ap.add_argument(
        "--ids",
        default="",
        help="явный список id позиций через запятую (allowlist и «уже размечено» не действуют)",
    )
    ap.add_argument(
        "--random",
        type=int,
        default=0,
        help="случайная выборка N активных позиций с ≥ 2 кадрами из --store (all = все магазины)",
    )
    ap.add_argument("--limit", type=int, default=100)
    ap.add_argument("--wait-min", type=int, default=90)
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--collect-only", action="store_true", help="не отправлять, только дособрать")
    ap.add_argument("--model", default=None, help="переопределить SHOP_FRAMES_MODEL на этот прогон")
    ap.add_argument(
        "--reset",
        action="store_true",
        help="перед отправкой стереть frame_analysis у позиций магазина (повторный прогон)",
    )
    ap.add_argument(
        "--env-file", type=Path, default=None, help="файл окружения (читается до импорта app)"
    )
    ap.add_argument(
        "--attrs",
        type=int,
        default=0,
        help="пилот атрибутов a{pid} на N позиций (только чтение базы, отчёт рядом с --report)",
    )
    ap.add_argument("--attrs-batch", default="", help="дособрать партию атрибутов по id")
    ap.add_argument("--max-usd", type=float, default=2.0, help="потолок оценки партии атрибутов")
    args = ap.parse_args()

    if args.attrs or args.attrs_batch:
        storage = make_storage(get_settings())

        async def _guard_attrs(request: httpx.Request) -> None:
            if not await media_url_allowed(str(request.url)):
                raise httpx.RequestError("url rejected", request=request)

        async with httpx.AsyncClient(
            timeout=DOWNLOAD_TIMEOUT_SEC,
            follow_redirects=True,
            event_hooks={"request": [_guard_attrs]},
        ) as http:
            fetch = make_fetch(http, max_bytes=get_settings().max_photo_bytes)
            return await attrs_pilot(args, fetch, storage)

    settings = get_settings()
    settings.shop_frames_enabled = True
    settings.shop_frames_stores = "" if args.store == "all" else args.store
    settings.shop_frames_max_per_batch = max(args.limit, args.random)
    product_ids: list[int] | None = None
    if args.ids:
        product_ids = [int(x) for x in args.ids.split(",") if x.strip()]
    elif args.random:
        from sqlalchemy import func as sa_func

        async with SessionFactory() as s:
            q = (
                select(ShopProduct.id)
                .join(ShopStore, ShopStore.id == ShopProduct.store_id)
                .where(
                    ShopProduct.status == "ACTIVE",
                    ShopStore.enabled.is_(True),
                    sa_func.jsonb_array_length(ShopProduct.pictures) >= 2,
                )
                .order_by(sa_func.random())
                .limit(args.random)
            )
            if args.store != "all":
                q = q.where(ShopStore.connector_key == args.store)
            product_ids = list(await s.scalars(q))
        _log.info("random: %s позиций: %s", len(product_ids), product_ids)
    if args.model:
        settings.shop_frames_model = args.model
    if args.reset:
        from sqlalchemy import update

        async with SessionFactory() as s, s.begin():
            store_ids = select(ShopStore.id).where(ShopStore.connector_key == args.store)
            res = await s.execute(
                update(ShopProduct)
                .where(ShopProduct.store_id.in_(store_ids))
                .values(frame_analysis=None)
            )
            _log.info("reset: frame_analysis стёрт у %s позиций", getattr(res, "rowcount", "?"))
    if not settings.neuro_api_key:
        _log.error("NEURO_API_KEY пуст — нечем платить")
        return 2
    storage = make_storage(settings)

    async def _guard(request: httpx.Request) -> None:
        if not await media_url_allowed(str(request.url)):
            raise httpx.RequestError("url rejected", request=request)

    async with httpx.AsyncClient(
        timeout=DOWNLOAD_TIMEOUT_SEC, follow_redirects=True, event_hooks={"request": [_guard]}
    ) as client:
        fetch = make_fetch(client, max_bytes=settings.max_photo_bytes)
        if not args.collect_only:
            batch = await shop_frames.submit_batch(
                SessionFactory,
                storage,
                settings,
                fetch=fetch,
                limit=len(product_ids) if product_ids else args.limit,
                product_ids=product_ids,
            )
            if batch is None:
                _log.error("партия не отправлена (см. лог выше)")
                return 1
            _log.info("отправлено: %s позиций, batch %s", len(batch.items), batch.batch_id)

        deadline = time.monotonic() + args.wait_min * 60
        # Две волны: сначала перестановка, за ней — рамки по кадрам для шкафа (они выбираются
        # только после перестановки). Крон на проде делает то же цепочкой submit → collect →
        # submit; здесь вторая отправка руками, когда первая партия собрана.
        boxes_sent = args.collect_only
        while True:
            summary = await shop_frames.collect_batches(SessionFactory, settings)
            _log.info("collect: %s", summary)
            async with SessionFactory() as s:
                pending = (
                    await s.scalars(
                        select(ShopFrameBatch).where(ShopFrameBatch.status == "in_progress")
                    )
                ).all()
            if not pending and not boxes_sent:
                boxes_sent = True
                box_batch = await shop_frames.submit_batch(
                    SessionFactory,
                    storage,
                    settings,
                    fetch=fetch,
                    limit=len(product_ids) if product_ids else args.limit,
                    product_ids=product_ids,
                )
                if box_batch is not None:
                    _log.info(
                        "рамки: %s запросов, batch %s", len(box_batch.items), box_batch.batch_id
                    )
                    await asyncio.sleep(30)
                    continue
            if not pending:
                break
            if time.monotonic() > deadline:
                _log.error(
                    "партия не завершилась за %s мин; дособрать: --collect-only", args.wait_min
                )
                return 1
            await asyncio.sleep(30)

        async with SessionFactory() as s:
            batch = (
                await s.scalars(
                    select(ShopFrameBatch)
                    .where(ShopFrameBatch.status == "ended")
                    .order_by(ShopFrameBatch.id.desc())
                )
            ).first()
        if batch is None:
            _log.error("завершённых партий нет")
            return 1
        _log.info("итог: %s, токены %s", batch.counts, batch.usage)
        await _report(batch, args.report, fetch, storage)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
