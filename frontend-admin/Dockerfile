# SWAP admin CRM — multi-stage build → static files via nginx (container/Compose deploy).

# ── build ──────────────────────────────────────────────────────────────────
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Vite INLINES VITE_* into the static bundle at BUILD time — they must be present now, not at
# container runtime. In Coolify mark this as a "Build Variable" (Available at buildtime). The
# default mirrors the code fallback so an unset var can't collapse BASE to "" (which the app's
# `?? 'http://localhost:8000'` would NOT catch → broken same-origin fetch).
ARG VITE_API_BASE=http://localhost:8000
ENV VITE_API_BASE=${VITE_API_BASE}
RUN npm run build

# ── runtime: static SPA via nginx ───────────────────────────────────────────
FROM nginx:1.27-alpine AS runtime
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=3s CMD wget -qO- http://localhost/ >/dev/null 2>&1 || exit 1
CMD ["nginx", "-g", "daemon off;"]
