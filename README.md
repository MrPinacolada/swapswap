# SWAP

Мобильное приложение для **отдачи ненужных вещей даром** через **свайп-ленту** (механика Tinder) + **экономику баллов**, которая заставляет участников не только брать, но и отдавать.

> **Гео MVP:** Москва, Санкт-Петербург, Казань (гиперлокально, по районам).
> **Главная метрика:** % вещей, нашедших нового хозяина за 72 часа (ликвидность).

## Состав

| Часть              | Стек                                              | Каталог             |
| ------------------ | ------------------------------------------------- | ------------------- |
| Backend API        | Python 3.12 · FastAPI · SQLAlchemy 2.0 · Postgres | `backend/`          |
| Фоновые задачи     | ARQ · Valkey (нейромодерация, пуши, истечение)    | `backend/app/workers/` |
| Мобильное приложение | React Native · Expo · EAS Build (APK)           | `mobile/`           |
| Лендинг            | Vue 3 · Vite (раздача APK)                         | `frontend-landing/` |

## Документация

- **Архитектура и процесс:** [CLAUDE.md](CLAUDE.md)
- **ТЗ продукта:** [SWAP_project_spec.md](SWAP_project_spec.md)
- **Спринты:** [SPRINTS.md](SPRINTS.md)
- **Решения (открытые параметры):** [docs/DECISIONS.md](docs/DECISIONS.md)

## Быстрый старт (dev)

```bash
# 1. Инфра (postgres, valkey, minio)
cp .env.example .env
docker compose -f docker-compose.dev.yml up -d

# 2. Backend
cd backend && cp .env.example .env
uv sync                 # или: pip install -e .
alembic upgrade head
uvicorn app.main:app --reload

# 3. Mobile
cd mobile && pnpm install && pnpm start

# 4. Landing
cd frontend-landing && pnpm install && pnpm dev
```

## Процесс разработки

Этот репозиторий работает по **HARD RULE из [CLAUDE.md](CLAUDE.md)**:
1. Любая новая фича — сначала прогон через профильный `voltagent-biz`-субагент (approve/revise).
2. Код пишется с привлечением `engineering-skills:*`.
3. Дизайн — через плагин `impeccable`.
4. Закрытие спринта — обязательный sign-off `tester` + `security-reviewer`.
