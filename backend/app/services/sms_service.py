"""SMS code auth (D-11: SMS on HOLD). Codes live in Valkey (ephemeral, TTL'd) — never
in the DB, never logged. Dev mode surfaces the code to the client; the real RF gateway
lands behind this same interface later.

Security (senior-security checklist): crypto-random codes (`secrets`), constant-time
compare (`hmac.compare_digest`), rate-limit on request (cooldown + daily cap) and verify
(attempt cap → lockout) to blunt brute force / DoS.
"""

from __future__ import annotations

import hmac
import logging
import re
import secrets
from typing import Any, Literal, Protocol

import httpx
from redis.asyncio import Redis

from app.core.config import Settings
from app.core.errors import AppError

_log = logging.getLogger("swap.sms")

_PHONE_RE = re.compile(r"^\+[1-9]\d{9,14}$")
_DAY_SEC = 86_400
#: Код в привязанный Telegram (волна 6, 4.3): свой кулдаун — константа, не env. Суточный кап
#: общий со звонком (`sms_max_requests_per_day`, security волны 6, M-B).
_TG_RESEND_SEC = 60

#: Слот кода. `login` — вход в приложение (`/auth/verify`); `pay` — оплата на сайте
#: (`/billing/site/session`, волна 6). У каждого свои код, попытки, кулдаун, суточный кап и локаут:
#: сайт не трогает вход (security и tester волны 6). Код оплаты не входит в приложение и не создаёт
#: аккаунт, а запросы кодов на сайте не тратят суточный кап входа и не перезаписывают код из звонка.
SmsSlot = Literal["login", "pay"]
_SLOT_PREFIX: dict[str, str] = {"login": "", "pay": "pay"}
# Сколько тела ответа провайдера пускаем в лог. Было 160 — и обрыв приходился ровно на
# «The 'recipient' field is not …», то есть в логе оставался вопрос без ответа: пять суток
# половина логинов падала на валидации Sigma, а причина не была видна (разбор дампа 2026-08-17).
_ERR_BODY_MAX = 600


def _mask(body: str, phone: str, code: str = "") -> str:
    """Тело ошибки провайдера для лога: номер И КОД вычищены, длина ограничена.

    Маскируем ДО обрезки, а не после: обрезка по сырому телу может прийтись на середину номера
    и оставить в логе его хвост. И вычищаем обе формы записи — Sigma отвечает в своём формате, и
    `+7XXXXXXXXXX` из нашей нормализации в её ответе может выглядеть как `7XXXXXXXXXX`.

    `code` — гейт-прогон 2026-08-30 (MEDIUM). Маскировался только номер, а КОД ВХОДА лежит прямо
    в теле запроса, которое шлюзы штатно возвращают в теле ошибки (`payload.text` у flashcall/
    voice и «Код для входа в SWAP: NNNNNN» у SMS-фолбэка — см. `build_body`). Строка срабатывает
    на ЛЮБОЙ не-200, а логи выдаются наружу админской ручкой `/admin/logs/dump` — то есть внутри
    жизни кода это готовый путь к захвату аккаунта по чужому номеру.

    Пустой `code` не подставляем: `str.replace("", ...)` вставляет замену между каждыми двумя
    символами и превратил бы лог в кашу. Перемаскировать не боимся — код это шесть цифр, и если
    та же шестёрка встретится в id запроса, потеря информативности лога дешевле утечки кода.
    """
    for form in (phone, phone.lstrip("+")):
        body = body.replace(form, "***")
    if code:
        body = body.replace(code, "***")
    return body[:_ERR_BODY_MAX]


def normalize_phone(raw: str) -> str:
    """E.164-ish normalize. RU 8XXXXXXXXXX → +7XXXXXXXXXX. Raises ValueError on garbage
    (callable from a pydantic validator → surfaces as 422)."""
    digits = re.sub(r"[^\d+]", "", raw.strip())
    if digits.startswith("8") and len(digits) == 11:
        digits = "+7" + digits[1:]
    if not digits.startswith("+"):
        digits = "+" + digits
    if not _PHONE_RE.match(digits):
        raise ValueError("Похоже, номер введён неверно.")
    return digits


class SmsProvider(Protocol):
    async def send(self, phone: str, code: str) -> None: ...


class DevSmsProvider:
    """D-11: no real SMS. The code is returned to the client (shown over the input)."""

    async def send(self, phone: str, code: str) -> None:
        return None


class SmsSendFailed(AppError):
    """Отправка не удалась. `maybe_delivered` различает ДВА РАЗНЫХ провала — и это не педантизм,
    а разница между «человек всё-таки услышал код» и «звонка не было».

    · Шлюз ответил не-200 (валидация, отказ) → доставки ТОЧНО не было (`maybe_delivered=False`).
    · Сеть/таймаут до шлюза → запрос мог дойти, звонок мог уйти (`maybe_delivered=True`).

    Зачем: security review 2026-08-19 (H-1) заставил убивать недоставленный код — иначе при
    сбоящем провайдере атакующий получал живой код с полным бюджетом попыток и возвращённым
    суточным капом, то есть неограниченный перебор. Но убивать код ВСЕГДА значит наказывать
    человека, который звонок услышал: он вводит верный код и получает «устарел». Флаг разводит
    эти случаи, см. `request_code`.
    """

    def __init__(self, *, maybe_delivered: bool = False) -> None:
        super().__init__("sms_send_failed", "Не получилось отправить код. Попробуй ещё раз.", 502)
        self.maybe_delivered = maybe_delivered


class SmsUnroutablePhone(AppError):
    """Номер прошёл наш формат, но SMS на него не доедет.

    Заведено после разбора логов 2026-08-18: за сутки семь запросов кода ушли на платный шлюз и
    вернулись оттуда с «The 'recipient' field is not a proper mobile number», а мы отдавали 502.
    Два следствия, оба плохие. Каждый зонд сканера (все семь пришли с двух известных IP, живых
    пользователей за ними нет) стоил нам исходящего вызова платного провайдера. И мониторинг
    показывал «провайдер лежит» там, где провайдер был в полном порядке, а мусор слали мы.

    Это ошибка ввода, а не авария, поэтому 400 и текст про номер, а не «попробуй ещё раз».
    """

    def __init__(self) -> None:
        super().__init__(
            "phone_unroutable",
            "На этот номер код не дойдёт. Проверь его — нужен мобильный российский номер.",
            400,
        )


# Российский мобильный: +7 9XX XXXXXXX. Шлюз у нас РФ-резидент и других не обслуживает, а лента
# гиперлокальна (Москва, Питер, Казань) — иностранный номер всё равно не доведёт человека до
# продукта, зато стоит вызова. Общий `_PHONE_RE` выше СОЗНАТЕЛЬНО остаётся шире: он нормализует
# ввод, а маршрутизируемость — свойство конкретного провайдера, и решаться должна здесь.
_RU_MOBILE_RE = re.compile(r"^\+79\d{9}$")


def is_routable_ru_mobile(phone: str) -> bool:
    return bool(_RU_MOBILE_RE.match(phone))


class SigmaSmsProvider:
    """D-11 (decided): SigmaSMS — голосовой канал primary + SMS-фолбэк ОДНИМ запросом: нативный
    каскад `fallbacks[]` на стороне провайдера (переотправка СМС при `failed` или по таймауту
    без `delivered`). Primary настраивается (SIGMA_PRIMARY_CHANNEL): `otpcall` (type=voice,
    робот диктует код; доставка лучше — flash call режется операторами, боевое ~65%) или
    `flashcall` (код = последние цифры номера звонящего). Код задаём МЫ (`payload.text`),
    поэтому контракт SmsService (генерация + сверка в Valkey) не меняется.

    Data-minimization (# D-11, legal-gate): провайдеру уходит ТОЛЬКО номер + код — ни имени,
    ни user_id. В логи не пишутся ни код, ни номер (тело ошибки маскируется)."""

    def __init__(self, settings: Settings):
        self._s = settings

    def build_body(self, phone: str, code: str) -> dict[str, Any]:
        """Отдельным методом — юнит-тестируется без сети (форма каскада = контракт D-11)."""
        s = self._s
        if s.sigma_primary_channel == "otpcall":
            # OTPcall: sender — системный номер Sigma (фиксирован докой), text — только цифры.
            primary: dict[str, Any] = {
                "type": "voice",
                "payload": {"sender": s.sigma_voice_sender, "text": code},
            }
        else:
            primary = {
                "type": "flashcall",
                "payload": {"sender": s.sigma_sender, "text": code},
            }
        return {
            "recipient": phone,
            **primary,
            "fallbacks": [
                {
                    "type": "sms",
                    "payload": {
                        "sender": s.sigma_sender,
                        "text": f"Код для входа в SWAP: {code}",
                    },
                    "$options": {
                        "onStatus": ["failed"],
                        "onTimeout": {
                            "timeout": s.sigma_fallback_timeout_sec,
                            "except": ["delivered", "seen"],
                        },
                    },
                }
            ],
        }

    async def send(self, phone: str, code: str) -> None:
        if not is_routable_ru_mobile(phone):
            # Отсекаем ДО сетевого вызова: шлюз платный, а ответ на такой номер предсказуем.
            _log.info("sigma send skipped: not a RU mobile")
            raise SmsUnroutablePhone()
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    f"{self._s.sigma_api_url}/sendings",
                    json=self.build_body(phone, code),
                    # Статичный токен из ЛК — сырой, БЕЗ префикса Bearer (контракт Sigma).
                    headers={"Authorization": self._s.sigma_api_token},
                )
        except httpx.HTTPError as exc:
            # Сеть/таймаут: запрос МОГ дойти до шлюза, звонок МОГ уйти. Мы этого не знаем, и
            # исходить надо из того, что человек код услышал (см. SmsSendFailed).
            _log.error("sigma send failed: %s", type(exc).__name__)
            raise SmsSendFailed(maybe_delivered=True) from exc
        if resp.status_code != 200:
            # Шлюз ответил и отказал — звонка не было. Ровно этот случай (валидация номера) держал
            # прод пять дней до 2026-08-17.
            _log.error("sigma send http %s: %s", resp.status_code, _mask(resp.text, phone, code))
            raise SmsSendFailed(maybe_delivered=False)
        # Шлюз ответил 200 — отправка ПРИНЯТА, звонок пошёл. Тело нужно ровно для одной строки в
        # логе, поэтому его разбор не имеет права ломать успешный сценарий.
        #
        # Раньше `resp.json()` стоял голым (ревью правок 2026-08-20): 200 с не-JSON телом поднимал
        # `JSONDecodeError`, а он НЕ `SmsSendFailed` — значит развилка kill/keep в `request_code`
        # не отрабатывала вовсе. Получался худший из исходов сразу: код оставался жить (как при
        # успехе), но кулдаун и суточный кап сгорали (как при отказе), а человек видел 500.
        try:
            data = resp.json()
        except Exception:  # noqa: BLE001 — любой мусор в теле: отправка всё равно принята
            _log.warning("sigma sending accepted, но тело ответа не разобрать")
        else:
            _log.info("sigma sending accepted id=%s status=%s", data.get("id"), data.get("status"))


class SmsRateLimited(AppError):
    def __init__(self, message: str, retry_after: int):
        super().__init__("sms_rate_limited", message, 429)
        self.retry_after = retry_after


class SmsCodeInvalid(AppError):
    def __init__(self) -> None:
        super().__init__("invalid_code", "Неверный код. Попробуй ещё раз.", 400)


class SmsCodeExpired(AppError):
    def __init__(self) -> None:
        super().__init__("code_expired", "Код истёк. Запроси новый.", 400)


class SmsService:
    def __init__(self, redis: Redis, provider: SmsProvider, settings: Settings):
        self._redis = redis
        self._provider = provider
        self._s = settings

    @staticmethod
    def _k(kind: str, phone: str, slot: SmsSlot = "login") -> str:
        return f"sms:{_SLOT_PREFIX[slot]}{kind}:{phone}"

    async def request_code(self, phone: str, *, slot: SmsSlot = "login") -> tuple[str, int]:
        """Issue a code. Returns (code, resend_in_sec). The code is for dev surfacing
        only — the API must NOT expose it outside dev mode. `slot` — вход или оплата на сайте."""
        s = self._s
        # resend cooldown — SET NX EX, so a too-soon resend is rejected
        cd_key = self._k("cd", phone, slot)
        if not await self._redis.set(cd_key, "1", ex=s.sms_resend_cooldown_sec, nx=True):
            raise SmsRateLimited("Слишком часто. Подожди немного.", await self._ttl(cd_key))

        # daily cap. QS-L16 (B-65): establish the bucket WITH its TTL atomically (SET NX EX) before
        # counting — the old INCR-then-EXPIRE left a crash window that could strand the key with no
        # TTL, permanently capping that number. SET NX only creates on first use; INCR then counts.
        req_key = self._k("req", phone, slot)
        await self._redis.set(req_key, 0, ex=_DAY_SEC, nx=True)
        count = await self._redis.incr(req_key)
        if count > s.sms_max_requests_per_day:
            raise SmsRateLimited("Слишком много запросов за сутки.", await self._ttl(req_key))

        # Guideline 2.1 (App Review): демо-аккаунт ревьюера. Для ОДНОГО настроенного номера код
        # фиксированный и никуда не отправляется (у ревьюера нет РФ-номера, звонок не дойдёт).
        # Рейт-лимиты, TTL, кап попыток и лок-аут — общие; оба env пусты = выключено (дефолт).
        # Код не утекает: dev_code в ответе отдаётся только при sms_dev_mode (в prod off).
        demo = bool(s.demo_login_phone and s.demo_login_code and phone == s.demo_login_phone)
        if demo:
            code = s.demo_login_code
        else:
            code = f"{secrets.randbelow(10**s.sms_code_length):0{s.sms_code_length}d}"
        if demo:
            await self._store_code(phone, code, slot)
            return code, s.sms_resend_cooldown_sec
        # Security review 2026-09-30 (остаток H-1): код пишется в Valkey только ПОСЛЕ ответа
        # шлюза. Раньше он записывался до вызова провайдера вместе со сбросом счётчика попыток —
        # и жил всё время, пока запрос к шлюзу в полёте. При явном отказе кулдаун и кап
        # откатываются (ниже), так что цикл «/request-code + догадки в /verify, пока Sigma
        # отвечает» ограничивался только пер-IP окном. Теперь в этом окне проверять нечего:
        # прежний код и метка гасятся сразу, новый появляется, когда шлюз его принял.
        await self._redis.delete(self._k("code", phone, slot), self._k("pending", phone, slot))
        try:
            await self._provider.send(phone, code)
        except SmsUnroutablePhone:
            # Номер не маршрутизируется: провайдера даже не звали (`SigmaSmsProvider.send`
            # отсекает не-РФ-мобильный до сетевого вызова). Доставки заведомо не было, код не
            # записан — угадывать нечего (дыра H-1, заходящая через 400, закрыта по построению).
            #
            # Кулдаун и суточный кап оставляем НАМЕРЕННО, это не забытый откат (аудит
            # прод-логов 2026-09-01, 25 срабатываний за две недели). Оба ключа пофоновые:
            # человек, промахнувшийся форматом, набирает исправленный номер — а это ДРУГОЙ
            # `sms:cd:{phone}` / `sms:req:{phone}`, его собственные кулдаун и кап нетронуты.
            # Перебор же по одному и тому же недоставляемому номеру этими счётчиками как раз
            # и должен тормозиться: все прод-срабатывания пришли со сканерских IP, и откат
            # превратил бы 400 в ручку без лимитов вовсе.
            #
            # Отличие от `SmsSendFailed` ниже: там сломались МЫ (или шлюз), и держать
            # человека в кулдауне за нашу поломку нельзя — разбор 2026-08-17. Здесь ошибка
            # во вводе, и цену за неё платит тот же номер, который её сделал.
            #
            # Ветка стоит первой: сегодня оба класса — прямые наследники `AppError`
            # (сиблинги), порядок ничего не решает; если кто-то сведёт их в иерархию, узкий
            # должен остаться выше, иначе `SmsSendFailed` перехватит и откатит счётчики.
            raise
        except SmsSendFailed as exc:
            # Кулдаун и суточный кап взведены ВЫШЕ, до отправки — иначе гонка двух запросов
            # прошла бы оба. Дальше — РАЗВИЛКА по тому, мог ли человек услышать код.
            #
            # Шлюз ОТВЕТИЛ И ОТКАЗАЛ (валидация номера и т.п.) — звонка не было:
            #   · кода нет и не будет (H-1, security review 2026-08-19: живой код с полным
            #     бюджетом попыток обесценивал пер-IP окно);
            #   · кулдаун и кап откатываем — держать их взведёнными значит наказывать человека
            #     за нашу поломку: в проде это выглядело как 502, а следом очередь 429 на его
            #     повторные нажатия (разбор 2026-08-17 — двое так и не вошли за три дня).
            #
            # СЕТЬ/ТАЙМАУТ до шлюза — доставка под вопросом, звонок мог уйти:
            #   · код ЗАПИСЫВАЕМ. Иначе человек, который код услышал, вводит верный и получает
            #     «устарел» — поломка на ровном месте (ревью деплоя 2026-08-20);
            #   · но кап НЕ откатываем: живой код + возвращённый кап это и есть неограниченный
            #     цикл из H-1. Без отката бюджет остаётся тем, каким задуман — 3 кода в сутки,
            #     то есть 15 догадок, а не бесконечность.
            # Кулдаун снимаем в обоих случаях: он про «дать нажать ещё раз», а не про abuse
            # (тот держится капом), и его сохранение — ровно жалоба 2026-08-17.
            await self._redis.delete(cd_key)
            if exc.maybe_delivered:
                await self._store_code(phone, code, slot)
            else:
                # Кода нет, но СЕССИЯ у человека есть: он запросил код, и не дошёл он по нашей
                # вине. Метка открывает Telegram-фолбэк (D-73), который иначе требует живого
                # кода и именно в этом случае, ради которого строился, отвечал
                # `no_active_code_session` (сверка спеки 2026-09-30). Сама метка кодом НЕ
                # является и `verify_code` её не читает: код выпустит только бот и только
                # после сверки контакта (`code_for_verified_telegram`), так что окно перебора
                # H-1 не открывается — проверить нечего, пока номер не подтвердил Telegram.
                # Только вход: Telegram-фолбэк D-73 выпускает код входа, оплате метка не нужна.
                if slot == "login":
                    await self._redis.set(self._k("pending", phone), "1", ex=s.sms_code_ttl_sec)
                # Только если ключ жив: между INCR и этим откатом могли истечь сутки, и DECR
                # создал бы счётчик со значением −1 и без TTL.
                if await self._redis.exists(req_key):
                    await self._redis.decr(req_key)
            raise
        await self._store_code(phone, code, slot)
        return code, s.sms_resend_cooldown_sec

    async def issue_code_for_bot(self, phone: str) -> tuple[str | None, int]:
        """Код оплаты на сайте для привязанного Telegram (волна 6, `24-wave6-spec.md` 4.3): (код,
        `resend_in`). Слот `pay`: тот же, что у кода оплаты звонком, — общий суточный кап и
        локаут на оба канала (security волны 6, M-B: свой кап у Telegram поднимал бюджет перебора с
        15 до 40 в сутки). Свой кулдаун (60 с): звонок после Telegram не ждёт.

        Код пишется ВСЕГДА, есть у номера бот или нет; доставляет вызывающий, в фоне после ответа.
        Иначе номер выдавал бы себя (решение владельца 4.8, tester волны 6, F5): без кода неверная
        догадка отвечала `code_expired`, с кодом — `invalid_code`, а локаут наступал только у
        номеров с ботом; и по времени ответа, ушло ли сообщение в Telegram (security L-1). Код,
        который никуда не ушёл, перебору не проще доставленного: его тоже никто не видит, бюджет —
        кап × попытки. И это слот оплаты: угаданный код даёт только токен оплаты существующего
        аккаунта, не вход и не новый аккаунт.
        """
        cd_key = self._k("cdtg", phone, "pay")
        if not await self._redis.set(cd_key, "1", ex=_TG_RESEND_SEC, nx=True):
            raise SmsRateLimited("Слишком часто. Подожди немного.", await self._ttl(cd_key))
        s = self._s
        req_key = self._k("req", phone, "pay")
        await self._redis.set(req_key, 0, ex=_DAY_SEC, nx=True)
        if int(await self._redis.incr(req_key)) > s.sms_max_requests_per_day:
            raise SmsRateLimited("Слишком много запросов за сутки.", await self._ttl(req_key))
        if await self._redis.exists(self._k("lock", phone, "pay")):
            return None, _TG_RESEND_SEC  # под локаутом свежий код обнулил бы смысл блокировки
        code = f"{secrets.randbelow(10**s.sms_code_length):0{s.sms_code_length}d}"
        await self._store_code(phone, code, "pay")
        return code, _TG_RESEND_SEC

    async def _store_code(self, phone: str, code: str, slot: SmsSlot = "login") -> None:
        """Живой код + свежий бюджет попыток. Вытесняет метку «сессия без кода»: код есть.

        Одной транзакцией MULTI/EXEC (волна 1 SWAP 2.0, §1.4): раньше код писался ДО сброса
        счётчика, и запросы, успевшие в этот зазор, списывали попытку со старого счётчика, а
        сравнивали уже новый код — до 10 сравнений на свежий код на стенде `h1_reissue_probe.py`.
        """
        async with self._redis.pipeline(transaction=True) as tx:
            tx.delete(self._k("att", phone, slot), self._k("pending", phone, slot))
            tx.set(self._k("code", phone, slot), code, ex=self._s.sms_code_ttl_sec)
            await tx.execute()

    async def verify_code(self, phone: str, code: str, *, slot: SmsSlot = "login") -> None:
        """Raise on lockout / expiry / mismatch. Success burns the code + counters."""
        s = self._s
        lock_key = self._k("lock", phone, slot)
        if await self._redis.exists(lock_key):
            wait = await self._ttl(lock_key)
            raise SmsRateLimited("Слишком много попыток. Попробуй позже.", wait)

        # Security review 2026-10-19 (H-1, доработка по подписи волны 0 и её повторной проверке).
        # Каждое сравнение стоит после СОБСТВЕННОГО атомарного INCR монотонного счётчика и
        # сравнивает код, прочитанный ПОСЛЕ этого INCR: сравнить код успевают не больше
        # `sms_max_verify_attempts` запросов, в каком бы порядке их ни обслужили. Счётчик на
        # замке не стирается; сбрасывается только новым кодом (`_store_code`) или успешным входом.
        #
        # Волна 1 SWAP 2.0 (§1.4): без `DECR`. Раньше попытку без живого кода возвращали
        # декрементом, и если между INCR и DECR новый код успевал сбросить счётчик, тот уходил в
        # −1 — до 7–9 сравнений на свежий код (стенд `h1_reissue_probe.py`). Теперь сначала
        # проверяем, что код вообще есть: без кода попытка не тратится, потому что её и не
        # списывали, и возвращать нечего.
        code_key = self._k("code", phone, slot)
        if not await self._redis.exists(code_key):
            raise SmsCodeExpired()
        att_key = self._k("att", phone, slot)
        # INCR и чтение кода — одной транзакцией (security 19.10 L-3): перевыпуск кода между ними
        # сравнил бы попытки старой серии с новым кодом.
        pipe = self._redis.pipeline(transaction=True)
        pipe.incr(att_key)
        pipe.expire(att_key, s.sms_code_ttl_sec)
        pipe.get(code_key)
        attempts, _expired, stored = await pipe.execute()
        attempts = int(attempts)
        if attempts > s.sms_max_verify_attempts:
            await self._redis.set(lock_key, "1", ex=s.sms_lockout_sec)
            await self._redis.delete(code_key, self._k("pending", phone, slot))
            raise SmsRateLimited("Слишком много попыток. Попробуй позже.", s.sms_lockout_sec)

        if stored is None:
            # Код истёк между проверкой и чтением. Попытка уже списана, и это честно: возврат
            # декрементом и был той дырой, которую закрываем.
            raise SmsCodeExpired()

        if not hmac.compare_digest(str(stored), code):
            if attempts >= s.sms_max_verify_attempts:
                await self._redis.set(lock_key, "1", ex=s.sms_lockout_sec)
                await self._redis.delete(code_key, self._k("pending", phone, slot))
            raise SmsCodeInvalid()

        await self._redis.delete(
            code_key,
            att_key,
            self._k("cd", phone, slot),
            self._k("pending", phone, slot),
        )

    async def _ttl(self, key: str) -> int:
        ttl = await self._redis.ttl(key)
        return max(int(ttl), 1)


async def code_for_verified_telegram(redis: Redis, s: Settings, phone: str) -> str | None:
    """Код для доставки в Telegram (D-73) — зовётся ТОЛЬКО после сверки контакта ботом.

    Живой код есть → его и отдаём, не перевыпуская (прежнее поведение: попытки и локаут не
    трогаем). Кода нет, но есть метка `sms:pending` (шлюз явно отказал, `request_code`) → бот
    выпускает новый код. Это безопасно ровно потому, что вызывающий уже доказал владение номером
    через Telegram: без подтверждённого контакта метка ничего не даёт, а перебирать через
    `/auth/verify` нечего. Метка сжигается атомарно — одна метка, один выпуск; следующий нужен
    новый запрос кода.

    Под локаутом (перебор уже случился) не выпускаем ничего: `verify_code` всё равно откажет, а
    свежий код обнулил бы смысл блокировки. None → бот отвечает «код истёк, запроси новый».
    """
    code_key = SmsService._k("code", phone)
    code = await redis.get(code_key)
    if code is not None:
        return str(code)
    if await redis.exists(SmsService._k("lock", phone)):
        return None
    if not await redis.getdel(SmsService._k("pending", phone)):
        return None
    fresh = f"{secrets.randbelow(10**s.sms_code_length):0{s.sms_code_length}d}"
    # Новый код — свежий бюджет попыток, как в `_store_code`. Безопасно: вызывающий уже доказал
    # владение номером через Telegram. Без сброса попытки по прошлому коду съели бы бюджет этого.
    async with redis.pipeline(transaction=True) as tx:
        tx.delete(SmsService._k("att", phone))
        tx.set(code_key, fresh, ex=s.sms_code_ttl_sec, nx=True)
        _, stored = await tx.execute()
    if not stored:
        # Гонка с параллельным /request-code: он успел завести свой код — отдаём его.
        raced = await redis.get(code_key)
        return str(raced) if raced is not None else None
    return fresh
