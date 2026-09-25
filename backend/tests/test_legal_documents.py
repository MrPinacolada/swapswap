"""Реестр юридических документов (D-14): что лежит в `app/legal/`, то и отдаёт API.

Тесты самого согласия (версии, хэши, гейт) живут в `test_consent.py`; здесь — только контракт
реестра: набор слагов, шапки и тело каждого документа. Отдельно закрыт `recsys` (D-0.49, юрист
§5 п.5 в 21-feed-personalisation): правила применения рекомендательных технологий по
ст. 10.2-2 149-ФЗ обязаны быть публично доступны, и ссылка на них стоит на лендинге рядом с
политикой — если файл потеряется или слаг в шапке перепутают, страница молча станет 404.
"""

from __future__ import annotations

import httpx
import pytest

from app.services import legal_service

RECSYS_TITLE = "Правила применения рекомендательных технологий"


def test_every_document_on_disk_is_a_known_slug_and_vice_versa() -> None:
    """Опечатка в frontmatter = документ под чужим слагом; файл без регистрации = клиенты о нём
    не знают. Оба случая — расхождение множеств."""
    loaded = {d.slug for d in legal_service.list_documents()}
    assert loaded == legal_service.KNOWN_SLUGS


def test_every_document_has_title_version_and_body() -> None:
    for doc in legal_service.list_documents():
        assert doc.title, f"{doc.slug}: пустой title в шапке"
        assert doc.version, f"{doc.slug}: пустая version в шапке"
        assert len(doc.body) > 200, f"{doc.slug}: тело подозрительно короткое"
        assert doc.body_hash and len(doc.body_hash) == 64


async def test_legal_documents_list_includes_recsys(api: httpx.AsyncClient) -> None:
    r = await api.get("/legal/documents")
    assert r.status_code == 200
    by_slug = {d["slug"]: d for d in r.json()}
    assert "recsys" in by_slug
    assert by_slug["recsys"]["title"] == RECSYS_TITLE
    assert by_slug["recsys"]["version"]


async def test_recsys_document_body_is_served(api: httpx.AsyncClient) -> None:
    r = await api.get("/legal/documents/recsys")
    assert r.status_code == 200
    body = r.json()
    assert body["slug"] == "recsys"
    assert body["title"] == RECSYS_TITLE
    # Обязательное содержание ст. 10.2-2 149-ФЗ: какие технологии, какие сведения, как
    # отказаться, контакт оператора. Проверяем по опорным словам, а не по точному тексту —
    # формулировки правит юрист, структура остаётся.
    text = body["body"]
    assert "Даром" in text and "Магазины" in text
    assert "support@swapswap.ru" in text
    # Выключателя нет (владелец 23.09): правила обязаны честно называть единственный выход.
    assert "удалением учётной записи" in text
    assert "Подстраивать магазины под меня" not in text


@pytest.mark.parametrize("slug", sorted(legal_service.KNOWN_SLUGS))
async def test_each_known_slug_is_served(api: httpx.AsyncClient, slug: str) -> None:
    r = await api.get(f"/legal/documents/{slug}")
    assert r.status_code == 200, slug
    assert r.json()["slug"] == slug


def test_privacy_and_consent_describe_shop_feed_personalisation() -> None:
    """Юрист §5 п.1: цель «Персонализация ленты магазинов» есть в обоих документах, основание
    договорное. Без бампа `consent_version`: `consent_required` (api/users.py::_user_read)
    сравнивает только версию, хэш тела пишется в аудит и на гейт не влияет."""
    for slug in ("privacy", "pd-consent"):
        doc = legal_service.get_document(slug)
        assert doc is not None
        assert "Цель 12" in doc.body, slug
        assert "Персонализация ленты магазинов" in doc.body, slug
    assert legal_service.current_consent_version() == "1.0"


def test_darom_personalisation_is_described_before_live_profile_flags() -> None:
    """Legal-гейт волны C (D-153/D-156): Цель 13 «Персонализация ленты «Даром»» и §2.1 recsys.md
    обязаны лежать в коде раньше, чем `FEED_PROFILE_V2` / `FEED_ATTENTION` тронут живой трафик
    (доки уезжают тем же деплоем, флаги включаются после). Тест держит тексты от случайного
    отката: сессионный отклик — свёртка того же журнала, внимание названо, холдаут — с долей."""
    for slug in ("privacy", "pd-consent"):
        doc = legal_service.get_document(slug)
        assert doc is not None
        assert "Цель 13" in doc.body, slug
        assert "Персонализация ленты «Даром»" in doc.body, slug
        assert "открытие описания" in doc.body, slug
    recsys = legal_service.get_document("recsys")
    assert recsys is not None
    assert "тот же журнал решений" in recsys.body
    assert "Базовый вариант" in recsys.body and "0%" in recsys.body
    assert "открытие описания" in recsys.body
    # Договорное основание, как у Цели 12: экран согласий повторно не показывается.
    assert legal_service.current_consent_version() == "1.0"
