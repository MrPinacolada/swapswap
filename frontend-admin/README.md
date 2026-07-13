# SWAP · Admin CRM (`frontend-admin`)

Внутренняя панель модерации (D-49). Vue 3 + Vite + TS. Независимый проект (как `frontend-landing`),
общается с бэком только по HTTP. Три задачи: **публикация офлайн-эвентов**, **модерация вещей**,
**разбор споров по сделкам**.

## Запуск (dev)

```bash
npm install
npm run dev          # http://localhost:5174
```

Нужен запущенный бэкенд (по умолчанию `http://localhost:8000`; переопределяется `VITE_API_BASE`).

## Авторизация (shared password, D-49)

Панель входит по **общему паролю** → бэк минтит модераторский JWT (12 ч) для `ADMIN_USER_ID`.
Все `/admin/*` остаются под `is_moderator` на сервере — это удобная сессия, не источник прав.

Бэкенд нужно поднять с env:

```bash
ADMIN_PASSWORD=<длинный-секрет>      # ≥16 символов в prod (иначе панель отключена)
ADMIN_USER_ID=<id пользователя с is_moderator=true>
```

⚠️ Трейд-офф (owner-choice): один общий пароль → **нет пер-модераторного аудита** (все действия
пишутся на `ADMIN_USER_ID`). Апгрейд на телефон+SMS — когда понадобится «кто что сделал».

## Сборка

```bash
npm run build        # vue-tsc --noEmit && vite build → dist/
npm run typecheck
```

## Что где

- `src/api/` — клиент (bearer + `{error,message}`-конверт) + модули events/moderation/deals.
- `src/stores/` — `auth` (токен в localStorage), `toast`.
- `src/pages/` — Login · Events (+ форма) · Moderation · Deals (+ детали спора с чатом).
- `src/styles/tokens.css` — зеркало `frontend-landing` токенов (держать в синхроне в одном PR).

Локация эвента — **ручной ввод lat/lon** (скопировать из Яндекс.Карт). Обложка — multipart-загрузка
через готовый `POST /admin/events` (EXIF-strip на бэке).
