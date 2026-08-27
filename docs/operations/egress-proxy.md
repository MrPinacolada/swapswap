# Egress-прокси на KZ-VDS — исходящие вызовы к зарубежью (D-05/D-37)

> Проблема: с РФ-хостинга (Timeweb) `api.anthropic.com` и `api.fashn.ai` напрямую не всегда
> доступны (гранична фильтрация). Нужно, чтобы **backend/worker ходили за модерацией и try-on
> через казахский VDS**, а результат возвращался тем же путём.
>
> С 27.08 тем же туннелем ходит и **`api.telegram.org`** (B-73): с РФ-хоста он отвечал через раз —
> 28 таймаутов за неделю в `/health/deep`, — и однажды из-за этого не доехала просьба оплатить
> примерки. Бот после D-55 это касса и коды входа, а не служебный канал.
>
> Решение: KZ-VDS = **locked CONNECT forward-proxy** (squid). Backend шлёт `CONNECT
> api.anthropic.com:443`, бокс открывает сырой TCP-туннель к реальному провайдеру. **TLS сквозной**
> (backend↔провайдер) — бокс НЕ расшифровывает, значит **не видит ни API-ключ, ни фото**. Тот же
> httpx-клиент туннелирует и динамический output-URL fashn (картинку примерки).

## Почему CONNECT-proxy, а не «endpoint на прокси»

| Вариант | Ключ/фото видит бокс? | Динамический output-URL fashn |
|---|---|---|
| **CONNECT forward-proxy (этот док)** | нет (TLS E2E) ✅ | покрыт (весь трафик клиента) ✅ |
| TLS-terminating reverse-proxy | **да** (расшифровка) ❌ | нужно отдельно проксировать |
| SNI-passthrough + DNS-override (koych-стиль) | нет ✅ | НЕ покрыт (только хардкод-хосты) ⚠️ |

koych `config/foreign-edge` — это **входящий** L4-passthrough (иностранец→KZ→RF-origin). Здесь
направление обратное (RF→KZ→провайдер) и хостов два с динамикой → CONNECT-proxy чище.

## Безопасность (см. также обсуждение DDoS)

- **Не open-proxy:** два замка в `config/egress-proxy/squid.conf` — `src` только backend, `dst` только
  allowlist провайдеров, только `CONNECT :443`. Чужой не зарелеит спам/атаку через твой IP.
- **Allowlist — это то, обо что молча упираются новые интеграции.** Сейчас в нём `api.anthropic.com`,
  `.fashn.ai`, `api.telegram.org`. Хост не в списке → squid отвечает `403` на CONNECT, у клиента это
  `ProxyError`, и в логах видно только имя исключения. Ровно так 27.08 умерла погода, которую по
  ошибке пустили через туннель (она из РФ открывается напрямую — `WEATHER_VIA_PROXY=0`, это дефолт).
  **Заводишь нового зарубежного провайдера — сначала строка здесь, потом код.**
- **Leg backend↔KZ:** подними **WireGuard** между backend и VDS и слушай squid ТОЛЬКО на WG-интерфейсе
  (`http_port 10.8.0.1:3128`) — тогда бокс невидим публичному интернету, а сам leg шифрован. Без WG —
  публичный порт + `ufw allow from <BACKEND_IP>` (слабее: метаданные CONNECT видны on-path).
- **Blast-radius маленький:** модерация и try-on **асинхронные** (ARQ). Ляжет/заддосят VDS → новые
  фото уходят в manual-queue (D-29 timeout→human), try-on даёт retry. Ядро (лента/сделки/баллы)
  работает — оно RF-локальное. DDoS на KZ = мягкая деградация AI-фич, не падение приложения.
- **Trans-border 152-ФЗ НЕ решается прокси:** body-photo всё равно уходит за границу (KZ→US). Согласие
  на трансграничную передачу + DPA с провайдером + возможный РКН-филинг — остаются (owner/legal, D-05).

## Установка (WireGuard + squid)

**План адресов:** VDS WG=`10.8.0.1` (публичный `<VDS_PUBLIC_IP>`, WG `51820/udp`, squid `3128`) ·
backend WG=`10.8.0.2` (инициирует туннель). Бэку в `.env` пойдёт `10.8.0.1` — **WG-адрес VDS, НЕ
публичный IP**.

### 1. VDS (Алматы, напр. FirstVDS «Старт», Ubuntu 24.04, под root)

```bash
# залей squid.conf со своей машины:  scp config/egress-proxy/squid.conf root@<VDS_PUBLIC_IP>:/etc/squid/squid.conf
apt update && apt install -y wireguard squid

# ключи VDS
umask 077
wg genkey | tee /etc/wireguard/vds_private.key | wg pubkey > /etc/wireguard/vds_public.key

# конфиг WG (PublicKey бэка впишем на шаге 3)
cat > /etc/wireguard/wg0.conf <<EOF
[Interface]
Address = 10.8.0.1/24
ListenPort = 51820
PrivateKey = $(cat /etc/wireguard/vds_private.key)

[Peer]
# backend (RF)
PublicKey = PASTE_BACKEND_PUBLIC_KEY
AllowedIPs = 10.8.0.2/32
EOF

# squid (в squid.conf уже acl swap_backend src 10.8.0.2/32 — WG-адрес бэка, менять не нужно)
squid -k parse && systemctl enable --now squid

# firewall: squid доступен ТОЛЬКО через туннель (wg0), наружу — нет
ufw allow OpenSSH && ufw allow 51820/udp
ufw allow in on wg0 to any port 3128 proto tcp
ufw default deny incoming && ufw --force enable

echo "VDS_PUBLIC_KEY = $(cat /etc/wireguard/vds_public.key)"   # понадобится на бэке (шаг 2)
```

### 2. Сервер бэка (RF, под root)

```bash
apt update && apt install -y wireguard
umask 077
wg genkey | tee /etc/wireguard/backend_private.key | wg pubkey > /etc/wireguard/backend_public.key

# впиши <VDS_PUBLIC_IP> и VDS_PUBLIC_KEY (из шага 1)
cat > /etc/wireguard/wg0.conf <<EOF
[Interface]
Address = 10.8.0.2/24
PrivateKey = $(cat /etc/wireguard/backend_private.key)

[Peer]
# KZ VDS
PublicKey = PASTE_VDS_PUBLIC_KEY
Endpoint = <VDS_PUBLIC_IP>:51820
AllowedIPs = 10.8.0.1/32
PersistentKeepalive = 25
EOF

echo "BACKEND_PUBLIC_KEY = $(cat /etc/wireguard/backend_public.key)"   # впишешь на VDS (шаг 3)
```

`AllowedIPs = 10.8.0.1/32` → через туннель идёт ТОЛЬКО трафик к прокси, остальное бэка не трогается.

### 3. Обмен публичными ключами (частый источник ошибок)

```bash
# на VDS:  подставь BACKEND_PUBLIC_KEY (из шага 2)
sed -i 's|PASTE_BACKEND_PUBLIC_KEY|<BACKEND_PUBLIC_KEY>|' /etc/wireguard/wg0.conf
# на бэке: подставь VDS_PUBLIC_KEY (из шага 1)
sed -i 's|PASTE_VDS_PUBLIC_KEY|<VDS_PUBLIC_KEY>|' /etc/wireguard/wg0.conf
```

### 4. Поднять туннель + проверить

```bash
systemctl enable --now wg-quick@wg0            # на ОБЕИХ машинах

# с бэка:
ping -c2 10.8.0.1 && wg show                    # туннель жив + свежий handshake
# туннель до провайдера открылся (401/400 = TLS дошёл до Anthropic — ОК):
curl -x http://10.8.0.1:3128 https://api.anthropic.com/v1/messages -sv -o /dev/null 2>&1 | grep -E "CONNECT|HTTP/"
# чужой хост — squid DENY → 403:
curl -x http://10.8.0.1:3128 https://example.com/ -s -o /dev/null -w "%{http_code}\n"
```

### 5. Backend (`backend/.env`) — куда вписать IP

```bash
EGRESS_PROXY_URL=http://10.8.0.1:3128        # ← WG-адрес VDS (НЕ публичный IP!)
# endpoints ОСТАВИТЬ на реальных URL провайдеров — прокси решает только доступность:
NEURO_PROVIDER=anthropic
NEURO_ENDPOINT=https://api.anthropic.com
TRYON_PROVIDER=fashn
TRYON_ENDPOINT=https://api.fashn.ai
```

Перезапустить backend **и worker** (модерация живёт в ARQ-воркере, try-on — в API).

> **Backend в Docker:** WireGuard стоит на ХОСТЕ; контейнеру нужен доступ к `10.8.0.1` — проще всего
> `network_mode: host` для backend/worker (или добавить маршрут). В текущем дев-режиме (uvicorn/arq
> на хосте) вопрос не стоит.

## Эксплуатация

- **Добавить провайдера/CDN-хост:** правка `acl providers dstdomain …` в `squid.conf` + `squid -k reconfigure`.
- **Падение VDS:** модерация → manual-queue (D-29), try-on → retry; ядро не затронуто. Мониторь `item:moderated`-лаг.
- **Ротация:** ключи Anthropic/fashn живут ТОЛЬКО в `backend/.env` (бокс их не видит) → ротация без касания VDS.
- **Логи VDS:** только `хост+байты` (payload в CONNECT не виден); чистить по вкусу.
