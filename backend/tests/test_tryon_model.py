"""§3.3: какая модель у человека и как её отдавать провайдеру.

Одна развилка — «готовая фигура или своё фото» — тянет три следствия: бакет, режим рендера и
трансграничное согласие (D-122). Разъехавшись, они дают не падение, а тихо неверный счёт или
фотографию тела, уехавшую за границу без разрешения. Поэтому заперты все три вместе.
"""

from __future__ import annotations

import pytest

from app.core.config import get_settings
from app.models.user import User
from app.services import model_presets, tryon_model


def _user(key: str | None, *, consent: bool = False) -> User:
    u = User(phone="+79990000001")
    u.tryon_model_key = key
    u.trans_border_consent = consent
    return u


def _source(key: str | None, *, consent: bool = False) -> tuple[User, tryon_model.ModelSource]:
    """Юзер и фигура, на которой ему реально нарисуют: через `resolve_or_default`, как в
    `daily_slate`. Порядок именно такой — сначала «на ком рисуем», потом «можно ли» (D-122)."""
    u = _user(key, consent=consent)
    return u, tryon_model.resolve_or_default(u, get_settings())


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


# --- foreign_render_allowed: кому нужно трансграничное согласие (D-122) ------------------------
#
# Смысл всей функции в том, что вопрос задаётся ЭФФЕКТИВНОЙ ФИГУРЕ, а не пользователю. До D-122
# спрашивали пользователя, и человек без галочки — то есть тот, чьего фото у нас и в помине нет —
# молча получал плоскую раскладку вещей вместо картинки на теле.


def test_a_preset_needs_no_foreign_consent() -> None:
    """Ядро D-122: на стоковой фигуре наружу уезжает НАША картинка из публичного бакета, а не
    изображение человека. Развернётся обратно — и мы снова замолчим перед тем, у кого своего фото
    нет вовсе."""
    user, src = _source("models/m.jpg")
    assert not user.trans_border_consent
    assert tryon_model.foreign_render_allowed(user, src)


def test_a_preset_is_allowed_with_consent_too() -> None:
    """Галочка сток не ломает: согласие лишь перестаёт быть условием, а не становится запретом."""
    user, src = _source("models/xl.jpg", consent=True)
    assert tryon_model.foreign_render_allowed(user, src)


def test_an_own_photo_without_consent_does_not_leave_the_country() -> None:
    """Своё фото — снимок в полный рост, человек узнаваем целиком. Без согласия не едет никуда."""
    user, src = _source("tryon-model/abc.jpg")
    assert not src.is_preset
    assert not tryon_model.foreign_render_allowed(user, src)


def test_an_own_photo_with_consent_is_allowed() -> None:
    user, src = _source("tryon-model/abc.jpg", consent=True)
    assert tryon_model.foreign_render_allowed(user, src)


@pytest.mark.parametrize("nothing", [None, ""])
def test_no_figure_at_all_falls_back_to_a_preset_and_renders(nothing: str | None) -> None:
    """Человек до выбора фигуры не дошёл — рисуем на средней (M) и согласия не спрашиваем. Это
    самый частый случай на входе в фичу и ровно тот, ради которого D-122 и делался: пустой ключ
    не должен превращаться в отказ."""
    user, src = _source(nothing)
    assert src.is_preset
    assert src.key == model_presets.key_of(tryon_model.DEFAULT_PRESET_ID)
    assert not user.trans_border_consent
    assert tryon_model.foreign_render_allowed(user, src)


@pytest.mark.parametrize(
    "weird",
    [
        "tryon-src/legacy.jpg",  # легаси-префикс временного фото тела
        "models",  # обрубок без слэша
        "wardrobe/models/x.jpg",  # `models/` не в начале ключа
        "MODELS/m.jpg",  # регистр
        "  models/m.jpg",  # ведущие пробелы
    ],
)
def test_a_key_that_is_not_a_preset_fails_closed(weird: str) -> None:
    """Битый или легаси-ключ фигуры НЕ должен читаться как «наш сток». Ошибиться тут можно только
    в одну сторону: принять чужой ключ за пресет значит отправить чьё-то фото тела за границу без
    согласия. Поэтому всё, что не под `models/`, считается личным и требует галочки."""
    user, src = _source(weird)
    assert not src.is_preset
    assert not tryon_model.foreign_render_allowed(user, src)
    assert tryon_model.foreign_render_allowed(_user(weird, consent=True), src)


def test_the_expensive_mode_travels_with_the_own_photo() -> None:
    """Три следствия развилки не должны расходиться: то, что требует согласия, оно же рисуется в
    дорогом режиме. Разъедутся — получим либо переплату на стоке, либо утечку по дешёвке."""
    s = get_settings()
    for key in ("models/m.jpg", "tryon-model/abc.jpg", None, "tryon-src/legacy.jpg"):
        user, src = _source(key)
        needs_consent = not tryon_model.foreign_render_allowed(user, src)
        expensive = src.generation_mode == s.tryon_generation_mode
        assert needs_consent == expensive == (not src.is_preset), key
