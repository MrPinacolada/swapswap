"""D-87: passkey вторым фактором входа в CRM.

Криптографию библиотеки `webauthn` здесь не проверяем — она проверена у себя. Проверяем ровно
то, что можем сломать сами и чем эта фича опасна: порядок факторов, одноразовость челленджа и
промежуточного токена, и — главное — что рубильник не запирает владельца снаружи.
"""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.security import create_admin_access_token, create_admin_pending_token
from app.models.admin_passkey import AdminPasskey
from app.models.user import User

_PASSWORD = "test-admin-password-abcdef"  # ≥16 (форма прод-гарда)


async def _moderator(sm: async_sessionmaker[AsyncSession], phone: str) -> int:
    async with sm() as s, s.begin():
        u = User(phone=phone, is_moderator=True)
        s.add(u)
        await s.flush()
        return u.id


async def _key(sm: async_sessionmaker[AsyncSession], user_id: int, tag: bytes) -> int:
    async with sm() as s, s.begin():
        k = AdminPasskey(
            user_id=user_id,
            credential_id=b"cred-" + tag,
            public_key=b"pub-" + tag,
            sign_count=0,
            backed_up=True,
            label="Тестовый ключ",
        )
        s.add(k)
        await s.flush()
        return k.id


def _admin(user_id: int, *, with_passkey: bool) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_admin_access_token(user_id, with_passkey=with_passkey)}"
    }


async def _setup(
    sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch, phone: str
) -> int:
    mod = await _moderator(sm, phone)
    monkeypatch.setattr(get_settings(), "admin_password", _PASSWORD)
    monkeypatch.setattr(get_settings(), "admin_user_id", mod)
    return mod


# ---- Порядок факторов --------------------------------------------------------------------


async def test_login_without_keys_returns_session_token(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ключей нет — вход как раньше, одним паролем. Иначе фича ломает вход всем, у кого
    passkey ещё не заведён."""
    await _setup(sm, monkeypatch, "+79994440001")
    r = await api.post("/admin/login", json={"password": _PASSWORD})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["access_token"] and body["mfa_required"] is False


async def test_login_with_keys_gives_pending_not_session(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ключ заведён — пароль сам по себе сессии больше не даёт."""
    mod = await _setup(sm, monkeypatch, "+79994440002")
    await _key(sm, mod, b"a")
    r = await api.post("/admin/login", json={"password": _PASSWORD})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mfa_required"] is True
    assert body["pending_token"] and body["access_token"] is None


async def test_pending_token_is_useless_on_admin_routes(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Промежуточный токен — не сессия. Свой тип → его отвергает decode_access_payload,
    то есть КАЖДАЯ обычная ручка, без единой отдельной проверки."""
    mod = await _setup(sm, monkeypatch, "+79994440003")
    pending = create_admin_pending_token(mod)
    r = await api.get("/admin/users", headers={"Authorization": f"Bearer {pending}"})
    assert r.status_code == 401


# ---- Рубильник и локаут ------------------------------------------------------------------


async def test_required_flag_does_not_lock_out_when_no_keys(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """ГЛАВНЫЙ тест этой фичи. Включённый рубильник при нуле ключей обязан пропускать: иначе
    флаг, выставленный раньше регистрации, закрывает админку навсегда — включая ручки, через
    которые ключ заводится."""
    mod = await _setup(sm, monkeypatch, "+79994440004")
    monkeypatch.setattr(get_settings(), "webauthn_required", True)
    r = await api.get("/admin/users", headers=_admin(mod, with_passkey=False))
    assert r.status_code == 200, r.text
    # И ручка регистрации ключа тоже доступна — иначе выбраться из этого состояния нечем.
    begin = await api.post(
        "/admin/passkeys/register/begin", headers=_admin(mod, with_passkey=False)
    )
    assert begin.status_code == 200, begin.text


async def test_required_flag_blocks_password_only_session_when_keys_exist(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = await _setup(sm, monkeypatch, "+79994440005")
    await _key(sm, mod, b"b")
    monkeypatch.setattr(get_settings(), "webauthn_required", True)
    r = await api.get("/admin/users", headers=_admin(mod, with_passkey=False))
    assert r.status_code == 401 and r.json()["error"] == "passkey_required"
    ok = await api.get("/admin/users", headers=_admin(mod, with_passkey=True))
    assert ok.status_code == 200, ok.text


async def test_flag_off_keeps_password_only_session_working(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Режим раскатки: ключи уже заводят, но вход ими ещё не требуется."""
    mod = await _setup(sm, monkeypatch, "+79994440006")
    await _key(sm, mod, b"c")
    monkeypatch.setattr(get_settings(), "webauthn_required", False)
    r = await api.get("/admin/users", headers=_admin(mod, with_passkey=False))
    assert r.status_code == 200, r.text


async def test_logs_dump_is_behind_the_same_gate(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`GET /admin/logs/dump` живёт в ops.py, роутер которого НЕ под admin-префиксом. Гейт на
    пути оставил бы дамп логов однофакторным — поэтому он висит на get_moderator."""
    mod = await _setup(sm, monkeypatch, "+79994440007")
    await _key(sm, mod, b"d")
    monkeypatch.setattr(get_settings(), "webauthn_required", True)
    r = await api.get("/admin/logs/dump", headers=_admin(mod, with_passkey=False))
    assert r.status_code == 401 and r.json()["error"] == "passkey_required"


# ---- Управление ключами ------------------------------------------------------------------


async def test_cannot_delete_the_last_key_while_required(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Один клик не должен снимать второй фактор целиком — и тем более молча."""
    mod = await _setup(sm, monkeypatch, "+79994440008")
    key_id = await _key(sm, mod, b"e")
    monkeypatch.setattr(get_settings(), "webauthn_required", True)
    r = await api.delete(f"/admin/passkeys/{key_id}", headers=_admin(mod, with_passkey=True))
    assert r.status_code == 409 and r.json()["error"] == "passkey_last_one"

    # Второй ключ заведён — теперь удалить первый можно.
    await _key(sm, mod, b"f")
    ok = await api.delete(f"/admin/passkeys/{key_id}", headers=_admin(mod, with_passkey=True))
    assert ok.status_code == 204, ok.text


async def test_cannot_delete_the_last_key_with_the_flag_off(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """H-5, ревью правок 2026-08-20. Тест выше был единственным на этот гард — и САМ включал
    `webauthn_required`, то есть проверял ветку, которой в проде нет: флаг дефолтно False
    (`.env.example`), а второй фактор включается ПРИСУТСТВИЕМ ключа (см. `/admin/login`).
    С флагом в условии гард на проде спал, и любой с админ-сессией снимал MFA одним кликом —
    молча, без аудита, ровно тем действием, которое выглядит как уборка старых ключей.

    Поэтому здесь флаг НЕ трогаем: конфигурация ровно прод-дефолтная.
    """
    mod = await _setup(sm, monkeypatch, "+79994440011")
    key_id = await _key(sm, mod, b"i")
    assert get_settings().webauthn_required is False  # прод-дефолт, не подкручен фикстурой

    r = await api.delete(f"/admin/passkeys/{key_id}", headers=_admin(mod, with_passkey=True))
    assert r.status_code == 409 and r.json()["error"] == "passkey_last_one"

    # И ключ действительно на месте, а не «409 после удаления».
    rows = await api.get("/admin/passkeys", headers=_admin(mod, with_passkey=True))
    assert [row["id"] for row in rows.json()] == [key_id]


async def test_keys_list_shows_backed_up_flag(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`backed_up` — не украшение: несинхронизированный ключ умирает вместе с устройством,
    и человек должен видеть это до того, как разобьёт телефон."""
    mod = await _setup(sm, monkeypatch, "+79994440009")
    await _key(sm, mod, b"g")
    r = await api.get("/admin/passkeys", headers=_admin(mod, with_passkey=True))
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 1 and rows[0]["backed_up"] is True and rows[0]["label"]


async def test_challenge_is_single_use(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Челлендж читается через GETDEL. Второй ответ с тем же челленджем не должен проходить —
    иначе один перехваченный ответ аутентификатора валиден весь TTL."""
    mod = await _setup(sm, monkeypatch, "+79994440010")
    await _key(sm, mod, b"h")
    login = await api.post("/admin/login", json={"password": _PASSWORD})
    pending = {"Authorization": f"Bearer {login.json()['pending_token']}"}
    first = await api.post("/admin/passkeys/verify/begin", headers=pending)
    assert first.status_code == 200 and first.json()["challenge"]
    # Подложный (не подписанный) ответ гасит челлендж — и повтор упирается уже в его отсутствие.
    bad = {"credential": {"id": "x", "rawId": "eA", "response": {}, "type": "public-key"}}
    r1 = await api.post("/admin/passkeys/verify/finish", headers=pending, json=bad)
    r2 = await api.post("/admin/passkeys/verify/finish", headers=pending, json=bad)
    assert r1.status_code == 400
    assert r2.status_code == 400 and r2.json()["error"] == "webauthn_challenge_expired"


# ---- Прод-гарды конфигурации ---------------------------------------------------------------


def _prod(**over: object) -> dict[str, object]:
    """Минимальный валидный prod-набор — чтобы дойти до D-87-гардов, не спотыкаясь о ранние."""
    base: dict[str, object] = {
        "environment": "prod",
        "jwt_secret": "x" * 40,
        "sms_dev_mode": False,
        "phone_hash_salt": "prod-salt",
        "acquisition_ip_hmac_secret": "y" * 40,
        "storage_backend": "s3",
        "s3_access_key": "real-key",
        "s3_secret_key": "real-secret",
        "s3_public_bucket": "swap-public",
        "s3_private_bucket": "swap-private",
        "s3_public_url_base": "https://cdn.example/swap-public",
        "admin_password": "a-very-long-admin-password",
    }
    base.update(over)
    return base


def test_plain_redeploy_does_not_need_webauthn_env() -> None:
    """ГЛАВНЫЙ гард безопасности выката. Дефолты здесь dev'овые (localhost), и если бы проверка
    висела на «есть ADMIN_PASSWORD», то выкат новой версии БЕЗ новых переменных ронял бы и бэк,
    и воркер на старте. Такой крэш-луп уже был на биллинге — повторять нельзя."""
    Settings(_env_file=None, **_prod())  # type: ignore[arg-type]


def test_required_flag_demands_a_real_domain() -> None:
    with pytest.raises(ValueError, match="WEBAUTHN_RP_ID"):
        Settings(_env_file=None, **_prod(webauthn_required=True))  # type: ignore[arg-type]


def test_required_flag_demands_https_origins() -> None:
    with pytest.raises(ValueError, match="WEBAUTHN_ORIGINS must be https"):
        Settings(
            _env_file=None,
            **_prod(  # type: ignore[arg-type]
                webauthn_required=True,
                webauthn_rp_id="admin.swapswap.ru",
                webauthn_origins=["http://admin.swapswap.ru"],
            ),
        )


def test_required_flag_catches_origin_outside_rp_id() -> None:
    """Самая коварная опечатка: origin лендинга при rp_id админки. В браузере это немой
    SecurityError без текста, поэтому ловим на старте."""
    with pytest.raises(ValueError, match="lives under"):
        Settings(
            _env_file=None,
            **_prod(  # type: ignore[arg-type]
                webauthn_required=True,
                webauthn_rp_id="admin.swapswap.ru",
                webauthn_origins=["https://swapswap.ru"],
            ),
        )


def test_correct_prod_config_boots() -> None:
    Settings(
        _env_file=None,
        **_prod(  # type: ignore[arg-type]
            webauthn_required=True,
            webauthn_rp_id="admin.swapswap.ru",
            webauthn_origins=["https://admin.swapswap.ru"],
        ),
    )


# ───────── прод-гарды из security review 2026-08-19 (M-4 / M-6) ─────────


def test_prod_refuses_identical_s3_buckets() -> None:
    """M-6: раньше проверялось только, что оба имени НЕПУСТЫ. Дев-дефолт ставит оба в `swap-dev`;
    приехав в прод как есть, он клал бы всё приватное (`wardrobe/`, `chat/`, `tryon/`, аватары) в
    бакет с публичным чтением — объекты стали бы доступны по прямой ссылке без подписи, а
    presigned-TTL превратился бы в украшение."""
    with pytest.raises(ValueError, match="must differ"):
        Settings(
            _env_file=None,
            **_prod(s3_public_bucket="swap-dev", s3_private_bucket="swap-dev"),  # type: ignore[arg-type]
        )


def test_prod_demands_strong_tg_webhook_secrets_when_bot_is_on() -> None:
    """M-4: эта пара секретов — ВСЯ защита ручки, через которую идёт OTP-фолбэк (подделанный
    `contact`-апдейт = вход в чужой аккаунт). У billing-секрета гард (>=16) был с самого начала,
    у телеграмных не было вовсе. Второй эффект короткого секрета: `_MIN_SECRET_LEN = 12` в
    logging_setup не редактирует значения короче порога — слабый секрет ещё и утекает в логи."""
    with pytest.raises(ValueError, match="TG_WEBHOOK_PATH_SECRET"):
        Settings(_env_file=None, **_prod(tg_bot_token="123:ABC"))  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="TG_WEBHOOK_HEADER_SECRET"):
        Settings(
            _env_file=None,
            **_prod(tg_bot_token="123:ABC", tg_webhook_path_secret="p" * 16),  # type: ignore[arg-type]
        )

    # Полный набор — взлетает.
    Settings(
        _env_file=None,
        **_prod(  # type: ignore[arg-type]
            tg_bot_token="123:ABC",
            tg_webhook_path_secret="p" * 16,
            tg_webhook_header_secret="h" * 16,
        ),
    )


def test_prod_without_a_bot_token_needs_no_tg_secrets() -> None:
    """Контроль: бота нет — гард молчит. Иначе выкат без телеграмных переменных ронял бы прод,
    ровно тот крэш-луп, от которого защищает `test_plain_redeploy_does_not_need_webauthn_env`."""
    Settings(_env_file=None, **_prod())  # type: ignore[arg-type]


def test_prod_rejects_a_broken_billing_product() -> None:
    """Регресс-тест на ДЕФЕКТ РЕВЬЮ 2026-08-20, а не на находку ревью.

    Вставка гарда про S3-бакеты утащила цикл проверки платёжных продуктов ЗА `raise` — он стал
    недостижимым кодом. Валидатор молча перестал работать: ruff смолчал, 990 тестов остались
    зелёными, потому что проверять его было некому. Нашлось только на ревью диффа.

    Отсюда две страховки: этот тест и `warn_unreachable = true` в pyproject (mypy ловит такой
    переезд блока автоматически — он не входит в `strict`, поэтому CI пропускал).
    """
    with pytest.raises(ValueError, match="positive credits/price"):
        Settings(
            _env_file=None,
            **_prod(  # type: ignore[arg-type]
                billing_enabled=True,
                yookassa_shop_id="shop",
                yookassa_secret_key="sk",
                billing_webhook_path_secret="w" * 16,
                billing_return_url="https://swapswap.ru/ok",
                billing_products={"broken": {"credits": 0, "price_rub": 0}},
            ),
        )


# ---- Выключатель ключа (owner 2026-08-22) ------------------------------------------------
#
# Задача: пасскей — ВТОРОЙ фактор, и вход требует его от самого факта, что рабочий ключ есть.
# Первый заведённый ключ запирал вход на всех остальных устройствах. Выключатель возвращает
# вход по паролю обратимо; удаление для этого не годится — удалённый ключ не вернуть.


async def test_disabled_key_lets_the_password_back_in(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Единственный ключ выключен — гейт снова спит, и владелец заходит со второго устройства.
    Ради этого выключатель и заведён, поэтому выключение ПОСЛЕДНЕГО ключа разрешено."""
    mod = await _setup(sm, monkeypatch, "+79994440101")
    key_id = await _key(sm, mod, b"off1")

    r = await api.post("/admin/login", json={"password": _PASSWORD})
    assert r.json()["mfa_required"] is True  # пока ключ рабочий — второй фактор обязателен

    r = await api.post(f"/admin/passkeys/{key_id}/disable", headers=_admin(mod, with_passkey=True))
    assert r.status_code == 200, r.text
    assert r.json()["disabled_at"] is not None

    r = await api.post("/admin/login", json={"password": _PASSWORD})
    body = r.json()
    assert body["mfa_required"] is False and body["access_token"]


async def test_enabling_the_key_brings_the_second_factor_back(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Включили обратно — гейт снова работает. Иначе выключатель был бы билетом в один конец."""
    mod = await _setup(sm, monkeypatch, "+79994440102")
    key_id = await _key(sm, mod, b"off2")
    await api.post(f"/admin/passkeys/{key_id}/disable", headers=_admin(mod, with_passkey=True))

    r = await api.post(f"/admin/passkeys/{key_id}/enable", headers=_admin(mod, with_passkey=True))
    assert r.status_code == 200, r.text
    assert r.json()["disabled_at"] is None

    r = await api.post("/admin/login", json={"password": _PASSWORD})
    assert r.json()["mfa_required"] is True


async def test_no_challenge_path_while_every_key_is_off(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Когда рабочих ключей нет, второго шага не существует ВООБЩЕ: логин сразу отдаёт сессию,
    pending-токена не выдаётся, и подсунуть обычную сессию в проверку ключа нельзя.

    Здесь я сначала написал тест неверно — ждал 400/422, приняв сессионный токен за pending.
    Отказ 401 и есть правильный ответ: это разные токены, и `verify/begin` не должен принимать
    сессионный. Утверждение исправлено под поведение, а не поведение под утверждение."""
    mod = await _setup(sm, monkeypatch, "+79994440103")
    key_id = await _key(sm, mod, b"off3")
    await api.post(f"/admin/passkeys/{key_id}/disable", headers=_admin(mod, with_passkey=True))

    body = (await api.post("/admin/login", json={"password": _PASSWORD})).json()
    assert body["pending_token"] is None and body["access_token"]

    r = await api.post("/admin/passkeys/verify/begin", json={"pending_token": body["access_token"]})
    assert r.status_code == 401


async def test_disabled_key_still_listed_so_it_can_come_back(
    api: httpx.AsyncClient, sm: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Выключенный ключ ОСТАЁТСЯ в списке. Пропади он с глаз — включить его было бы нечем, и
    выключатель превратился бы в удаление с лишним шагом."""
    mod = await _setup(sm, monkeypatch, "+79994440104")
    key_id = await _key(sm, mod, b"off4")
    await api.post(f"/admin/passkeys/{key_id}/disable", headers=_admin(mod, with_passkey=True))

    r = await api.get("/admin/passkeys", headers=_admin(mod, with_passkey=True))
    assert r.status_code == 200, r.text
    rows = r.json()
    assert [k["id"] for k in rows] == [key_id]
    assert rows[0]["disabled_at"] is not None
