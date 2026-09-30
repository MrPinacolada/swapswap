# Foreign Edge — VPN-юзеры из РФ без выключения VPN (D-64)

> **Сверено с кодом 2026-09-29.** Актуально: фазы 0–2 выполнены (D-64 LIVE с 2026-07-17),
> конфиги в `config/geodns/`, `config/foreign-edge/`, `config/traefik/` совпадают с текстом.
> С тех пор изменилось одно: панель Coolify с 2026-09-11 гео-ведётся как остальные записи
> (см. «Архитектура»). Живое состояние DNS, релея и настроек Traefik из репозитория не проверить.
>
> 2026-07-16. Проблема: юзеры в РФ постоянно сидят с VPN и вынуждены выключать его,
> чтобы SWAP работал — их трафик выходит из-за рубежа и до Timeweb-Москвы доезжает
> нестабильно. Диагноз-нюанс: «чистые» зарубежные IP (US-фетчер) достигают и
> api.swapswap.ru, и s3.twcstorage.ru — блокировка НЕ тотальная; душатся, судя по
> всему, именно диапазоны VPN-провайдеров (ТСПУ/анти-DDoS).
>
> Решение (паттерн koych.me, у них в проде с 2026-06): GeoDNS на ориджине.
> РФ-резолверы получают ориджин напрямую (ноль добавки латентности), все остальные
> (включая резолверы VPN) — IP relay-VDS в Алматы (TCP-passthrough, TLS сквозной).
> PROXY protocol v2 включён с первого дня (owner: «без деградаций») — ориджин видит
> реальный IP клиента, per-IP rate-limit'ы и аналитика работают как при прямом
> подключении. Мобилке не нужно НИКАКИХ изменений — тот же api.swapswap.ru.

## Архитектура

```text
                 ┌─ DNS: CoreDNS на ориджине (:53), гео по IP резолвера/ECS ─┐
Юзер без VPN      →  A = 104.171.134.81  → Timeweb Москва (напрямую, как сейчас)
Юзер с VPN        →  A = <VDS_IP>        → KZ-VDS Алматы (nginx L4 + PPv2) → Москва
```

- TLS терминирует ориджин (Coolify Traefik) — релей в TCP-режиме прозрачен,
  сертификаты и ACME живут как жили. WebSocket проходит (proxy_timeout 1h).
- PROXY protocol: nginx-stream шлёт PP всегда; Traefik принимает PP ТОЛЬКО с IP
  VDS (trustedIPs), прямые клиенты не затронуты, спуфинг с чужих IP отбрасывается.
- Релей — ТОТ ЖЕ VDS, что egress-прокси для AI (D-05/D-37, egress-proxy.md):
  порты не конфликтуют (WG 51820/udp + squid на WG-интерфейсе vs 80/443 public).
  IP: `176.12.76.71` (подтверждён owner'ом 2026-07-16). Механизм поломки подтверждён
  как у koych: РФ-сервер просто недоступен из зарубежных/VPN-сетей.
- Файлы: `config/geodns/` (compose + Corefile + zones), `config/foreign-edge/`
  (nginx-stream для VDS).
- Почта (MX ImprovMX + SPF) перенесена в обе зоны 1:1.
- Гео-ведутся (RU-зона → ориджин, общая → релей) записи `@`, `www`, `api`, `admin`, `uploads` и
  с 2026-09-11 `coolify` (serial `2026091101`). До этой даты панель стояла на ориджине в обеих
  зонах и из-под VPN не открывалась; причина и замеры — комментарий в
  `config/geodns/zones/swapswap.ru.zone`. `ns1`/`ns2` — ориджин в обеих зонах.

## Фаза 0 — диагностика + валидация БЕЗ смены NS

1. **Подтвердить IP VDS** (владелец: панель FirstVDS / `wg show` endpoint).
   Если IP другой — поправить `config/geodns/zones/swapswap.ru.zone` и этот док.

2. **Зафиксировать механизм поломки** (владелец, с включённым VPN, с ноутбука):

   ```bash
   curl -sv --max-time 15 https://api.swapswap.ru/health -o /dev/null 2>&1 | tail -5
   curl -sv --max-time 15 https://s3.twcstorage.ru/ -o /dev/null 2>&1 | tail -5
   # таймаут TCP → душат путь (наш кейс, релей чинит);
   # RST/reset → фильтр (релей чинит);
   # DNS-ошибка (.ru не резолвится у VPN-DNS) → релей НЕ поможет, нужен другой план.
   ```

3. **Traefik на ориджине: доверить PROXY protocol с VDS** — ДО поднятия nginx
   (конфиг релея шлёт PP всегда; без парной настройки Traefik порвёт соединения).
   Coolify UI → Servers → серверный Proxy → Configuration (compose коолифи-прокси),
   в `command:` Traefik добавить:

   ```yaml
   - '--entryPoints.http.proxyProtocol.trustedIPs=<VDS_IP>/32'
   - '--entryPoints.https.proxyProtocol.trustedIPs=<VDS_IP>/32'
   ```

   (имена entrypoints сверить в том же compose — у Coolify обычно `http`/`https`.)
   Restart Proxy. Проверка, что прямой путь жив: `curl -s https://api.swapswap.ru/health`.

4. **Поднять nginx-stream на VDS** (порты 80/443 свободны — squid живёт на WG):

   ```bash
   scp config/foreign-edge/nginx-stream.conf root@<VDS_IP>:/etc/nginx/nginx.conf
   ssh root@<VDS_IP> "apt install -y nginx libnginx-mod-stream && rm -f /etc/nginx/sites-enabled/default \
     && nginx -t && systemctl reload nginx && ufw allow 80/tcp && ufw allow 443/tcp"
   ```

5. **Проверить релейный путь** (с любой машины; LE-сертификат ориджина = passthrough
   работает, а реальный IP доезжает до бэка):

   ```bash
   curl -sv --resolve api.swapswap.ru:443:<VDS_IP> https://api.swapswap.ru/health 2>&1 | grep -E "HTTP/|subject:"
   # и в логах backend'а строка запроса должна показать ТВОЙ IP, не <VDS_IP>
   # (client_ip() читает X-Forwarded-For, который Traefik собирает из PP).
   ```

6. **Решающий тест — с VPN**: тот же curl с включённым VPN. Прошёл → релей чинит
   VPN-кейс, идём в фазу 1. Не прошёл → стоп, разбор (возможно, VPN-exit → KZ тоже
   фильтруется — попробовать другой VPN/локацию, собрать статистику).

## Фаза 1 — GeoDNS + смена NS

1. **CoreDNS как Coolify-ресурс на ориджине**: Project → + New Resource → этот репо,
   Build Pack **Docker Compose**, Location `/config/geodns/docker-compose.yml`,
   **Preserve Repository During Deployment: ON**. Домены не назначать. Deploy.
   Init-контейнер сам качает гео-базу DB-IP; порт 53 публикуется на 104.171.134.81.

2. Проверка с любой машины (НЕ меняя NS):

   ```bash
   dig +short @104.171.134.81 swapswap.ru A                      # из-за рубежа → <VDS_IP>
   dig +short @104.171.134.81 +subnet=77.88.8.8/32 api.swapswap.ru A  # RU-ветка → 104.171.134.81
   dig +short @104.171.134.81 swapswap.ru MX                     # ImprovMX на месте
   ```

3. **reg.ru**: (а) зарегистрировать child-nameserver'ы (glue): `ns1.swapswap.ru` и
   `ns2.swapswap.ru` → 104.171.134.81; (б) сменить NS домена на них.
   **Зону в reg.ru НЕ удалять** — это rollback: вернуть NS на ns1/ns2.reg.ru — и всё
   как было (propagation до 48h, реально часы).

4. Проверки после смены NS:

   ```bash
   dig +short swapswap.ru NS              # ns1/ns2.swapswap.ru
   dig +short @8.8.8.8 api.swapswap.ru A  # <VDS_IP> (Google = не-RU резолвер)
   dig +short @77.88.8.8 api.swapswap.ru A # 104.171.134.81 (Яндекс = RU)
   ```

   Затем: приложение с VPN (лента, фото, чат/WS, загрузка вещи) и без VPN; письмо
   на `support@swapswap.ru` (ImprovMX пережил переезд); через неделю — ACME-renewal
   в Traefik без ошибок. В админ-аналитике IP-производные метрики не должны слипнуться
   в один «VDS-клиент» (PP работает).

## Фаза 2 — фото через uploads.swapswap.ru (реализована 2026-07-17)

**Диагноз смоука:** прямой S3 (`s3.twcstorage.ru`) под VPN доступен из браузера телефона,
но НЕ из приложения (per-app маршрутизация VPN-клиентов — вне нашего контроля). Браузерные
curl-тесты недостаточны — решает только путь, идентичный API.

**Решение (вместо кастомного домена Timeweb — та привязка отменена):**
`uploads.swapswap.ru` в обеих зонах гео-ведётся КАК api (RU → ориджин, default → релей);
на ориджине Traefik-роутер (`config/traefik/uploads-proxy.yml` → Coolify Proxy →
Dynamic Configurations) проксирует его в `https://s3.twcstorage.ru` с `passHostHeader:false`;
TLS — наш letsencrypt-резолвер (выпуск/продление через релей — тот же проверенный путь).

- **Публичные фото**: env `S3_PUBLIC_URL_BASE=https://uploads.swapswap.ru/<public-bucket>`
  (path-style через прокси; ключи в БД → все фото переезжают мгновенно).
- **Приватные (presigned)**: env `S3_PRESIGNED_HOST_OVERRIDE=uploads.swapswap.ru` — бэкенд
  подменяет ТОЛЬКО хост в готовой presigned-ссылке (`app/services/storage.py`); подпись
  SigV4 остаётся валидной, т.к. passHostHeader:false восстанавливает Host исходного
  endpoint'а. Тест: `tests/test_storage.py::test_s3_presigned_host_override`.
- Релей БЕЗ изменений (passthrough SNI-агностичен: uploads-TLS терминирует ориджин).
- Мобилка прогревает соединение к фото-хосту на холодном старте: `HEAD` на
  `EXPO_PUBLIC_MEDIA_ORIGIN` (`https://uploads.swapswap.ru` во всех профилях `mobile/eas.json`,
  вызов в `mobile/App.tsx`).
- Нагрузочная заметка: фото-байты теперь идут через ориджин-Traefik (ориджин↔S3 —
  внутрисетевой путь Timeweb). Для альфы ок; при росте — вернуться к прямой отдаче для
  RU-ветки или CDN.

## 152-ФЗ (D-64)

Релей НЕ терминирует TLS и ничего не хранит/не логирует кроме L4-метаданных —
ПД транзитом в шифрованном виде, хранение остаётся в РФ (Timeweb). Это НЕ
трансграничная передача в смысле получателя (получатель — наш же РФ-ориджин);
Казахстан — транзитная юрисдикция (шифртекст). Заметку добавить в data-flow доки.

## Эксплуатация

- **Изменение DNS-записей** = правка `config/geodns/zones/*.zone` (ОБЕ зоны для
  общих записей!) + serial +1 + push + Redeploy ресурса.
- **Гео-база**: Redeploy ресурса раз в квартал.
- **Риск/судьба**: DNS живёт на ориджине — лёг ориджин, лёг и DNS (сайт в этот момент
  лежит и так; negative TTL 600s). Лёг VDS — VPN-юзеры теряют доступ (как сегодня),
  без VPN всё работает; заодно деградирует нейромодерация (egress на том же боксе,
  но она асинхронная — manual-queue подхватит), а с 27.08 и Telegram-бот: касса и фолбэк
  кода входа ходят тем же туннелем ([egress-proxy.md](egress-proxy.md)).
- **Rollback**: NS на reg.ru обратно (фаза 1, шаг 3).
- **Security-гейт**: конфигурацию (PP trustedIPs, отсутствие open-relay, ufw)
  показать security-reviewer'у при закрытии спринта.
