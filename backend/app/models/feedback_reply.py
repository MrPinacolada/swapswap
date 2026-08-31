"""FeedbackReply — ответ команды на обращение «Написать нам» (D-128).

Односторонний канал: пишет только модератор из CRM, юзер читает. Ответов на одно обращение
может быть несколько (уточнение, потом решение), поэтому это таблица, а не колонка на Feedback.

Два внешних ключа с РАЗНЫМИ политиками, и это не небрежность:

- `feedback_id` → CASCADE: плановая чистка `workers/retention.purge_feedback` физически удаляет
  строку обращения через `feedback_retention_days` после DONE. Без каскада ответы пережили бы
  своё обращение и остались сиротами — свободным текстом модератора про человека, который в
  журнале уже не значится. Каскад делает ретеншн одним действием, а не двумя, о втором из
  которых легко забыть (на этом классе проект уже ловил HIGH).
- `author_id` → SET NULL: это аудит «кто ответил», как `UserReport.resolved_by`. Модератор — это
  тоже юзер, и его удаление не должно уносить переписку с третьим лицом; в CRM такой ответ
  показывается с автором «—».

Наружу (в мобилку) `author_id` НЕ отдаётся никогда: см. D-128 и схему `FeedbackReplyOut`.
"""

from __future__ import annotations

from sqlalchemy import BigInteger, ForeignKey, Index, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdCreatedMixin


class FeedbackReply(Base, IdCreatedMixin):
    __tablename__ = "feedback_replies"

    feedback_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("feedback.id", ondelete="CASCADE"), nullable=False
    )
    author_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    # ≤2000 на кромке API, тримленный непустой — тот же лимит и тот же валидатор, что у
    # `FeedbackCreateIn.text` (schemas/feedback._trimmed_non_blank).
    text: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        # Чтение ветки обращения по возрастанию id — как `ix_chat_deal_id (deal_id, id)`.
        # Отдельный индекс по одному `feedback_id` не нужен: этот его префиксом покрывает.
        Index("ix_feedback_reply_feedback_id", "feedback_id", "id"),
    )
