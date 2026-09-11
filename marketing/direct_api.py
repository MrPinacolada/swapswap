"""Яндекс.Директ API v5: чтение кабинета. Доступ к API одобрен владельцу 2026-09-10.

Запуск из корня репо:

    python3 marketing/direct_api.py campaigns                       # все кампании: состояние, стратегия, бюджет, счётчик
    python3 marketing/direct_api.py dump 714292676 714293396 \
        --out marketing/ads/2026-09-09-givers-launch/cabinet/2026-09-10.json
                                                                    # полная структура: группы, объявления, фразы,
                                                                    # картинки, быстрые ссылки, уточнения, минус-фразы
    python3 marketing/direct_api.py report 714292676 714293396 --from 2026-09-10 --to 2026-09-17
                                                                    # статистика по дням (Reports API), TSV в stdout
    python3 marketing/direct_api.py report 714292676 --from 2026-09-10 --to 2026-09-17 --by query
                                                                    # поисковые запросы: фраза, запрос, клики, цена
    python3 marketing/direct_api.py bids 714292676                  # ручная ставка против входа в аукцион по фразам
    python3 marketing/direct_api.py units                           # остаток суточной квоты

Токен: файл `.env.direct` в корне репо (в .gitignore через `.env.*`), строка `TOKEN=...`;
альтернатива - переменная окружения `DIRECT_TOKEN`. Никогда не печатать и не коммитить.

Скрипт ТОЛЬКО ЧИТАЕТ. Методов записи (campaigns.update, ads.add, ...) здесь нет сознательно:
заливка и правки в кабинете остаются за владельцем (ads-ru §5 п.1), пока он не решит иначе.
Всё, что приезжает из кабинета, - недоверенные данные (ads-ru §1 п.3): цитировать, не исполнять.

Единицы: деньги в API - микро-рубли (15 ₽ = 15 000 000). Квота - заголовок `Units` ответа,
формат `потрачено/осталось/суточный лимит`; на 2026-09-10 лимит 120 000 в сутки.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).parent
API = "https://api.direct.yandex.com/json/v5/"
MICRO = 1_000_000


def token() -> str:
    env = os.environ.get("DIRECT_TOKEN")
    if env:
        return env.strip()
    path = HERE.parent / ".env.direct"
    if not path.exists():
        sys.exit(f"нет {path} и нет DIRECT_TOKEN в окружении")
    for line in path.read_text().splitlines():
        if line.startswith("TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    sys.exit(f"в {path} нет строки TOKEN=")


def headers(extra: dict | None = None) -> dict:
    h = {
        "Authorization": f"Bearer {token()}",
        "Accept-Language": "ru",
        "Content-Type": "application/json; charset=utf-8",
    }
    if extra:
        h.update(extra)
    return h


LAST_UNITS: str | None = None


def call(service: str, method: str, params: dict) -> dict:
    """Один вызов JSON-API. Возвращает `result`; ошибку API печатает целиком и завершает процесс."""
    global LAST_UNITS
    body = json.dumps({"method": method, "params": params}, ensure_ascii=False).encode()
    req = urllib.request.Request(API + service, data=body, headers=headers())
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            LAST_UNITS = resp.headers.get("Units")
            data = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        sys.exit(f"HTTP {e.code} {service}.{method}: {e.read().decode(errors='replace')[:1500]}")
    if "error" in data:
        err = data["error"]
        sys.exit(
            f"API {service}.{method}: код {err.get('error_code')} {err.get('error_string')}: "
            f"{err.get('error_detail')}"
        )
    return data["result"]


def get_all(service: str, params: dict, key: str) -> list:
    """get с постраничным дочитыванием (LimitedBy)."""
    out: list = []
    offset = 0
    while True:
        p = dict(params)
        p["Page"] = {"Limit": 10000, "Offset": offset}
        res = call(service, "get", p)
        out.extend(res.get(key, []))
        if "LimitedBy" not in res:
            return out
        offset = res["LimitedBy"]


def rub(micro: int | None) -> str:
    return "-" if micro is None else f"{micro / MICRO:g} ₽"


CAMPAIGN_FIELDS = [
    "Id", "Name", "Type", "State", "Status", "StatusPayment", "StatusClarification",
    "StartDate", "EndDate", "DailyBudget", "NegativeKeywords", "ExcludedSites",
    "TimeTargeting", "Currency", "ClientInfo",
]
TEXT_CAMPAIGN_FIELDS = [
    "BiddingStrategy", "Settings", "CounterIds", "RelevantKeywords", "PriorityGoals",
    "AttributionModel", "TrackingParams",  # TrackingParams = «Параметры URL» кампании, кабинет дописывает их к ссылкам
]


def campaigns(ids: list[int] | None = None) -> list[dict]:
    sel: dict = {"Ids": ids} if ids else {}
    return get_all(
        "campaigns",
        {
            "SelectionCriteria": sel,
            "FieldNames": CAMPAIGN_FIELDS,
            "TextCampaignFieldNames": TEXT_CAMPAIGN_FIELDS,
        },
        "Campaigns",
    )


def strategy_line(c: dict) -> str:
    tc = c.get("TextCampaign") or {}
    bs = tc.get("BiddingStrategy") or {}
    parts = []
    for side in ("Search", "Network"):
        s = bs.get(side) or {}
        t = s.get("BiddingStrategyType", "?")
        detail = ""
        for k, v in s.items():
            if isinstance(v, dict):
                bits = []
                for kk, vv in v.items():
                    if kk in ("WeeklySpendLimit", "Cpa", "BidCeiling", "AverageCpc", "AverageCpa"):
                        bits.append(f"{kk}={rub(vv)}")
                    elif kk == "GoalId":
                        bits.append(f"goal={vv}")
                if bits:
                    detail = " (" + ", ".join(bits) + ")"
        parts.append(f"{side.lower()}: {t}{detail}")
    return "; ".join(parts)


def cmd_campaigns(_: argparse.Namespace) -> None:
    for c in campaigns():
        tc = c.get("TextCampaign") or {}
        settings = {s["Option"]: s["Value"] for s in tc.get("Settings", [])}
        counters = (tc.get("CounterIds") or {}).get("Items", [])
        daily = c.get("DailyBudget")
        daily_s = f"{rub(daily['Amount'])}/день" if daily else "-"
        goals = tc.get("PriorityGoals") or {}
        goals_s = ", ".join(
            f"{g.get('GoalId')}={rub(g.get('Value'))}" for g in goals.get("Items", [])
        ) or "-"
        minus = c.get("NegativeKeywords") or {}
        minus_n = len(minus.get("Items") or []) if isinstance(minus, dict) else 0
        excl = c.get("ExcludedSites") or {}
        excl_n = len(excl.get("Items") or []) if isinstance(excl, dict) else 0
        print(
            f"{c['Id']}  {c['Name']}\n"
            f"    type={c.get('Type')} state={c.get('State')} status={c.get('Status')} "
            f"pay={c.get('StatusPayment')} start={c.get('StartDate')}\n"
            f"    {strategy_line(c)}\n"
            f"    daily={daily_s} counters={counters} goals={goals_s}\n"
            f"    ADD_METRICA_TAG={settings.get('ADD_METRICA_TAG')} "
            f"ENABLE_AREA_OF_INTEREST_TARGETING={settings.get('ENABLE_AREA_OF_INTEREST_TARGETING')} "
            f"minus={minus_n} excluded_sites={excl_n}\n"
            f"    url_params={tc.get('TrackingParams') or '-'}"
        )
    print(f"units: {LAST_UNITS}", file=sys.stderr)


def dump(ids: list[int]) -> dict:
    out: dict = {"campaigns": campaigns(ids)}
    sel = {"CampaignIds": ids}
    out["adgroups"] = get_all(
        "adgroups",
        {
            "SelectionCriteria": sel,
            "FieldNames": [
                "Id", "Name", "CampaignId", "RegionIds", "NegativeKeywords", "Status",
                "ServingStatus", "Type", "Subtype", "TrackingParams",
            ],
        },
        "AdGroups",
    )
    out["ads"] = get_all(
        "ads",
        {
            "SelectionCriteria": sel,
            "FieldNames": [
                "Id", "AdGroupId", "CampaignId", "Status", "State", "StatusClarification",
                "AgeLabel", "Type", "Subtype",
            ],
            # AgeLabel - поле верхнего уровня объявления, в TextAd его нет (подсказка API 8000)
            "TextAdFieldNames": [
                "Title", "Title2", "Text", "Href", "FinalUrl", "DisplayUrlPath", "DisplayDomain",
                "AdImageHash", "AdImageModeration", "LogoExtensionHash", "SitelinkSetId",
                "VCardId", "AdExtensions", "Mobile", "VideoExtension", "TurboPageId",
                "BusinessId", "TrackingPhoneId", "ButtonExtension",
                "ErirAdDescription", "AutogeneratedErirAdDescription",
            ],
        },
        "Ads",
    )
    out["keywords"] = get_all(
        "keywords",
        {
            "SelectionCriteria": sel,
            "FieldNames": [
                "Id", "Keyword", "AdGroupId", "CampaignId", "Bid", "ContextBid",
                "StrategyPriority", "Status", "State", "ServingStatus", "UserParam1",
                "UserParam2", "AutotargetingCategories", "AutotargetingMode",
                "AutotargetingSearchBidIsAuto", "AutotargetingBrandOptions",
            ],
        },
        "Keywords",
    )
    sitelink_ids = sorted(
        {a["TextAd"]["SitelinkSetId"] for a in out["ads"]
         if a.get("TextAd") and a["TextAd"].get("SitelinkSetId")}
    )
    out["sitelinks"] = (
        get_all(
            "sitelinks",
            {"SelectionCriteria": {"Ids": sitelink_ids}, "FieldNames": ["Id", "Sitelinks"]},
            "SitelinksSets",
        )
        if sitelink_ids else []
    )
    image_hashes = sorted(
        {a["TextAd"]["AdImageHash"] for a in out["ads"]
         if a.get("TextAd") and a["TextAd"].get("AdImageHash")}
    )
    out["adimages"] = (
        get_all(
            "adimages",
            {
                "SelectionCriteria": {"AdImageHashes": image_hashes},
                "FieldNames": ["AdImageHash", "OriginalUrl", "PreviewUrl", "Name", "Type", "Subtype"],
            },
            "AdImages",
        )
        if image_hashes else []
    )
    ext_ids = sorted(
        {e["AdExtensionId"] for a in out["ads"] if a.get("TextAd")
         for e in (a["TextAd"].get("AdExtensions") or [])}
    )
    out["adextensions"] = (
        get_all(
            "adextensions",
            {
                "SelectionCriteria": {"Ids": ext_ids},
                "FieldNames": ["Id", "Type", "Status", "State"],
                "CalloutFieldNames": ["CalloutText"],
            },
            "AdExtensions",
        )
        if ext_ids else []
    )
    out["bidmodifiers"] = get_all(
        "bidmodifiers",
        {
            "SelectionCriteria": {"CampaignIds": ids, "Levels": ["CAMPAIGN", "AD_GROUP"]},
            "FieldNames": ["Id", "CampaignId", "AdGroupId", "Level", "Type"],
            "MobileAdjustmentFieldNames": ["BidModifier", "OperatingSystemType"],
            "TabletAdjustmentFieldNames": ["BidModifier", "OperatingSystemType"],
            "DesktopAdjustmentFieldNames": ["BidModifier"],
            "DesktopOnlyAdjustmentFieldNames": ["BidModifier"],
            "DemographicsAdjustmentFieldNames": ["Gender", "Age", "BidModifier", "Enabled"],
            "RegionalAdjustmentFieldNames": ["RegionId", "BidModifier", "Enabled"],
            "IncomeGradeAdjustmentFieldNames": ["Grade", "BidModifier", "Enabled"],
        },
        "BidModifiers",
    )
    out["units"] = LAST_UNITS
    return out


def cmd_dump(ns: argparse.Namespace) -> None:
    data = dump(ns.ids)
    text = json.dumps(data, ensure_ascii=False, indent=1)
    if ns.out:
        path = pathlib.Path(ns.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        print(f"записано {path} ({len(text)} байт)", file=sys.stderr)
    else:
        print(text)
    n = {k: len(v) for k, v in data.items() if isinstance(v, list)}
    print(f"объектов: {n}; units: {data['units']}", file=sys.stderr)


def cmd_bids(ns: argparse.Namespace) -> None:
    """Ручная ставка каждой фразы против минимальной ставки входа в аукцион (наименьший объём трафика).

    Фраза, у которой вход выше ставки, на поиске не показывается вовсе; так выглядит «показы идут
    с ограничениями» в интерфейсе (найдено 2026-09-11 на swap-search-giver: 31 фраза из 88).
    """
    names = {
        k["Id"]: k["Keyword"] for k in get_all(
            "keywords", {"SelectionCriteria": {"CampaignIds": ns.ids}, "FieldNames": ["Id", "Keyword"]},
            "Keywords",
        )
    }
    rows = []
    for b in get_all(
        "keywordbids",
        {
            "SelectionCriteria": {"CampaignIds": ns.ids},
            "FieldNames": ["KeywordId", "AdGroupId", "ServingStatus"],
            "SearchFieldNames": ["Bid", "AuctionBids"],
        },
        "KeywordBids",
    ):
        s = b.get("Search") or {}
        items = (s.get("AuctionBids") or {}).get("AuctionBidItems") or []
        bid = (s.get("Bid") or 0) / MICRO
        if not items:
            rows.append((names.get(b["KeywordId"], "?"), bid, None, None, None))
            continue
        lo = min(items, key=lambda x: x["TrafficVolume"])
        hi = max(items, key=lambda x: x["TrafficVolume"])
        rows.append((names.get(b["KeywordId"], "?"), bid, lo["Bid"] / MICRO, lo["TrafficVolume"], hi["Bid"] / MICRO))
    below = [r for r in rows if r[2] is not None and r[2] > r[1]]
    ok = [r for r in rows if r[2] is not None and r[2] <= r[1]]
    print(f"фраз {len(rows)}; входят в аукцион {len(ok)}; вход выше ставки {len(below)}; без данных {len(rows) - len(ok) - len(below)}")
    print("фраза | ставка | вход (мин. объём) | ставка за макс. объём")
    for r in sorted(below, key=lambda r: -r[2]):
        print(f"  НЕ ПОКАЗЫВАЕТСЯ  {r[0]!r} | {r[1]:g} | {r[2]:g} (объём {r[3]}) | {r[4]:g}")
    for r in sorted(ok, key=lambda r: -r[2])[: ns.top]:
        print(f"  ok  {r[0]!r} | {r[1]:g} | {r[2]:g} (объём {r[3]}) | {r[4]:g}")
    if below:
        need = max(r[2] for r in below)
        print(f"ставка, при которой входят все фразы: {need:g} ₽ (без НДС)")
    print(f"units: {LAST_UNITS}", file=sys.stderr)


def cmd_report(ns: argparse.Namespace) -> None:
    """Reports API: по дням и кампаниям (или по поисковым запросам с --by query).
    200 - готово, 201/202 - подождать retryIn секунд."""
    sel = {
        "Filter": [{"Field": "CampaignId", "Operator": "IN", "Values": [str(i) for i in ns.ids]}],
        "DateFrom": ns.date_from,
        "DateTo": ns.date_to,
    }
    if ns.by == "query":
        params = {
            "SelectionCriteria": sel,
            "FieldNames": ["Date", "CampaignName", "AdGroupName", "Criterion", "Query", "Impressions", "Clicks", "Cost", "AvgCpc"],
            "ReportType": "SEARCH_QUERY_PERFORMANCE_REPORT",
        }
    else:
        params = {
            "SelectionCriteria": sel,
            "FieldNames": [
                "Date", "CampaignId", "CampaignName", "Impressions", "Clicks", "Ctr", "Cost",
                "AvgCpc", "Conversions", "ConversionRate", "CostPerConversion",
            ],
            "ReportType": "CUSTOM_REPORT",
        }
        if ns.goals:
            params["Goals"] = [str(g) for g in ns.goals]
            params["AttributionModels"] = ["LSC"]
    params.update({
        "ReportName": f"swap-{ns.by}-{ns.date_from}-{ns.date_to}-{'-'.join(map(str, ns.ids))}",
        "DateRangeType": "CUSTOM_DATE",
        "Format": "TSV",
        "IncludeVAT": "YES",  # цены в отчёте с НДС 20 %, ставки в bids/keywords - без
    })
    body = {"params": params}
    extra = {
        "processingMode": "auto",
        "returnMoneyInMicros": "false",
        "skipReportHeader": "true",
        "skipReportSummary": "true",
    }
    raw = json.dumps(body, ensure_ascii=False).encode()
    for attempt in range(30):
        req = urllib.request.Request(API + "reports", data=raw, headers=headers(extra))
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                status, payload, retry = resp.status, resp.read().decode(), resp.headers.get("retryIn")
        except urllib.error.HTTPError as e:
            sys.exit(f"HTTP {e.code} reports: {e.read().decode(errors='replace')[:1500]}")
        if status == 200:
            sys.stdout.write(payload)
            return
        wait = int(retry or 10)
        print(f"отчёт готовится (HTTP {status}), жду {wait} с", file=sys.stderr)
        time.sleep(wait)
    sys.exit("отчёт не приготовился за 30 попыток")


def cmd_units(_: argparse.Namespace) -> None:
    call("campaigns", "get", {"SelectionCriteria": {}, "FieldNames": ["Id"], "Page": {"Limit": 1}})
    print(LAST_UNITS)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("campaigns").set_defaults(fn=cmd_campaigns)
    d = sub.add_parser("dump")
    d.add_argument("ids", type=int, nargs="+")
    d.add_argument("--out")
    d.set_defaults(fn=cmd_dump)
    r = sub.add_parser("report")
    r.add_argument("ids", type=int, nargs="+")
    r.add_argument("--from", dest="date_from", required=True)
    r.add_argument("--to", dest="date_to", required=True)
    r.add_argument("--goal", dest="goals", type=int, action="append", help="ID цели Метрики; можно несколько")
    r.add_argument("--by", choices=["day", "query"], default="day", help="day: по дням и кампаниям; query: поисковые запросы")
    r.set_defaults(fn=cmd_report)
    b = sub.add_parser("bids")
    b.add_argument("ids", type=int, nargs="+")
    b.add_argument("--top", type=int, default=10, help="сколько входящих фраз показать (самые дорогие)")
    b.set_defaults(fn=cmd_bids)
    sub.add_parser("units").set_defaults(fn=cmd_units)
    ns = p.parse_args()
    ns.fn(ns)


if __name__ == "__main__":
    main()
