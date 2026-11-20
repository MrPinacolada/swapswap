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
    assert "Магазины" in text and "Сегодня" in text and "Нить" in text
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
    # D-197 (мудборд v4): версия поднята до 2.0 — новая цель и получатель.
    assert legal_service.current_consent_version() == "2.0"


def test_v2_documents_name_recipients_and_drop_darom_purposes() -> None:
    """Юр-проход 2.0 (26.10): цели Даром (сделки, чат, лента вещей) исключены вместе с таблицами
    m20, получатели за рубежом названы по именам, Нить — Цель 13. Внимание к карточке названо и в
    политике, и в правилах рекомендаций. Без бампа `consent_version` (решение владельца 27.08)."""
    for slug in ("privacy", "pd-consent"):
        doc = legal_service.get_document(slug)
        assert doc is not None
        assert "Персонализация ленты «Даром»" not in doc.body, slug
        assert "Цель 13: ИИ-стилист Нить" in doc.body, slug
        for recipient in ("Anthropic", "fashn.ai", "Higgsfield", "Google LLC", "Apple Inc."):
            assert recipient in doc.body, (slug, recipient)
        assert "открытие описания" in doc.body, slug
    recsys = legal_service.get_document("recsys")
    assert recsys is not None
    assert "открытие описания" in recsys.body
    assert "«Что учитываю в образах»" in recsys.body
    assert legal_service.current_consent_version() == "2.0"


def test_v4_documents_name_openai_and_entry_purposes() -> None:
    """Мудборд v4, шаг 6 (D-197): Цель 15 — OpenAI, отметка входа включает «Моё фото в мудбордах» и
    «Примерку на моём фото», отзыв удаляет фото мудбордов; прежнего переключателя нет нигде."""
    for slug in ("privacy", "pd-consent"):
        doc = legal_service.get_document(slug)
        assert doc is not None
        assert "OpenAI OpCo, LLC (США)" in doc.body, slug
        assert "«Моё фото в мудбордах»" in doc.body, slug
        assert "фотографии для мудбордов удаляются" in doc.body, slug
    for slug in ("privacy", "pd-consent", "oferta", "tos", "community-rules", "recsys"):
        doc = legal_service.get_document(slug)
        assert doc is not None
        assert "Моё фото в коллаже" not in doc.body, slug
        assert "Моё лицо на коллаже" not in doc.body, slug
