# SWAP landing — multi-stage build. NB: Vercel ignores this Dockerfile (it builds Vite natively
# via vercel.json). This image is for container/Compose deploys (Timeweb, per architecture).

# ── build ──────────────────────────────────────────────────────────────────
FROM node:22-alpine AS build
WORKDIR /app
RUN npm install -g pnpm@9
# install deps first (cached layer) — needs the lockfile
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
# build the static SPA (runs vue-tsc --noEmit && vite build → /app/dist)
COPY . .
# Vite INLINES VITE_* into the bundle at BUILD time — set them now (Coolify: mark each as a
# "Build Variable"). VITE_API_BASE defaults to the code fallback so an unset var can't collapse it
# to "" (the app uses `?? 'http://localhost:8000'`, which does NOT catch empty string). The APK_*
# vars use `|| fallback` in code, so an empty value degrades cleanly.
ARG VITE_API_BASE=http://localhost:8000
ARG VITE_APK_URL
ARG VITE_APK_VERSION
ARG VITE_APK_BUILD_DATE
ARG VITE_APK_SHA256
# Сторовые ссылки: пустое значение = «Скоро в …» (QS-L25). Без этих ARG/ENV переменная из
# Coolify не доезжала до `vite build` — кнопка App Store не могла загореться.
ARG VITE_GOOGLE_PLAY_URL
ARG VITE_APP_STORE_URL
ARG VITE_RUSTORE_URL
# Клиентский ключ Яндекс SmartCaptcha на форме заявки. Публичный (виден на странице), но
# ИНЛАЙНИТСЯ В БАНДЛ на сборке: ротация ключа = пересборка образа, рестарта мало. Пусто —
# виджета нет, форма работает без него (сервер про этот путь знает и режет квоту жёстче).
ARG VITE_SMARTCAPTCHA_CLIENT_KEY
ENV VITE_API_BASE=${VITE_API_BASE} \
    VITE_APK_URL=${VITE_APK_URL} \
    VITE_APK_VERSION=${VITE_APK_VERSION} \
    VITE_APK_BUILD_DATE=${VITE_APK_BUILD_DATE} \
    VITE_APK_SHA256=${VITE_APK_SHA256} \
    VITE_GOOGLE_PLAY_URL=${VITE_GOOGLE_PLAY_URL} \
    VITE_APP_STORE_URL=${VITE_APP_STORE_URL} \
    VITE_RUSTORE_URL=${VITE_RUSTORE_URL} \
    VITE_SMARTCAPTCHA_CLIENT_KEY=${VITE_SMARTCAPTCHA_CLIENT_KEY}
RUN pnpm build

# ── runtime: static files via nginx ────────────────────────────────────────
FROM nginx:1.27-alpine AS runtime
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
# IPv4-explicit: our default.conf is `listen 80;` (v4 only — the image's ipv6 script skips injecting
# `listen [::]:80` when the conf differs), so `localhost` resolving to ::1 would fail the check.
HEALTHCHECK --interval=30s --timeout=3s CMD wget -q -O /dev/null http://127.0.0.1:80/ || exit 1
CMD ["nginx", "-g", "daemon off;"]
