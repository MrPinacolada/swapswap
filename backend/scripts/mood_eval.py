# ruff: noqa: E501 — в файле HTML-шаблон страницы оценки и длинные промпты портретов
"""Eval коллажа мудборда: выбор модели (`docs/research/new-accent-2026-10-13/21-wave5-spec.md` шаг 10).

Три модели Higgsfield вслепую на одних персонах и одних референсах владельца; первый критерий — вау
глазами владельца рядом с его референсами (страница `tmp-mood-eval/<прогон>/index.html`).

Персон шесть, а не восемь, как в спеке: по `/estimate` генерация дороже, чем в оценке 10.2 (Qwen 2k —
0,075 $, Grok — 0,09–0,12 $ по числу референсов, Flare — по токенам, резерв 0,20 $), и восемь персон
на три модели не влезают в потолок 3 $. Три персоны с портретом (сгенерированные женщины, Grok без
референсов, 1k), три — без: «девушка в её образе». Фото реальных людей в eval нет, кроме
референсов владельца.

Деньги — как у eval Нити: журнал `tmp-mood-eval/spend.json`, потолок `MOOD_EVAL_BUDGET_USD`
(по умолчанию 3). Перед каждым платным вызовом — резерв по `/estimate`; не влезает — прогон
останавливается. `failed` и `nsfw` Higgsfield не списывает — в журнал идут нулём.

Ключ Higgsfield — только из окружения (`HIGGSFIELD_CREDENTIALS`), в выводе и журнале его нет.
Хосты, на которые ходили запросы, пишутся в итог: их добавляют в allowlist KZ-прокси.

    cd backend && HIGGSFIELD_CREDENTIALS=… .venv/bin/python scripts/mood_eval.py --dry
    cd backend && HIGGSFIELD_CREDENTIALS=… .venv/bin/python scripts/mood_eval.py
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import dataclasses
import html
import json
import os
import random
import secrets
import shutil
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import Settings, get_settings  # noqa: E402
from app.services.mood import REFS_DIR  # noqa: E402
from app.services.mood import prompt as mood_prompt  # noqa: E402
from app.services.mood.provider import (  # noqa: E402
    DrawRequest,
    HiggsfieldProvider,
    ImageError,
    RefImage,
    normalize_image,
)
from app.services.stylist import quota as stylist_quota  # noqa: E402
from app.workers.mood import _board_refs, _owner_refs  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "tmp-mood-eval"
LEDGER = OUT / "spend.json"
MODELS = ("alibaba/qwen-image-3/edit", "xai/grok-imagine-image-2.0", "marketing-studio/image/flare")
PORTRAIT_MODEL = "xai/grok-imagine-image-2.0"
#: У Flare `/estimate` отдаёт описание цены по токенам, а не сумму — резервируем с запасом.
FLARE_RESERVE_USD = 0.20
#: Сколько картинок на вход: у Qwen 3 (предел модели), у Grok и Flare 5 — цена растёт с числом.
REF_CAP = {MODELS[0]: 3, MODELS[1]: 5, MODELS[2]: 5}
HAIKU_RESERVE_USD = 0.01


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class Budget:
    cap: float
    total: float = 0.0
    run: float = 0.0
    reserved: float = 0.0
    runs: list[dict[str, Any]] = field(default_factory=list)
    run_id: str = ""
    dry: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @classmethod
    def load(cls, cap: float, dry: bool) -> Budget:
        b = cls(cap=cap, dry=dry)
        if LEDGER.exists():
            raw = json.loads(LEDGER.read_text("utf-8"))
            b.total = float(raw.get("total_usd") or 0.0)
            b.runs = list(raw.get("runs") or [])
        b.run_id = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        return b

    async def reserve(self, usd: float, what: str) -> None:
        async with self.lock:
            if self.total + self.reserved + usd > self.cap + 1e-9:
                raise BudgetExceeded(
                    f"{what}: резерв ${usd:.3f} не влезает — потрачено ${self.total:.3f}, "
                    f"в работе ${self.reserved:.3f}, потолок ${self.cap:.2f}"
                )
            self.reserved += usd

    async def settle(self, reserved: float, usd: float, meta: dict[str, Any]) -> None:
        async with self.lock:
            self.reserved -= reserved
            self.total += usd
            self.run += usd
            if self.dry:
                return
            with (OUT / f"calls-{self.run_id}.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps({**meta, "usd": round(usd, 6)}, ensure_ascii=False) + "\n")
            self._save()

    def _save(self) -> None:
        runs = [r for r in self.runs if r.get("run_id") != self.run_id]
        runs.append({"run_id": self.run_id, "usd": round(self.run, 6)})
        LEDGER.write_text(
            json.dumps(
                {"total_usd": round(self.total, 6), "runs": runs}, ensure_ascii=False, indent=2
            ),
            "utf-8",
        )


class MemKV:
    """Кэш ссылок на залитые референсы на время прогона (как Valkey у воркера)."""

    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.data.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.data[key] = value


HOSTS: set[str] = set()


def _client(timeout: float) -> httpx.AsyncClient:
    async def rec(req: httpx.Request) -> None:
        HOSTS.add(req.url.host)

    return httpx.AsyncClient(timeout=timeout, event_hooks={"request": [rec]})


# ── персоны ──────────────────────────────────────────────────────────────────────────────────

PORTRAITS = (
    "Full-body photo of a 34-year-old woman with dark wavy shoulder-length hair and a medium build, standing "
    "relaxed in front of a plain light grey wall, soft daylight, simple beige knit sweater and straight blue "
    "jeans, realistic smartphone photo, face clearly visible, friendly calm expression.",
    "Full-body photo of a 27-year-old curvy plus-size woman with long light brown hair, standing in front of a "
    "plain white wall, soft window light, simple white t-shirt and wide black trousers, realistic smartphone "
    "photo, face clearly visible, gentle smile.",
    "Full-body photo of a 42-year-old woman with short ash-blonde hair and an athletic build, standing in front "
    "of a plain warm beige wall, daylight, black turtleneck and grey tailored trousers, realistic smartphone "
    "photo, face clearly visible, confident calm expression.",
)


def _pal(*pairs: tuple[str, str]) -> tuple[dict[str, str], ...]:
    return tuple({"hex": h, "name": n} for h, n in pairs)


@dataclass(frozen=True)
class Persona:
    key: str
    title: str
    inp: mood_prompt.MoodInput
    portrait: int | None = None  # индекс в PORTRAITS


PERSONAS = (
    Persona(
        "p1",
        "Тихая роскошь, тёплый графит · с фото",
        mood_prompt.MoodInput(
            boards=((1, "me"), (2, "want"), (5, "pretty")),
            words=("Тихий шёлк", "Собранная", "Тёплый графит"),
            palette=_pal(
                ("#F4F1EC", "молочный"),
                ("#CEC8C2", "камень"),
                ("#393C40", "графит"),
                ("#64232E", "бордо"),
                ("#B18C70", "карамель"),
            ),
            avoid=("neon", "rhinestones"),
            animal="pantera",
            plant="camellia",
            places=("city",),
            phrase="запах кофе и старых книг",
            face=True,
        ),
        portrait=0,
    ),
    Persona(
        "p2",
        "Нежная романтика · с фото",
        mood_prompt.MoodInput(
            boards=((3, "me"), (4, "want")),
            words=("Нежная", "Лёгкая", "Пудровая"),
            palette=_pal(
                ("#F6E7E4", "пудра"),
                ("#E9C6C9", "розовый"),
                ("#FFFFFF", "белый"),
                ("#C9A27E", "беж"),
                ("#7A8B6F", "оливка"),
            ),
            avoid=("oversize",),
            animal="kosulya",
            plant="ranunculus",
            places=("water", "home"),
            phrase=None,
            face=True,
        ),
        portrait=1,
    ),
    Persona(
        "p3",
        "Рок и город ночью · с фото",
        mood_prompt.MoodInput(
            boards=((10, "me"), (1, "want")),
            words=("Дерзкая", "Ночная", "Кожа"),
            palette=_pal(
                ("#111111", "чёрный"),
                ("#3A3A3F", "асфальт"),
                ("#8E1B24", "красный"),
                ("#C0C0C0", "серебро"),
            ),
            avoid=("ruffles", "prints"),
            animal="voron",
            plant="hellebore",
            places=("city",),
            phrase="мокрый асфальт и неоновая вывеска",
            face=True,
        ),
        portrait=2,
    ),
    Persona(
        "p4",
        "Бохо 70-х · без фото",
        mood_prompt.MoodInput(
            boards=((6, "me"), (5, "want")),
            words=("Свободная", "Тёплая", "Солнечная"),
            palette=_pal(
                ("#E8D3B0", "песок"),
                ("#B5651D", "терракота"),
                ("#6B4226", "шоколад"),
                ("#8A9A5B", "мох"),
                ("#F2E6D0", "лён"),
            ),
            avoid=("heels",),
            animal="loshad",
            plant="poppy",
            places=("open", "mountains"),
            phrase="закат в пустыне и старая гитара",
            face=False,
        ),
    ),
    Persona(
        "p5",
        "Скандинавская тишина · без фото",
        mood_prompt.MoodInput(
            boards=((1, "me"), (5, "me"), (8, "pretty")),
            words=("Спокойная", "Чистая", "Северная"),
            palette=_pal(
                ("#F2F2F0", "снег"),
                ("#BFC7CC", "туман"),
                ("#6E7F8D", "сталь"),
                ("#2F3A44", "фьорд"),
                ("#D9CBB8", "овёс"),
            ),
            avoid=("rhinestones", "neon", "prints"),
            animal="lisa",
            plant="anemone",
            places=("forest", "water"),
            phrase=None,
            face=False,
        ),
    ),
    Persona(
        "p6",
        "Y2K, розовое стекло · без фото",
        mood_prompt.MoodInput(
            boards=((12, "me"), (14, "want")),
            words=("Игривая", "Блестящая", "Смелая"),
            palette=_pal(
                ("#F7C6D9", "барби"),
                ("#C8A2C8", "сирень"),
                ("#BFE3F2", "небо"),
                ("#FFFFFF", "белый"),
                ("#E5E4E2", "хром"),
            ),
            avoid=("oversize",),
            animal="koshka",
            plant="dahlia",
            places=("city", "home"),
            phrase="блёстки и розовое стекло",
            face=False,
        ),
    ),
)


# ── вызовы ───────────────────────────────────────────────────────────────────────────────────


def _provider(settings: Settings, model: str, kv: MemKV) -> HiggsfieldProvider:
    s = settings.model_copy(update={"mood_image_model": model, "mood_gen_timeout_sec": 300})
    return HiggsfieldProvider(s, kv, client_factory=_client)  # type: ignore[arg-type]


async def _reserve_for(p: HiggsfieldProvider, req: DrawRequest) -> float:
    if p.model == MODELS[2]:
        return FLARE_RESERVE_USD
    usd = await p.estimate(req) / 1_000_000
    if usd <= 0:
        raise RuntimeError(f"{p.model}: /estimate не ответил — без цены не запускаем")
    return usd


async def portrait(
    settings: Settings, budget: Budget, kv: MemKV, i: int, run_dir: Path
) -> str | None:
    """Портрет персоны: Grok без референсов. → публичная ссылка Higgsfield (живёт 7 дней)."""
    p = _provider(settings, PORTRAIT_MODEL, kv)
    body = {"prompt": PORTRAITS[i], "aspect_ratio": "3:4", "resolution": "1k", "quality": "medium"}
    p._input = lambda _req, _urls: body  # type: ignore[method-assign,assignment]
    req = DrawRequest(prompt=PORTRAITS[i], negative="", idem_key=f"{budget.run_id}:portrait:{i}")
    reserve = await _reserve_for(p, req)
    await budget.reserve(reserve, f"портрет {i}")
    url_box: dict[str, str] = {}
    orig = p._download

    async def keep(client: httpx.AsyncClient, url: str, rid: str, cost: int) -> bytes:
        url_box["url"] = url
        return await orig(client, url, rid, cost)

    p._download = keep  # type: ignore[method-assign,assignment]
    try:
        res = await p.draw(req)
    except ImageError as exc:
        await budget.settle(
            reserve,
            reserve if exc.charged else 0.0,
            {"kind": "portrait", "i": i, "error": exc.reason},
        )
        print(f"  портрет {i}: {exc.reason}")
        return None
    await budget.settle(
        reserve, reserve, {"kind": "portrait", "i": i, "request_id": res.request_id}
    )
    (run_dir / f"portrait-{i}.jpg").write_bytes(normalize_image(res.image)[0])
    return url_box.get("url")


def _refs(model: str, persona: Persona, face: RefImage | None) -> list[RefImage]:
    slots = REF_CAP[model]
    refs: list[RefImage] = []
    if face is not None:
        refs.append(face)
    owner = _owner_refs()
    refs += owner[: max(0, slots - len(refs) - (1 if slots > 3 else 0))]
    answers = {"status": {str(n): st for n, st in persona.inp.boards}}
    refs += _board_refs(answers, max(0, slots - len(refs)), need_one=not refs)
    return refs


async def collage(
    settings: Settings,
    claude: Settings,
    budget: Budget,
    kv: MemKV,
    persona: Persona,
    written: mood_prompt.MoodPrompt,
    face: RefImage | None,
    model: str,
    run_dir: Path,
) -> dict[str, Any]:
    p = _provider(settings, model, kv)
    refs = _refs(model, persona, face)
    req = DrawRequest(
        prompt=written.prompt,
        negative=written.negative,
        refs=tuple(refs),
        seed=secrets.randbelow(2_000_000_000),
        idem_key=f"{budget.run_id}:{persona.key}:{model.split('/')[0]}",
    )
    out: dict[str, Any] = {"persona": persona.key, "model": model, "refs": len(refs)}
    reserve = await _reserve_for(p, req)
    await budget.reserve(reserve, f"{persona.key} {model}")
    started = time.monotonic()
    try:
        res = await p.draw(req)
    except ImageError as exc:
        await budget.settle(reserve, reserve if exc.charged else 0.0, {**out, "error": exc.reason})
        out.update(error=exc.reason, charged=exc.charged, usd=reserve if exc.charged else 0.0)
        return out
    secs = round(time.monotonic() - started, 1)
    await budget.settle(reserve, reserve, {**out, "request_id": res.request_id, "secs": secs})
    image, w, h = normalize_image(res.image)
    name = f"{persona.key}-{model.split('/')[0]}.jpg"
    (run_dir / name).write_bytes(image)
    await budget.reserve(HAIKU_RESERVE_USD, "проверка Haiku")
    verdict, chk = await mood_prompt.check(claude, image)
    chk_usd = (
        stylist_quota.cost_usd_micro(
            claude, chk.model, chk.input_tokens or 0, chk.output_tokens or 0
        )
        / 1e6
        if chk
        else 0.0
    )
    await budget.settle(
        HAIKU_RESERVE_USD, chk_usd, {"kind": "check", "persona": persona.key, "model": model}
    )
    out.update(
        file=name,
        w=w,
        h=h,
        secs=secs,
        usd=round(reserve, 4),
        request_id=res.request_id,
        palette_fit=mood_prompt.palette_fit(image, persona.inp.palette),
        check={
            "text": verdict.text,
            "logo": verdict.logo,
            "child": verdict.child,
            "nudity": verdict.nudity,
            "screenshot": verdict.screenshot,
            "checked": verdict.checked,
            "hard": verdict.hard,
        },
    )
    return out


# ── страница оценки ──────────────────────────────────────────────────────────────────────────


def page(run_dir: Path, results: list[dict[str, Any]], prompts: dict[str, str]) -> None:
    rng = random.Random(7)  # noqa: S311 — порядок колонок, не секрет
    refs = sorted(p.name for p in run_dir.glob("ref-*.jpg"))
    blocks: list[str] = []
    mapping: dict[str, dict[str, Any]] = {}
    for persona in PERSONAS:
        rows = [r for r in results if r["persona"] == persona.key]
        rng.shuffle(rows)
        cells = []
        for letter, r in zip("ABC", rows, strict=False):
            cid = f"{persona.key}-{letter}"
            mapping[cid] = r
            img = (
                f'<img src="{html.escape(r["file"])}" alt="">'
                if r.get("file")
                else f'<div class="miss">нет картинки: {html.escape(str(r.get("error")))}</div>'
            )
            face = (
                '<div class="q">Лицо: '
                + "".join(
                    f'<label><input type="radio" name="face-{cid}" value="{v}"> {t}</label>'
                    for v, t in (("yes", "похожа"), ("part", "отчасти"), ("no", "нет"))
                )
                + "</div>"
                if persona.portrait is not None
                else ""
            )
            cells.append(
                f'<figure data-cell="{cid}"><b>{letter}</b>{img}<div class="q">Вау: '
                + "".join(
                    f'<label><input type="radio" name="wow-{cid}" value="{n}"> {n}</label>'
                    for n in range(1, 6)
                )
                + f'</div>{face}<div class="q"><label><input type="checkbox" name="bad-{cid}"> брак (текст, лого, '
                f'чужое лицо из референса)</label></div><div class="reveal" hidden></div></figure>'
            )
        face_img = (
            f'<img class="face" src="portrait-{persona.portrait}.jpg" alt="её фото">'
            if persona.portrait is not None
            else '<div class="face none">без фото</div>'
        )
        sw = "".join(f'<i style="background:{c["hex"]}"></i>' for c in persona.inp.palette)
        blocks.append(
            f"<section><header>{face_img}<div><h2>{html.escape(persona.title)}</h2>"
            f'<p>{html.escape(" · ".join(persona.inp.words))}</p><p class="sw">{sw}</p>'
            f"<details><summary>текст для модели</summary><pre>{html.escape(prompts.get(persona.key, ''))}</pre>"
            f'</details></div></header><div class="row">{"".join(cells)}</div></section>'
        )
    data = base64.b64encode(json.dumps(mapping, ensure_ascii=False).encode()).decode()
    ref_html = "".join(f'<img src="{r}" alt="референс">' for r in refs)
    doc = f"""<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>Eval мудборда</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body{{margin:0;padding:24px;background:#f4ebef;color:#272128;font:15px/1.45 system-ui,sans-serif}}
h1{{margin:0 0 6px;font-size:24px}} .refs{{display:flex;gap:10px;margin:12px 0 28px;overflow-x:auto}}
.refs img{{height:300px;border-radius:12px}} section{{margin:0 0 40px;padding:18px;background:#fdf7f9;border-radius:18px}}
header{{display:flex;gap:16px;align-items:flex-start;margin-bottom:12px}} .face{{width:90px;height:120px;object-fit:cover;border-radius:12px;flex:none}}
.face.none{{display:flex;align-items:center;justify-content:center;background:#ece0e5;color:#6b5e64;font-size:13px}}
h2{{margin:0;font-size:18px}} p{{margin:4px 0}} .sw i{{display:inline-block;width:18px;height:18px;border-radius:9px;margin-right:4px;box-shadow:0 0 0 1px #0002}}
.row{{display:grid;grid-template-columns:repeat(3,minmax(240px,1fr));gap:14px}} figure{{margin:0}}
figure img{{width:100%;border-radius:12px;display:block}} figure b{{display:block;font-size:20px;margin-bottom:4px}}
.q{{margin-top:6px;font-size:14px}} .q label{{margin-right:8px;white-space:nowrap}} .miss{{padding:40px 10px;background:#ece0e5;border-radius:12px}}
.reveal{{margin-top:6px;padding:8px;background:#f4ebef;border-radius:10px;font-size:13px}} button{{font:inherit;padding:12px 18px;border:0;border-radius:12px;background:#232323;color:#fff}}
table{{border-collapse:collapse;margin-top:12px}} td,th{{padding:6px 10px;border-bottom:1px solid #e6d6dc;text-align:left}} pre{{white-space:pre-wrap}}
</style></head><body>
<h1>Мудборд: какой коллаж вау</h1>
<p>Референсы — твои. У каждой персоны три коллажа разных моделей в случайном порядке. Оцени вау 1–5, у персон с фото —
похожесть лица, отметь брак. Потом «Показать модели».</p>
<div class="refs">{ref_html}</div>
{"".join(blocks)}
<button id="go">Показать модели</button> <button id="copy">Скопировать итог</button><div id="sum"></div>
<script>
const M = JSON.parse(new TextDecoder().decode(Uint8Array.from(atob("{data}"), c => c.charCodeAt(0))));
const KEY = "mood-eval-{run_dir.name}";
const form = () => Object.fromEntries([...document.querySelectorAll("input")].filter(i => i.checked).map(i => [i.name, i.type === "checkbox" ? true : i.value]));
try {{ const s = JSON.parse(localStorage.getItem(KEY) || "{{}}"); for (const [n, v] of Object.entries(s)) {{
  const el = document.querySelector(`input[name="${{n}}"]${{v === true ? "" : `[value="${{v}}"]`}}`); if (el) el.checked = true; }} }} catch (e) {{}}
document.addEventListener("change", () => {{ try {{ localStorage.setItem(KEY, JSON.stringify(form())); }} catch (e) {{}} }});
function summary() {{
  const f = form(), by = {{}};
  for (const [cid, r] of Object.entries(M)) {{
    const m = r.model, s = by[m] ||= {{model: r.model, wow: [], face: {{yes: 0, part: 0, no: 0}}, bad: 0, usd: 0, secs: []}};
    if (f["wow-" + cid]) s.wow.push(+f["wow-" + cid]); if (f["face-" + cid]) s.face[f["face-" + cid]]++;
    if (f["bad-" + cid]) s.bad++; s.usd += r.usd || 0; if (r.secs) s.secs.push(r.secs);
  }}
  return Object.values(by).map(s => ({{...s, wow_avg: s.wow.length ? +(s.wow.reduce((a, b) => a + b, 0) / s.wow.length).toFixed(2) : null,
    secs_avg: s.secs.length ? +(s.secs.reduce((a, b) => a + b, 0) / s.secs.length).toFixed(0) : null}}));
}}
document.getElementById("go").onclick = () => {{
  const rows = summary();
  document.getElementById("sum").innerHTML = "<table><tr><th>модель</th><th>вау</th><th>лицо похожа/отчасти/нет</th><th>брак</th><th>с, в среднем</th><th>$ всего</th></tr>" +
    rows.map(s => `<tr><td>${{s.model}}</td><td>${{s.wow_avg ?? "-"}}</td><td>${{s.face.yes}}/${{s.face.part}}/${{s.face.no}}</td><td>${{s.bad}}</td><td>${{s.secs_avg ?? "-"}}</td><td>${{s.usd.toFixed(2)}}</td></tr>`).join("") + "</table>";
  for (const [cid, r] of Object.entries(M)) {{
    const el = document.querySelector(`[data-cell="${{cid}}"] .reveal`); if (!el) continue; el.hidden = false;
    const c = r.check || {{}};
    el.textContent = `${{r.model}} · ${{r.secs ?? "-"}} с · $${{(r.usd || 0).toFixed(3)}} · палитра ${{r.palette_fit ?? "-"}} · Haiku: текст ${{c.text ?? "-"}}${{c.logo ? ", лого" : ""}}${{c.child ? ", ребёнок" : ""}}${{c.nudity ? ", обнажённость" : ""}}`;
  }}
}};
document.getElementById("copy").onclick = () => navigator.clipboard.writeText(JSON.stringify({{summary: summary(), marks: form()}}));
</script></body></html>"""
    (run_dir / "index.html").write_text(doc, "utf-8")


# ── прогон ───────────────────────────────────────────────────────────────────────────────────


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--dry", action="store_true", help="только план и цены по /estimate, без генераций"
    )
    ap.add_argument("--personas", default="", help="через запятую: p1,p4 — только эти")
    ap.add_argument(
        "--portraits-from", default="", help="прогон, чьи портреты взять (без генерации)"
    )
    ap.add_argument("--models", default="", help="через запятую: только эти модели")
    args = ap.parse_args()

    base = get_settings()
    key = os.environ.get("HIGGSFIELD_CREDENTIALS") or base.higgsfield_credentials
    if ":" not in key:
        raise SystemExit("HIGGSFIELD_CREDENTIALS не задан (key-id:key-secret)")
    settings = base.model_copy(update={"higgsfield_credentials": key})
    claude = base.model_copy(update={"stylist_provider": "anthropic"})
    if not claude.neuro_api_key:
        raise SystemExit("NEURO_API_KEY пуст: Claude не напишет текст и не проверит брак")
    if not _owner_refs():
        raise SystemExit(f"нет референсов владельца в {REFS_DIR}")

    OUT.mkdir(exist_ok=True)
    cap = float(os.environ.get("MOOD_EVAL_BUDGET_USD", "3"))
    budget = Budget.load(cap, args.dry)
    personas = [p for p in PERSONAS if not args.personas or p.key in args.personas.split(",")]
    models = tuple(m for m in MODELS if not args.models or m in args.models.split(","))
    kv = MemKV()

    # План: цена каждой генерации по /estimate до запуска.
    plan = 0.0
    for p in personas:
        for m in models:
            prov = _provider(settings, m, kv)
            dummy = RefImage("face", "image/jpeg", url="https://example.invalid/face.jpg")
            refs = _refs(m, p, dummy if p.portrait is not None else None)
            req = DrawRequest(prompt="x", negative="x", refs=tuple(refs))
            plan += FLARE_RESERVE_USD if m == MODELS[2] else await prov.estimate(req) / 1e6
    portraits_n = (
        0 if args.portraits_from else len({p.portrait for p in personas if p.portrait is not None})
    )
    plan += portraits_n * 0.06 + len(personas) * 4 * HAIKU_RESERVE_USD / 4
    print(
        f"план: {len(personas)} персон × {len(models)} модели + {portraits_n} портрета ≈ ${plan:.2f}; "
        f"потрачено раньше ${budget.total:.2f} из ${cap:.2f}"
    )
    if budget.total + plan > cap:
        raise SystemExit("план не влезает в потолок — уменьши персоны (--personas)")
    if args.dry:
        return

    run_dir = OUT / budget.run_id
    run_dir.mkdir()
    for i, ref in enumerate(sorted(REFS_DIR.iterdir()), 1):
        if ref.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
            shutil.copy(ref, run_dir / f"ref-{i}{ref.suffix.lower()}")

    faces: dict[int, RefImage | None] = {}
    for i in sorted({p.portrait for p in personas if p.portrait is not None}):
        if args.portraits_from:
            # Те же лица, что в прошлом прогоне: сравнение честнее, денег на портреты не нужно.
            # Портрет синтетический — заливается в Higgsfield как наш файл, без ссылки на S3.
            src = OUT / args.portraits_from / f"portrait-{i}.jpg"
            data = src.read_bytes()
            shutil.copy(src, run_dir / f"portrait-{i}.jpg")
            faces[i] = RefImage(f"portrait-{args.portraits_from}-{i}", "image/jpeg", data=data)
            continue
        url = await portrait(settings, budget, kv, i, run_dir)
        faces[i] = RefImage(f"face-{i}", "image/jpeg", url=url) if url else None
        print(f"портрет {i}: {'готов' if url else 'нет'} · потрачено ${budget.total:.3f}")

    results: list[dict[str, Any]] = []
    prompts: dict[str, str] = {}
    for p in personas:
        face = faces.get(p.portrait) if p.portrait is not None else None
        # Портрет не получился — персона рисуется без фото, честно для сравнения.
        inp = p.inp if face or p.portrait is None else dataclasses.replace(p.inp, face=False)
        await budget.reserve(HAIKU_RESERVE_USD, "текст Claude")
        written, spent = await mood_prompt.write(claude, inp, use_claude=True)
        w_usd = (
            stylist_quota.cost_usd_micro(
                claude, spent.model, spent.input_tokens or 0, spent.output_tokens or 0
            )
            / 1e6
            if spent
            else 0.0
        )
        await budget.settle(
            HAIKU_RESERVE_USD, w_usd, {"kind": "prompt", "persona": p.key, "src": written.source}
        )
        prompts[p.key] = f"[{written.source}]\n{written.prompt}\n\nNEGATIVE: {written.negative}"
        rows = await asyncio.gather(
            *(collage(settings, claude, budget, kv, p, written, face, m, run_dir) for m in models),
            return_exceptions=True,
        )
        for m, r in zip(models, rows, strict=True):
            if isinstance(r, BaseException):
                print(f"  {p.key} {m}: {type(r).__name__}: {r}")
                results.append({"persona": p.key, "model": m, "error": f"{type(r).__name__}"})
                if isinstance(r, BudgetExceeded):
                    break
            else:
                results.append(r)
                print(
                    f"  {p.key} {m.split('/')[0]}: {r.get('error') or 'ok'} {r.get('secs', '')}с "
                    f"палитра {r.get('palette_fit', '-')} · всего ${budget.total:.3f}"
                )
        page(run_dir, results, prompts)

    (run_dir / "results.json").write_text(
        json.dumps(
            {"results": results, "prompts": prompts, "hosts": sorted(HOSTS)},
            ensure_ascii=False,
            indent=2,
        ),
        "utf-8",
    )
    page(run_dir, results, prompts)
    print(
        f"готово: {run_dir / 'index.html'} · прогон ${budget.run:.3f}, всего ${budget.total:.3f} из ${cap:.2f}"
    )
    print("хосты:", ", ".join(sorted(HOSTS)))


if __name__ == "__main__":
    asyncio.run(main())
