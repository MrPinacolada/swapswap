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
RUN pnpm build

# ── runtime: static files via nginx ────────────────────────────────────────
FROM nginx:1.27-alpine AS runtime
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=3s CMD wget -qO- http://localhost/ >/dev/null 2>&1 || exit 1
CMD ["nginx", "-g", "daemon off;"]
