# engineering-skills → SWAP mapping

> Технический пласт глубины (HARD RULE #2 в [CLAUDE.md](../../CLAUDE.md)). Не gate'ы, но **обязательны** при написании/ревью кода соответствующего слоя. Маппинг скиллов на слои и на per-sprint roadmap ([SPRINTS.md](../../SPRINTS.md)).

## По слою

| Слой / задача                                          | Skill                                                               |
| ------------------------------------------------------ | ------------------------------------------------------------------- |
| Backend (FastAPI, SQLAlchemy async, очереди, WS)       | `engineering-skills:senior-backend`                                 |
| Mobile (RN+Expo) / Vue-лендинг                         | `engineering-skills:senior-frontend` + skill `mobile-design`        |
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
| 3 — Swipe → Interest → HOLD                        | `senior-backend` · `senior-frontend` · `tdd-guide` · `senior-security` |
| 4 — Giver chooses → Deal → mass-release            | `senior-backend` · `adversarial-reviewer` · `senior-frontend` · `senior-security` |
| 5 — Deal chat + confirm settlement + ratings       | `senior-backend` · `tdd-guide` · `senior-frontend` · `senior-security` |
| 6 — Expiry workers + cancellation + hygiene        | `senior-backend` · `tdd-guide` · `senior-security` |
| 7 — Real neuro-moderation + legal + push           | `senior-ml-engineer` · `senior-computer-vision` · `senior-backend` · `senior-security` |
| 8 — Analytics funnel + seed + EAS/OTA              | `senior-data-scientist` · `senior-devops` · `senior-frontend` · `senior-security` |

## Закрытие спринта

Каждый спринт закрывается через `tester` + `security-reviewer` sign-off (HARD RULE #1). Оба обязаны использовать `engineering-skills:senior-qa` и `engineering-skills:senior-security` соответственно на sprint-diff'е.
