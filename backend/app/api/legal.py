"""Legal documents API (D-14). PUBLIC — the consent gate must show these BEFORE the user
authenticates. The mobile app and the landing both render the same backend-served text.

Набор документов — `legal_service.KNOWN_SLUGS`; сюда же входит `recsys` (правила применения
рекомендательных технологий, ст. 10.2-2 149-ФЗ, D-0.49 / юрист §5 п.5): он обязан быть
доступен без входа, как и политика, потому что закон требует публичного размещения."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.errors import AppError
from app.services import legal_service

router = APIRouter(prefix="/legal", tags=["legal"])


class LegalDocSummary(BaseModel):
    slug: str
    title: str
    version: str


class LegalDocFull(LegalDocSummary):
    body: str


@router.get("/documents", response_model=list[LegalDocSummary])
async def list_documents() -> list[LegalDocSummary]:
    return [
        LegalDocSummary(slug=d.slug, title=d.title, version=d.version)
        for d in legal_service.list_documents()
    ]


@router.get("/documents/{slug}", response_model=LegalDocFull)
async def get_document(slug: str) -> LegalDocFull:
    doc = legal_service.get_document(slug)
    if doc is None:
        raise AppError("not_found", "Документ не найден.", 404)
    return LegalDocFull(slug=doc.slug, title=doc.title, version=doc.version, body=doc.body)
