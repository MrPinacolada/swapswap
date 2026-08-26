"""§3.3: какая модель у человека и как её отдавать провайдеру.

Одна развилка — «готовая фигура или своё фото» — тянет три следствия: бакет, способ передачи и
режим рендера. Разъехавшись, они дают не падение, а тихо неверный счёт или доступную снаружи
ссылку на фотографию тела. Поэтому заперты все три вместе.
"""

from __future__ import annotations

import pytest

from app.core.config import get_settings
from app.models.user import User
from app.services import model_presets, tryon_model


def _user(key: str | None) -> User:
    u = User(phone="+79990000001")
    u.tryon_model_key = key
    return u


def test_no_model_means_no_render_and_no_spend() -> None:
    """Штатное состояние до выбора: карточки на теле не рендерим и денег не тратим."""
    assert tryon_model.resolve(_user(None), get_settings()) is None
    assert tryon_model.resolve(_user(""), get_settings()) is None


def test_a_preset_renders_in_the_cheap_mode() -> None:
    """Готовая фигура — иллюстрация, ей хватает дешёвого режима."""
    s = get_settings()
    src = tryon_model.resolve(_user("models/m.jpg"), s)
    assert src is not None
    assert src.is_preset
    assert src.key == "models/m.jpg"
    assert src.generation_mode == s.tryon_generation_mode_preset


def test_an_own_photo_renders_in_the_expensive_mode() -> None:
    """Человек смотрит на СЕБЯ — разница между режимами видна, и качество окупается."""
    s = get_settings()
    src = tryon_model.resolve(_user("tryon-model/abc.jpg"), s)
    assert src is not None
    assert not src.is_preset
    assert src.generation_mode == s.tryon_generation_mode


def test_the_cheap_mode_is_actually_cheaper() -> None:
    """Смысл всей развилки — деньги. Если режимы сравняются, она перестанет что-либо экономить и
    останется только сложностью: fast = 1 кредит за вызов, balanced = 2."""
    s = get_settings()
    assert s.tryon_generation_mode_preset == "fast"
    assert s.tryon_generation_mode != s.tryon_generation_mode_preset


def test_every_preset_resolves_to_a_public_key() -> None:
    """Готовая фигура обязана лежать под публичным префиксом: приватный ключ отдавался бы
    подписанной ссылкой с коротким сроком, и карточки ломались бы через час."""
    from app.services.storage import is_public_key

    assert model_presets.PRESETS
    for p in model_presets.PRESETS:
        assert is_public_key(p.key), p.id
        assert model_presets.is_preset_key(p.key)
        assert model_presets.key_of(p.id) == p.key
    assert model_presets.get("нет-такой") is None
    assert not model_presets.is_preset_key("tryon-model/abc.jpg")


@pytest.mark.parametrize("bad", ["", "models", "wardrobe/models/x.jpg"])
def test_only_the_models_prefix_counts_as_a_preset(bad: str) -> None:
    """Похожий, но чужой ключ не должен превращать личное фото в «готовую фигуру»: это разом и
    неверный режим оплаты, и ссылка наружу вместо байтов."""
    assert not model_presets.is_preset_key(bad)
