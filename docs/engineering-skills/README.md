# engineering-skills → SWAP mapping

> **Сверено с кодом 2026-09-29.** Частично устарело, исправлено: названия и скиллы спринтов 4–8 были
> из допивотного плана (Interest, giver chooses, push в S7), теперь сверены с [SPRINTS.md](../../SPRINTS.md);
> добавлены `frontend-admin`, спринты 9–13 и еженедельный прогон (HARD RULE #5).
>
> Технический пласт глубины (HARD RULE #2 в [CLAUDE.md](../../CLAUDE.md)). Не gate'ы, но **обязательны** при написании/ревью кода соответствующего слоя. Маппинг скиллов на слои и на per-sprint roadmap ([SPRINTS.md](../../SPRINTS.md)).

## По слою

| Слой / задача                                          | Skill                                                               |
| ------------------------------------------------------ | ------------------------------------------------------------------- |
| Backend (FastAPI, SQLAlchemy async, очереди, WS)       | `engineering-skills:senior-backend`                                 |
| Mobile (RN+Expo) / Vue-лендинг / Vue-CRM `frontend-admin` | `engineering-skills:senior-frontend` + skill `mobile-design` (для мобилки) |
| Архитектура, выбор БД, ADR, масштабирование            | `engineering-skills:senior-architect`                               |
| Тесты (unit / integration / E2E)                       | `engineering-skills:senior-qa` / `:tdd-guide`                       |
| Code review перед merge                                | `engineering-skills:code-reviewer` + `:adversarial-reviewer`        |
| Security review, threat model, auth/crypto/secrets     | `engineering-skills:senior-security` / `:senior-secops`             |
| Нейромодуль (CV-классификация вещи по фото)            | `engineering-skills:senior-computer-vision` / `:senior-ml-engineer` |
| Промпт-инжиниринг для нейромодерации (если LLM-vision)  | `engineering-skills:senior-prompt-engineer`                         |
| DevOps / CI / Docker / EAS Build / OTA                 | `engineering-skills:senior-devops`                                  |
| Данные / аналитика ликвидности / метрики воронки       | `engineering-skills:senior-data-engineer` / `:senior-data-scientist`|

Дизайн — отдельный HARD RULE #3 (плагин `impeccable` + `mobile-design`), не из этого списка.

## Per-sprint (из roadmap)

| Sprint | Скиллы                                                                                         |
| ------ | ---------------------------------------------------------------------------------------------- |
| 1 — Foundation: auth + points core + CI            | `senior-backend` · `tdd-guide` · `senior-devops` · `senior-security` |
| 2 — Items + moderation stub + S3 + feed            | `senior-backend` · `senior-frontend` · `mobile-design` · `senior-security` |
| 3 — Swipe → Interest → HOLD (Interest снесён пивотом D-18 в S4) | `senior-backend` · `senior-frontend` · `tdd-guide` · `senior-security` |
| 4 — Favorites + Request/Accept-gate → Deal (пивот) | `senior-backend` · `senior-frontend` · `senior-qa` · `adversarial-reviewer` · `senior-security` · `mobile-design` · `impeccable` |
| 5 — Двухфазное подтверждение + спор + рейтинги + чат | `senior-backend` · `tdd-guide` · `senior-frontend` · `mobile-design` · `impeccable` · `senior-security` · `code-reviewer` |
| 6 — Deal-timeout воркеры + cancellation + гигиена  | `senior-backend` · `tdd-guide` · `senior-security` · `senior-devops` |
| 7 — Real neuro-moderation + legal docs (без push)  | `senior-ml-engineer` · `senior-computer-vision` · `senior-backend` · `senior-security` |
| 8 — Analytics funnel + seed + EAS/OTA + push       | `senior-data-scientist` · `senior-devops` · `senior-frontend` · `senior-security` |
| 9–13 — post-MVP (delight, анонсы + CRM, алгоритм ленты, гардероб, Shop) | своего списка в SPRINTS.md нет — скиллы по слою из таблицы выше |

## Закрытие спринта

Каждый спринт закрывается через `tester` + `security-reviewer` sign-off (HARD RULE #1). Оба обязаны использовать `engineering-skills:senior-qa` и `engineering-skills:senior-security` соответственно на sprint-diff'е. Кроме того, раз в неделю тот же прогон идёт по всему коду без повода (HARD RULE #5).
