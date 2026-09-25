"""Подсказка «какую вещь вытаскивать» в промпте пэкшота fashn (владелец 23.09).

У модели `packshot` единственная ручка — `prompt`; на кадре магазина модель обычно в полном
образе, и «this garment only» без имени вещи она трактует как ей удобно. Поэтому перед общим
промптом идёт фраза с категорией (английскими словами из нашего ключа) и названием как в
карточке. Ничего о человеке.
"""

from __future__ import annotations

import base64

import pytest

from app.services.packshot import (
    FashnPackshotProvider,
    GarmentHint,
    category_words,
    describe_garment,
    packshot_prompt,
)

BASE = "Clean product packshot of this garment only. Remove the hanger."
HINT = "The product is {product}. Extract ONLY this garment. "


@pytest.mark.parametrize(
    ("key", "words"),
    [
        ("TOPS_SWEATERS", "sweaters (top)"),
        ("BOTTOMS_JEANS", "jeans (bottoms)"),
        ("DRESSES_DRESSES", "dresses (dress)"),
        ("KIDS_TOYS_SETS", "toys sets (kids' item)"),
        ("ACC_HATS", "hats (accessory)"),
        ("UNDER_SLEEPWEAR", "sleepwear (underwear or homewear)"),
        ("tops_hoodies", "hoodies (top)"),  # регистр ключа не важен
        ("MYSTERY_THING", "thing"),  # незнакомая группа — слова атомика
        ("TOPS", "top"),
        ("", None),
        (None, None),
    ],
)
def test_category_words(key: str | None, words: str | None) -> None:
    assert category_words(key) == words


def test_describe_garment_says_what_is_known_and_nothing_when_nothing_is() -> None:
    assert (
        describe_garment(GarmentHint("  Джемпер\nоверсайз ", "TOPS_SWEATERS"))
        == "sweaters (top) «Джемпер оверсайз»"
    )
    assert describe_garment(GarmentHint("Джемпер", None)) == "«Джемпер»"
    assert describe_garment(GarmentHint(None, "TOPS_SWEATERS")) == "sweaters (top)"
    assert describe_garment(GarmentHint()) is None
    assert describe_garment(None) is None
    long = describe_garment(GarmentHint("x" * 500, None))
    assert long is not None and len(long) == 162, "название режется, промпт не раздувается"


def test_packshot_prompt_prepends_the_hint_only_when_there_is_something_to_say() -> None:
    assert packshot_prompt(BASE, HINT, None) == BASE
    assert packshot_prompt(BASE, HINT, GarmentHint()) == BASE
    got = packshot_prompt(BASE, HINT, GarmentHint("Джемпер", "TOPS_SWEATERS"))
    assert got == "The product is sweaters (top) «Джемпер». Extract ONLY this garment. " + BASE
    # Сломанный шаблон в настройках — не повод ронять пэкшот: тогда без подсказки.
    assert packshot_prompt(BASE, "Bad {placeholder} ", GarmentHint("Джемпер")) == BASE
    assert packshot_prompt(BASE, "Bad {0} ", GarmentHint("Джемпер")) == BASE


def _provider(hint: str = HINT) -> FashnPackshotProvider:
    return FashnPackshotProvider(
        api_key="k",
        endpoint="https://fashn.example",
        prompt=BASE,
        hint_template=hint,
        generation_mode="fast",
        resolution="1k",
        timeout_sec=5,
        poll_interval_sec=0.1,
        no_train=True,
    )


def test_body_carries_the_hint_and_nothing_about_the_person() -> None:
    garment = GarmentHint("Джемпер", "TOPS_SWEATERS")
    body = _provider()._body(b"img", "image/jpeg", garment)  # noqa: SLF001
    inputs = body["inputs"]
    assert isinstance(inputs, dict)
    prompt = str(inputs["prompt"])
    assert prompt.startswith("The product is sweaters (top) «Джемпер». Extract ONLY this garment.")
    assert prompt.endswith(BASE)
    assert inputs["product_image"] == "data:image/jpeg;base64," + base64.b64encode(b"img").decode()
    assert body["model_name"] == "packshot"
    assert "user" not in prompt.lower() and "phone" not in prompt.lower()
    # Без подсказки — ровно прежний промпт: поведение до 23.09 не изменилось.
    plain = _provider()._body(b"img", "image/jpeg")  # noqa: SLF001
    plain_inputs = plain["inputs"]
    assert isinstance(plain_inputs, dict) and plain_inputs["prompt"] == BASE
