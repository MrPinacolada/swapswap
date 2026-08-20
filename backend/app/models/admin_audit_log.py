"""AdminAuditLog (D-113) — кто из модераторов что сделал.

Мотив (security review 2026-08-19, M-3): журнала не существовало вовсе. Привилегированные
действия — коррекция баланса, бан, takedown, снос посевного аккаунта — оседали только в обычном
логе приложения, который Loki старит за 30 дней и который выдаётся наружу ручкой
`GET /admin/logs/dump`. При этом вход в CRM идёт по ОБЩЕМУ паролю (D-49): если операторов станет
двое, различить их сегодня нечем в принципе.

Append-only. Строки не редактируются и не удаляются по обращению — их уносит только ретеншн по
сроку (`admin_audit_retention_days`, 3 года = срок исковой давности ст. 196 ГК РФ).

**НЕ чистится при удалении аккаунта затронутого пользователя** — гейт legal-advisor 2026-08-20.
Основание обработки у журнала своё (ст. 6 ч. 1 п. 7, законный интерес оператора) и не совпадает с
основанием обработки профиля; запись о бане — это в первую очередь запись о РЕШЕНИИ ОПЕРАТОРА, а
не о пользователе. Ретроактивная зачистка противоречила бы самой цели журнала: учёт решений обязан
переживать попытку субъекта «замести следы». Деанонимизация происходит сама собой — `target_id`
ссылается на внутренний `User.id`, а `pseudonymize_phones` (D-32) через 30 дней превращает телефон
в `pseudo:<hmac>` и обнуляет имя/город/координаты, так что восстановить личность по этому id уже
нельзя.
"""

from __future__ import annotations

from sqlalchemy import BigInteger, Enum, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin
from app.models.enums import AdminAuditAction

# Лимит на свободный текст основания. Не стилистика: без потолка модератор скопирует в `reason`
# кусок переписки или телефон — и это создаст ВТОРУЮ копию тех же ПД с горизонтом 3 года, поверх
# уже принятых окон (чат 90 дней, фото чата 30). Ссылаться следует на `deal_id`/`message_id`.
REASON_MAX_LEN = 500


class AdminAuditLog(Base, IdCreatedMixin):
    __tablename__ = "admin_audit_log"

    # SET NULL, не CASCADE: удаление учётки модератора не имеет права стереть историю его решений
    # — иначе журнал самоуничтожается ровно в том случае, ради которого заводился.
    moderator_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    # IP модератора — то единственное, что различает операторов при общем пароле (D-49). ПД
    # внутреннего, известного оператору лица, не анонимного пользователя.
    moderator_ip: Mapped[str | None] = mapped_column(String(45))  # хватает на IPv6
    action: Mapped[AdminAuditAction] = mapped_column(
        Enum(AdminAuditAction, name="admin_audit_action"), nullable=False
    )
    # Namespaced-ссылка вместо трёх nullable-FK: `user` / `item` / `deal` / `notify_target`.
    # FK намеренно НЕТ — строка обязана пережить удаление своей цели (снесённый посевной аккаунт,
    # удалённая вещь), иначе журнал теряет ровно самые интересные записи.
    target_type: Mapped[str | None] = mapped_column(String(32))
    target_id: Mapped[int | None] = mapped_column(BigInteger)
    reason: Mapped[str | None] = mapped_column(Text)
    # Денежные действия: дельта И баланс до/после. Дельта без контекста не даёт проверить, что не
    # было двойного списания; баланс всё равно выводится из append-only журнала кредитов, так что
    # это денормализованная копия для быстрого разбора, а не новые ПД.
    amount: Mapped[int | None] = mapped_column(BigInteger)
    balance_before: Mapped[int | None] = mapped_column(BigInteger)
    balance_after: Mapped[int | None] = mapped_column(BigInteger)

    __table_args__ = (
        # Основной сценарий чтения — «что делали с этим объектом» и «что делал этот модератор».
        Index("ix_audit_target", "target_type", "target_id", "created_at"),
        Index("ix_audit_created", "created_at"),
    )
