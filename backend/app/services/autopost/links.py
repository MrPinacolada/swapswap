"""Ссылки кнопок под постом (спека tg-autopost §5, §6.1).

Telegram пускает в url-кнопки только https, поэтому кнопка ведёт на мост лендинга `/open`, а он
уже уводит в `swap://look/<id>` или в стор. UTM — чтобы переходы из канала были видны в
Метрике лендинга отдельно от остального трафика. У рубрики знака (D-184) `utm_campaign` свой и
`utm_content` = ключ знака: по ним считается метрика гейта 1→2.
"""

from __future__ import annotations

import re
from urllib.parse import urlencode

from app.core.config import Settings
from app.models.enums import AutopostKind, is_look_kind

_UTM = {"utm_source": "telegram", "utm_medium": "channel"}

LOOK_BUTTON = "Примерить образ"  # владелец 10.10
DEAL_BUTTON = "Отдать или забрать вещь"


def look_url(s: Settings, public_id: str, *, sign: str | None = None) -> str:
    q = {"look": public_id, **_UTM}
    if sign:
        q["utm_campaign"] = AutopostKind.ZODIAC_LOOK.value
        q["utm_content"] = sign
    else:
        q["utm_campaign"] = AutopostKind.DAILY_LOOK.value
    return f"{s.autopost_open_url}?{urlencode(q)}"


def deal_url(s: Settings) -> str:
    q = {"to": "darom", **_UTM, "utm_campaign": AutopostKind.DEAL_DONE.value}
    return f"{s.autopost_open_url}?{urlencode(q)}"


def button(
    s: Settings, kind: AutopostKind, public_id: str | None, *, sign: str | None = None
) -> tuple[str, str]:
    """(текст, url) единственной кнопки под постом. `sign` — ключ знака у поста рубрики."""
    if is_look_kind(kind):
        if not public_id:
            raise ValueError("у образа нет public_id")
        return LOOK_BUTTON, look_url(
            s, public_id, sign=sign if kind == AutopostKind.ZODIAC_LOOK else None
        )
    return DEAL_BUTTON, deal_url(s)


def message_url(s: Settings, chat_id: str | None, message_id: int | None) -> str | None:
    """Ссылка на пост в канале для CRM: по имени канала, иначе по числовому id (`t.me/c/…`)."""
    if not message_id:
        return None
    if s.tg_channel_username:
        return f"https://t.me/{s.tg_channel_username.lstrip('@')}/{message_id}"
    cid = (chat_id or "").strip()
    if cid.startswith("@"):
        return f"https://t.me/{cid[1:]}/{message_id}"
    if cid.startswith("-100") and cid[4:].isdigit():
        return f"https://t.me/c/{cid[4:]}/{message_id}"
    return None


def own_channel_message_id(s: Settings, url: str | None) -> int | None:
    """id сообщения, только если ссылка ведёт в НАШ канал (`t.me/<имя>/<id>` или
    `t.me/c/<числовой id>/<id>`). Чужой хост, чужой канал, мусор — `None`.

    HR5 2026-10-19 (M-3): «Отметить опубликованным» брало id из любой ссылки, а «Снять из канала»
    потом удаляло это сообщение ботом — модератор мог снести закреп или пост владельца.
    """
    if not url:
        return None
    base = url.strip().split("?", 1)[0].split("#", 1)[0].rstrip("/")
    for scheme in ("https://", "http://"):
        if base.lower().startswith(scheme):
            base = base[len(scheme) :]
            break
    parts = base.split("/")
    if len(parts) < 3 or parts[0].lower() not in {"t.me", "www.t.me", "telegram.me"}:
        return None
    channels: set[str] = set()
    if s.tg_channel_username:
        channels.add(s.tg_channel_username.lstrip("@").lower())
    cid = (s.tg_channel_chat_id or "").strip()
    if cid.startswith("@"):
        channels.add(cid[1:].lower())
    owner = parts[1].lower()
    if owner == "c" and len(parts) == 4:
        if not (cid.startswith("-100") and parts[2] == cid[4:]):
            return None
    elif len(parts) != 3 or owner not in channels:
        return None
    return message_id_from_url(parts[-1])


def message_id_from_url(url: str | None) -> int | None:
    """«Отметить опубликованным» со ссылкой на пост: id сообщения — последний сегмент пути."""
    if not url:
        return None
    tail = url.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]
    # Только ASCII-цифры и не длиннее 12: `str.isdigit` пропускал «²» и прочие Unicode-цифры
    # (int() на них падает 500), а длина без потолка — число мимо BIGINT (security L-2).
    return int(tail) if re.fullmatch(r"[0-9]{1,12}", tail) else None
