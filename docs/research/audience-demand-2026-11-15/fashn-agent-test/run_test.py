"""Сравнение: цепочка tryon-max (по вещи за вызов) против /v1/agent/images (все вещи одним запросом).
Запуск из backend/: .venv/bin/python <этот файл>. Ключ берётся из настроек дев-бэка и не печатается.
Тело: готовая фигура M (сгенерированная, не человек). Вещи: фото товаров магазинов из дев-базы."""

import base64
import json
import pathlib
import re
import sys
import time

import httpx

from app.core.config import get_settings

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "out"
OUT.mkdir(exist_ok=True)
S = get_settings()
API = S.tryon_endpoint.rstrip("/")
H = {"Authorization": f"Bearer {S.tryon_api_key}", "Content-Type": "application/json"}

OUTFITS = {
    "1_sweater_jeans_coat": ["TOPS_SWEATERS", "BOTTOMS_JEANS", "OUTERWEAR_COATS"],
    "2_shirt_skirt_blazer": ["TOPS_SHIRTS", "BOTTOMS_SKIRTS", "OUTERWEAR_BLAZERS"],
    "3_tshirt_pants_jacket": ["TOPS_TSHIRTS", "BOTTOMS_PANTS", "OUTERWEAR_JACKETS"],
}
WORD = {"TOPS": "top", "BOTTOMS": "bottoms", "OUTERWEAR": "outerwear"}


def picks() -> dict[str, str]:
    out = {}
    for line in (HERE / "picks.txt").read_text().splitlines():
        parts = line.split("|", 3)
        if len(parts) < 4:
            continue
        cat, _id, _title, pic = parts
        m = re.search(r"https?://[^\"\s}]+", pic)
        if m:
            out[cat] = m.group(0)
    return out


def data_uri(b: bytes, mime: str = "image/jpeg") -> str:
    return f"data:{mime};base64,{base64.b64encode(b).decode()}"


def fetch(c: httpx.Client, url: str) -> bytes:
    r = c.get(url, headers={"User-Agent": "Mozilla/5.0"}, follow_redirects=True, timeout=40)
    r.raise_for_status()
    return r.content


def credits(c: httpx.Client) -> float | None:
    try:
        r = c.get(f"{API}/v1/credits", headers=H, timeout=30)
        d = r.json().get("credits") or {}
        return d.get("total")
    except Exception as e:  # noqa: BLE001
        print("credits err", type(e).__name__)
        return None


def tryon_step(c: httpx.Client, model: bytes, garment: bytes) -> tuple[bytes, float]:
    t0 = time.time()
    body = {"model_name": "tryon-max", "inputs": {
        "model_image": data_uri(model), "product_image": data_uri(garment),
        "generation_mode": "balanced", "resolution": "1k", "num_images": 1}}
    r = c.post(f"{API}/v1/run", headers=H, json=body, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"run {r.status_code} {r.text[:200]}")
    jid = r.json()["id"]
    while True:
        time.sleep(3)
        st = c.get(f"{API}/v1/status/{jid}", headers=H, timeout=60).json()
        if st.get("status") == "completed":
            return fetch(c, st["output"][0]), time.time() - t0
        if st.get("status") in ("failed", "canceled"):
            raise RuntimeError(f"step failed {st.get('error')}")
        if time.time() - t0 > 300:
            raise RuntimeError("step timeout")


def agent(c: httpx.Client, model: bytes, garments: list[tuple[str, bytes]]) -> dict:
    t0 = time.time()
    names = ["second", "third", "fourth"]
    parts = [f"the {WORD[cat.split('_')[0]]} from the {names[i]} image" for i, (cat, _) in enumerate(garments)]
    prompt = ("Virtual try-on. Dress the woman in the first image in this complete outfit: "
              + ", ".join(parts) + ". All three garments must be worn together in one final image. "
              "Keep her face, hair, body shape, pose, framing and background exactly as in the first image. "
              "Do not add other clothes or accessories. Return exactly one final image.")
    body = {"prompt": prompt, "images": [data_uri(model)] + [data_uri(g) for _, g in garments],
            "generation_mode": "balanced", "resolution": "1k"}
    r = c.post(f"{API}/v1/agent/images", headers=H, json=body, timeout=900)
    try:
        d = r.json()
    except Exception:  # noqa: BLE001
        d = {"raw": r.text[:300]}
    d["_http"] = r.status_code
    d["_sec"] = round(time.time() - t0, 1)
    d["_hdr_credits"] = r.headers.get("X-Fashn-Credits-Used")
    d["_prompt"] = prompt
    return d


def main() -> None:
    only = sys.argv[1] if len(sys.argv) > 1 else None
    report = []
    with httpx.Client() as c:
        model = (HERE / "model_m.jpg").read_bytes()
        p = picks()
        print("credits before:", credits(c))
        for name, cats in OUTFITS.items():
            if only and not name.startswith(only):
                continue
            g = []
            for cat in cats:
                b = fetch(c, p[cat])
                (OUT / f"{name}__in_{cat}.jpg").write_bytes(b)
                g.append((cat, b))
            row = {"outfit": name}
            # цепочка
            b0 = credits(c)
            frame, secs = model, []
            try:
                for i, (cat, gb) in enumerate(g):
                    frame, s = tryon_step(c, frame, gb)
                    secs.append(round(s, 1))
                    (OUT / f"{name}__chain_step{i + 1}.png").write_bytes(frame)
                row["chain"] = {"ok": True, "sec": secs, "sec_total": round(sum(secs), 1)}
            except Exception as e:  # noqa: BLE001
                row["chain"] = {"ok": False, "err": str(e)[:200], "sec": secs}
            b1 = credits(c)
            row["chain"]["credits"] = None if b0 is None or b1 is None else round(b0 - b1, 2)
            # агент
            d = agent(c, model, g)
            preds = d.get("predictions") or []
            n = 0
            for pi, pr in enumerate(preds):
                for ri, url in enumerate(pr.get("results") or []):
                    try:
                        (OUT / f"{name}__agent_p{pi + 1}_{ri}.png").write_bytes(fetch(c, url))
                        n += 1
                    except Exception as e:  # noqa: BLE001
                        print("agent fetch err", type(e).__name__)
            b2 = credits(c)
            row["agent"] = {"http": d.get("_http"), "status": d.get("status"), "error": d.get("error"),
                            "sec": d.get("_sec"), "credits_reported": d.get("credits_used"),
                            "credits_header": d.get("_hdr_credits"),
                            "credits_balance_delta": None if b1 is None or b2 is None else round(b1 - b2, 2),
                            "operations": [(pr.get("tool"), pr.get("status"), pr.get("credits_used")) for pr in preds],
                            "images_saved": n, "raw": d.get("raw")}
            report.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
        print("credits after:", credits(c))
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))


main()
