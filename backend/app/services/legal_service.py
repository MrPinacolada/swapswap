"""Legal documents — single source of truth (D-14/D-28).

The RU documents live as Markdown (frontmatter: slug/title/version) under `app/legal/`.
The backend serves them (mobile + landing display the SAME text → no drift) and hashes the
body so a consent record pins exactly which text the subject accepted (ст.9 152-ФЗ audit).
Versioning is owned by `Settings.consent_version`.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.core.config import get_settings

_LEGAL_DIR = Path(__file__).resolve().parent.parent / "legal"

# Слаги, которые обязаны отдаваться `GET /legal/documents`. Сам загрузчик берёт всё из папки
# по frontmatter, поэтому список нужен не ему, а тесту: он ловит и опечатку в шапке файла, и
# документ, который положили в папку, но не зарегистрировали в клиентах (`LegalSlug` на мобилке
# и лендинге зеркалят этот набор руками — контракт у бэка).
#   - четыре обязательных документа согласия (D-14/D-28);
#   - `oferta` — публичная оферта платной услуги (D-55);
#   - `recsys` — правила применения рекомендательных технологий, ст. 10.2-2 149-ФЗ
#     (D-0.49, юрист §5 п.5 в 21-feed-personalisation): без публичной страницы лента
#     персонализироваться не имеет права, а Даром персонализируется уже сейчас.
KNOWN_SLUGS: frozenset[str] = frozenset(
    {"privacy", "tos", "community-rules", "pd-consent", "oferta", "recsys"}
)


@dataclass(frozen=True)
class LegalDocument:
    slug: str
    title: str
    version: str
    body: str

    @property
    def body_hash(self) -> str:
        return hashlib.sha256(self.body.encode("utf-8")).hexdigest()


def _parse(text: str) -> LegalDocument:
    """Parse `---\\nkey: value\\n---\\nbody`. Minimal (no YAML dep): slug/title/version only."""
    meta: dict[str, str] = {}
    body = text
    if text.startswith("---"):
        _, _, rest = text.partition("---")
        front, sep, body = rest.partition("\n---")
        if sep:
            body = body.lstrip("\n")
            for line in front.strip().splitlines():
                key, _, value = line.partition(":")
                meta[key.strip()] = value.strip().strip('"').strip("'")
    return LegalDocument(
        slug=meta.get("slug", ""),
        title=meta.get("title", ""),
        version=meta.get("version", "1.0"),
        body=body.strip(),
    )


@lru_cache
def _load() -> dict[str, LegalDocument]:
    docs: dict[str, LegalDocument] = {}
    if not _LEGAL_DIR.is_dir():
        return docs
    for path in sorted(_LEGAL_DIR.glob("*.md")):
        doc = _parse(path.read_text(encoding="utf-8"))
        if doc.slug:
            docs[doc.slug] = doc
    return docs


def list_documents() -> list[LegalDocument]:
    return list(_load().values())


def get_document(slug: str) -> LegalDocument | None:
    return _load().get(slug)


def document_hash(slug: str) -> str | None:
    doc = _load().get(slug)
    return doc.body_hash if doc is not None else None


def current_consent_version() -> str:
    return get_settings().consent_version
