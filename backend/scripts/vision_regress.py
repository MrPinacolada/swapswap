#!/usr/bin/env python3
"""Vision-регресс модерации: набор фото через провайдер ДО и ПОСЛЕ правки, сравнение вердиктов.

Зачем. План ленты 25.09 (Ф3, «Ось kids_gender в модерации Даром»): детская одежда и обувь идут
взрослым промптом, и довесок про пол вещи меняет этот промпт у живой категории. Прежде чем
включать `MODERATION_KIDS_GENDER`, нужно показать, что вердикт, состояние и цена на наборе из
50–100 фото (взрослые и детские) не поехали, а ось заполняется у ≥ 80% детских вещей.
`scripts/text_screen_eval.py` для этого не годится: он гоняет текстовый скрин, не зрение.

Что сравнивается. Один вызов провайдера на кейс (ровно то место, где меняется промпт), без
лестницы `moderation_service`: вердикт (одобрено / причина отказа), состояние, цена по
категории (`compute_price_points`), флаги «к человеку» и «не оценить», пол детской вещи.
Вариант `off` — флаг выключен (прежний промпт), `on` — включён. Любое расхождение по вердикту,
состоянию или цене печатается строкой и считается деградацией. У модели нет temperature (NB в
moderation.py), поэтому единичные колебания возможны: спорный кейс перегнать, прежде чем
выводы делать.

Режимы и деньги.
- По умолчанию СУХОЙ режим: тот же `AnthropicModerationProvider` (сборка запроса, тул, парсер),
  но HTTP подменён моком — ни одного сетевого вызова, ни копейки. Мок отвечает одинаково на обоих
  вариантах, а `kids_gender` возвращает, только если тул запроса его спрашивает: так сухой
  прогон проверяет проводку флага и сравнения, а не модель.
- `--live` — ПЛАТНЫЙ прогон по NEURO_* из backend/.env (Anthropic через KZ-выход, D-05): около
  двух вызовов Sonnet на кейс (по одному на вариант), на 100 кейсах порядка $5–8. Запускает
  владелец, не агент. Фото проходят тот же `process_image` (ресайз, EXIF/GPS-strip), что при
  загрузке, поэтому за рубеж уходит ровно то, что ушло бы на модерации; в набор класть только
  фото вещей без людей или с согласия.

Манифест (JSON-список), пути к фото — относительно файла манифеста:

    [{"id": "kids-dress-01", "photos": ["kids/dress01.jpg"], "atomic": "KIDS_DRESSES",
      "declared_condition": "GOOD", "expect_kids_gender": "GIRL"},
     {"id": "jeans-03", "photos": ["adult/jeans03.jpg"], "atomic": "BOTTOMS_JEANS"}]

Запуск:

    cd backend
    uv run python scripts/vision_regress.py --manifest regress/cases.json --out /tmp/dry.json
    uv run python scripts/vision_regress.py --manifest regress/cases.json --live --out run.json
    uv run python scripts/vision_regress.py --compare before.json after.json --variant on

Код выхода: 0 — деградаций нет и (если в наборе есть детская одежда) ось заполнена ≥ 80%;
1 — есть расхождения или ось заполнена хуже; 2 — ошибка запуска.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import contextlib
import hashlib
import json
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest import mock

import httpx

from app.core.config import get_settings
from app.models.enums import ItemCondition
from app.services import moderation as mod
from app.services.category_service import _ATOMICS, ATOMIC_TO_GROUP
from app.services.images import process_image_async
from app.services.pricing import compute_price_points
from app.services.storage import MemoryStorageProvider

_BASE_PRICE: dict[str, int] = {
    key: pts for atomics in _ATOMICS.values() for key, _name, pts, _scale in atomics
}
# Поля, расхождение по которым — деградация (вердикт, цена, путь к человеку).
COMPARED_FIELDS: tuple[str, ...] = (
    "approved",
    "reason",
    "condition",
    "price",
    "needs_manual_review",
    "unpriceable",
    "error",
)
KIDS_GENDER_MIN_FILL = 0.8  # приёмка плана: ось заполнена у ≥ 80% детской одежды и обуви


@dataclass(frozen=True)
class Case:
    id: str
    photos: tuple[Path, ...]
    atomic: str
    declared_condition: ItemCondition | None = None
    expect_kids_gender: str | None = None
    mock_kids_gender: str = "UNISEX"  # что ответит мок сухого режима

    @property
    def kids_apparel(self) -> bool:
        return self.atomic in mod._KIDS_GENDER_ATOMICS


def load_manifest(path: Path) -> list[Case]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list) or not raw:
        raise ValueError("манифест — непустой JSON-список кейсов")
    cases: list[Case] = []
    seen: set[str] = set()
    for entry in raw:
        cid = str(entry["id"])
        if cid in seen:
            raise ValueError(f"повтор id кейса: {cid}")
        seen.add(cid)
        atomic = str(entry["atomic"])
        if atomic not in ATOMIC_TO_GROUP:
            raise ValueError(f"{cid}: неизвестный атомик {atomic}")
        photos = tuple(path.parent / p for p in entry["photos"])
        if not photos or not all(p.is_file() for p in photos):
            raise ValueError(f"{cid}: нет фото или файл не найден")
        declared = entry.get("declared_condition")
        expect = entry.get("expect_kids_gender")
        if expect is not None and expect not in mod.KIDS_GENDERS:
            raise ValueError(f"{cid}: expect_kids_gender вне {mod.KIDS_GENDERS}")
        cases.append(
            Case(
                id=cid,
                photos=photos,
                atomic=atomic,
                declared_condition=ItemCondition(declared) if declared else None,
                expect_kids_gender=expect,
                mock_kids_gender=str(entry.get("mock_kids_gender", "UNISEX")),
            )
        )
    return cases


# ── сухой режим: провайдер настоящий, HTTP подменён ──────────────────────────────────────────


def _mock_payload(body: dict[str, Any], mock_by_hash: dict[str, str]) -> dict[str, Any]:
    """Канонический ответ форс-тула: вещь одобрена, состояние GOOD, оси пустые. Одинаков для
    обоих вариантов, кроме `kids_gender` — его мок отдаёт, только если тул запроса о нём
    спрашивает (так проверяется, что флаг доехал до провода)."""
    props = body["tools"][0]["input_schema"]["properties"]
    payload: dict[str, Any] = {
        "visible_summary": "мок сухого прогона",
        "is_clothing": True,
        "category_confidence": 0.9,
        "detected_group": "KIDS",
        "target_gender": "KIDS",
        "gender_confidence": 0.9,
        "category_consistent": True,
        "declared_group_match": "main_match",
        "declared_match_confidence": 0.9,
        "condition": "GOOD",
        "condition_confidence": 0.9,
        "tear_kind": "none",
        "tear_confidence": 0.9,
        "prohibited": False,
        "needs_review": False,
        "defect_flags": [],
        "photo_issues": [],
        "distinct_item_labels": ["Вещь"],
        "visible_item_count": 1,
        "items_matching_declared_category": 1,
        "same_type_lot": False,
        "is_standard_multi_piece_set": False,
        "item_count_confidence": 0.9,
        "tryon_available": False,
        "presentation_quality": 0.7,
    }
    if "kids_gender" in props:
        image = next(
            part["source"]["data"]
            for part in body["messages"][0]["content"]
            if part.get("type") == "image"
        )
        digest = hashlib.sha256(image.encode()).hexdigest()
        payload["kids_gender"] = mock_by_hash.get(digest, "UNCLEAR")
    return payload


@contextlib.contextmanager
def _dry_http(mock_by_hash: dict[str, str], calls: list[dict[str, Any]]) -> Iterator[None]:
    """Подменить `foreign_client` модуля модерации клиентом с MockTransport: сеть не трогается."""

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        return httpx.Response(
            200,
            json={
                "stop_reason": "tool_use",
                "content": [
                    {
                        "type": "tool_use",
                        "name": body["tools"][0]["name"],
                        "input": _mock_payload(body, mock_by_hash),
                    }
                ],
                "usage": {"input_tokens": 0, "output_tokens": 0},
            },
        )

    def fake_client(timeout: float, *, follow_redirects: bool = True) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=timeout)

    # patch.object, а не присваивание: имя импортировано в модуль модерации, и подменять его
    # надо ровно там, где его зовёт провайдер.
    with mock.patch.object(mod, "foreign_client", fake_client):
        yield


# ── прогон ───────────────────────────────────────────────────────────────────────────────────


async def _stage_photos(storage: MemoryStorageProvider, case: Case, max_dim: int) -> list[str]:
    """Фото кейса через тот же `process_image`, что при загрузке вещи (ресайз, EXIF-strip)."""
    keys: list[str] = []
    for j, path in enumerate(case.photos):
        clean, content_type, ext = await process_image_async(path.read_bytes(), max_dim)
        key = f"regress/{case.id}/{j}.{ext}"
        await storage.put(key, clean, content_type)
        keys.append(key)
    return keys


async def _moderate(
    provider: mod.ModerationProvider, case: Case, keys: list[str], idx: int
) -> dict[str, Any]:
    row: dict[str, Any] = {"id": case.id, "atomic": case.atomic, "error": None}
    try:
        r = await provider.moderate(
            item_id=idx,
            category_id=0,
            category_key=ATOMIC_TO_GROUP[case.atomic],
            declared_condition=case.declared_condition,
            photo_keys=keys,
            declared_atomic=case.atomic,
        )
    except (
        mod.TransientModerationError,
        mod.PermanentModerationError,
        mod.UnreadablePhotosError,
    ) as exc:
        row["error"] = type(exc).__name__
        return row
    row.update(
        approved=r.approved,
        reason=r.reason.value if r.reason else None,
        condition=r.condition.value if r.condition else None,
        price=(
            compute_price_points(_BASE_PRICE[case.atomic], r.condition) if r.condition else None
        ),
        needs_manual_review=r.needs_manual_review,
        unpriceable=r.unpriceable,
        kids_gender=r.kids_gender,
        kids_gender_asked="kids_gender" in r.meta,
        usage=r.meta.get("usage"),
    )
    return row


async def run_cases(
    cases: list[Case],
    *,
    variants: tuple[str, ...] = ("off", "on"),
    live: bool = False,
    provider: mod.ModerationProvider | None = None,
) -> dict[str, Any]:
    """Прогнать набор в каждом варианте флага. Флаг выставляется на синглтоне настроек и
    возвращается как был. `provider` — для тестов; иначе живой (`--live`) или сухой."""
    settings = get_settings()
    storage = MemoryStorageProvider()
    staged = [await _stage_photos(storage, c, settings.image_max_dimension) for c in cases]
    calls: list[dict[str, Any]] = []
    if provider is None:
        if live:
            provider = mod.make_moderation_provider(settings, storage)
            if isinstance(provider, mod.StubModerationProvider):
                raise SystemExit("--live: NEURO_PROVIDER/NEURO_API_KEY не настроены")
        else:
            provider = mod.AnthropicModerationProvider(
                api_key="dry-run",
                endpoint="https://dry-run.invalid",
                model_id="dry-run",
                timeout_sec=5,
                no_train=True,
                storage=storage,
            )
    mock_by_hash: dict[str, str] = {}
    for case, keys in zip(cases, staged, strict=True):
        first = storage.store[keys[0]]
        digest = hashlib.sha256(base64.b64encode(first)).hexdigest()
        mock_by_hash[digest] = case.mock_kids_gender

    before = settings.moderation_kids_gender
    out: dict[str, Any] = {"live": live, "variants": {}}
    try:
        with contextlib.nullcontext() if live else _dry_http(mock_by_hash, calls):
            for variant in variants:
                settings.moderation_kids_gender = variant == "on"
                rows = [
                    await _moderate(provider, case, keys, idx)
                    for idx, (case, keys) in enumerate(zip(cases, staged, strict=True), start=1)
                ]
                out["variants"][variant] = rows
    finally:
        settings.moderation_kids_gender = before
    out["http_calls"] = len(calls) if not live else None
    return out


# ── сравнение ────────────────────────────────────────────────────────────────────────────────


def compare_rows(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Расхождения по COMPARED_FIELDS между двумя прогонами одного набора (по id кейса)."""
    by_id = {row["id"]: row for row in b}
    diffs: list[dict[str, Any]] = []
    for row in a:
        other = by_id.get(row["id"])
        if other is None:
            diffs.append({"id": row["id"], "field": "missing", "a": "есть", "b": None})
            continue
        for field_name in COMPARED_FIELDS:
            if row.get(field_name) != other.get(field_name):
                diffs.append(
                    {
                        "id": row["id"],
                        "field": field_name,
                        "a": row.get(field_name),
                        "b": other.get(field_name),
                    }
                )
    return diffs


def kids_gender_fill(rows: list[dict[str, Any]], cases: list[Case] | None = None) -> dict[str, Any]:
    """Заполнение оси у детской одежды и обуви (+ точность против разметки, если она есть)."""
    expect = {c.id: c.expect_kids_gender for c in cases or []}
    kids = [r for r in rows if r["atomic"] in mod._KIDS_GENDER_ATOMICS and not r.get("error")]
    filled = [r for r in kids if r.get("kids_gender") not in (None, "UNCLEAR")]
    labeled = [r for r in kids if expect.get(r["id"])]
    correct = [r for r in labeled if r.get("kids_gender") == expect[r["id"]]]
    return {
        "kids_cases": len(kids),
        "asked": sum(1 for r in kids if r.get("kids_gender_asked")),
        "filled": len(filled),
        "fill_rate": (len(filled) / len(kids)) if kids else None,
        "labeled": len(labeled),
        "correct": len(correct),
        "leaked_to_adult": sum(
            1
            for r in rows
            if r["atomic"] not in mod._KIDS_GENDER_ATOMICS and r.get("kids_gender_asked")
        ),
    }


def _report(diffs: list[dict[str, Any]], fill: dict[str, Any] | None) -> int:
    for d in diffs:
        print(f"XX  {d['id']:24} {d['field']:20} {d['a']!r} → {d['b']!r}")
    print(f"\nрасхождений (вердикт/состояние/цена/путь к человеку): {len(diffs)}")
    bad = bool(diffs)
    if fill is not None:
        rate = fill["fill_rate"]
        print(
            f"kids_gender: детских кейсов {fill['kids_cases']}, спрошено {fill['asked']}, "
            f"заполнено {fill['filled']}"
            + (f" ({rate:.0%})" if rate is not None else "")
            + (f", верно {fill['correct']}/{fill['labeled']}" if fill["labeled"] else "")
            + f", утекло во взрослые {fill['leaked_to_adult']}"
        )
        if rate is not None and rate < KIDS_GENDER_MIN_FILL:
            bad = True
        if fill["leaked_to_adult"]:
            bad = True
    return 1 if bad else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Vision-регресс модерации (до/после флага)")
    parser.add_argument("--manifest", type=Path, help="JSON-список кейсов (см. шапку)")
    parser.add_argument("--out", type=Path, help="куда сохранить результаты прогона")
    parser.add_argument(
        "--variants",
        default="off,on",
        help="варианты флага MODERATION_KIDS_GENDER через запятую (off,on)",
    )
    parser.add_argument(
        "--live", action="store_true", help="ПЛАТНЫЙ прогон настоящей моделью (по умолчанию моки)"
    )
    parser.add_argument(
        "--compare", nargs=2, type=Path, metavar=("A", "B"), help="сравнить два сохранённых прогона"
    )
    parser.add_argument("--variant", default="on", help="какой вариант брать в --compare")
    args = parser.parse_args()

    if args.compare:
        a, b = (json.loads(p.read_text(encoding="utf-8")) for p in args.compare)
        rows_b = b["variants"][args.variant]
        return _report(compare_rows(a["variants"][args.variant], rows_b), kids_gender_fill(rows_b))
    if args.manifest is None:
        parser.error("нужен --manifest или --compare")
    variants = tuple(v.strip() for v in args.variants.split(",") if v.strip())
    if not set(variants) <= {"off", "on"}:
        parser.error("--variants: только off и on")
    try:
        cases = load_manifest(args.manifest)
    except (ValueError, KeyError, OSError) as exc:
        print(f"манифест: {exc}")
        return 2
    if args.live:
        print(f"ПЛАТНЫЙ прогон: {len(cases)} кейсов × {len(variants)} вариантов")
    result = asyncio.run(run_cases(cases, variants=variants, live=args.live))
    if args.out:
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    if "off" in result["variants"] and "on" in result["variants"]:
        diffs = compare_rows(result["variants"]["off"], result["variants"]["on"])
        return _report(diffs, kids_gender_fill(result["variants"]["on"], cases))
    only = next(iter(result["variants"].values()))
    return _report([], kids_gender_fill(only, cases))


if __name__ == "__main__":
    sys.exit(main())
