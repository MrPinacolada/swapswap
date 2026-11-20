/**
 * Реестр текстов пуш-уведомлений — ЕДИНСТВЕННЫЙ источник правды по тому, что человек читает в
 * шторке (D-129, релиз 1).
 *
 * ПОЧЕМУ ТЕКСТ ЖИВЁТ ЗДЕСЬ, А НЕ ПРИЛЕТАЕТ С СЕРВЕРА. Уведомление в РКН о трансграничной передаче
 * не подаётся (D-129 п.2, риск принят владельцем), и единственной оставшейся митигацией стал
 * обезличенный payload: за границу (Google/США, Apple/США) уходит `{event_type, entity_id}` и
 * ничего больше. Ни имени, ни названия вещи, ни текста сообщения — их тут нет и не может быть,
 * потому что здесь вообще нет подстановок: каждая строка константна и одинакова для всех.
 *
 * ⚠️ Если бэкенд однажды начнёт класть в payload готовые title/body (развилка «alert» из §5.8
 * ресёрча), они обязаны быть ВЫБРАНЫ ИЗ ЭТОЙ ЖЕ ТАБЛИЦЫ по `event_type` — то есть остаться
 * константами. Любая персонализация ломает D-129 п.2. Клиент в этом случае показывает то, что
 * пришло, а таблица остаётся зеркалом (см. `backend/app/services/push_copy.py`, если он появится).
 *
 * ПРАВИЛА КОПИРАЙТА (ресёрч §6.7, нарушать нельзя):
 * 1. Только «ты».
 * 2. Слова про близость к дому (владелец, 2026-08-13) в текстах ЗАПРЕЩЕНЫ. Инвариант заперт грепом
 *    в `__tests__/pushCopy.test.ts`, и грепается ВЕСЬ файл, включая комментарии: запрещённое слово,
 *    оставленное в комментарии, рано или поздно копируют в строку.
 * 3. Ни имени, ни названия вещи, ни текста сообщения: телефон может лежать открытым на людях.
 * 4. Заголовок — ЧТО случилось, тело — ЧТО сделать.
 * 5. Не обещать за третьих лиц.
 * 6. Без срочности и давления: ни «успей», ни «последний шанс», ни счётчиков.
 * 7. Заголовок ≤30 символов, тело ≤90 (тест держит границы).
 * 8. «SWAP» в заголовке — только в fallback: имя приложения система рисует сама.
 */

/** Android-каналы. Набор после создания необратим и вшит в сборку (`pushChannels.ts`), поэтому
 *  каналы `deal` и `items` остаются, хотя сделок и вещей Даром больше нет: `deal` — канал по
 *  умолчанию для незнакомого, `items` — пуши по сохранённому и событиям. */
export const PUSH_CHANNEL = {
  deal: 'deal',
  chat: 'chat',
  items: 'items',
  billing: 'billing',
} as const;

export type PushChannelId = (typeof PUSH_CHANNEL)[keyof typeof PUSH_CHANNEL];

/**
 * Словарь `event_type`. Источник правды тот же, что и у Pydantic-схем бэка (CLAUDE.md Notes #1):
 * при добавлении события правим обе стороны в одном PR (`backend/app/services/push_copy*.py`).
 */
export type PushEventType =
  // Сообщения (канал `chat`)
  | 'feedback:replied'
  // События (канал `items`)
  | 'event:updated'
  | 'event:cancelled'
  // Пуши по сохранённому в Shop (05.10; тот же канал `items`)
  | 'shop:price_drop'
  | 'shop:look'
  | 'shop:gone'
  // D · Примерка (канал `billing`)
  | 'look:tryon_done'
  | 'look:tryon_partial'
  | 'look:tryon_failed'
  | 'billing:credited'
  // SWAP 2.0, волна 1 (§5.7): утренний образ — канал примерки (`billing`), набор каналов не растёт
  | 'today:ready'
  | 'today:week'
  // Волна 7: фото нет или «Образ на мне» выключен — образ вещами, без обещания примерки
  | 'today:ready_things'
  // SWAP 2.0, волна 3 (5.5): готовая фоновая примерка — тот же канал
  | 'look:tryon_saved_ready'
  // Волна 3, шаг 6: пуши о вкусе (канал `items`, как пуши по сохранённому)
  | 'shop:taste_drop'
  | 'shop:taste_new'
  // Волна 4: ответ Нити, пока приложение в фоне (канал «Сообщения» — это переписка)
  | 'stylist:answered'
  // Волна 5: коллаж мудборда собрался или нет (канал примерки — тоже готовая генерация)
  | 'mood:ready'
  | 'mood:failed'
  // Волна 6: доступ на 30 дней — включён, скоро конец, кончился, закрыт возвратом
  | 'access:granted'
  | 'access:ending'
  | 'access:ended'
  | 'access:revoked'
  // Волна 6, гейты: к аккаунту привязан чат с ботом (привязка или перепривязка)
  | 'tg:linked'
  // День релиза 2.0: разовый пуш о закрытии Даром (вещи в Шкафу / заявки закрыты)
  | 'release:darom_items'
  | 'release:darom_closed'
  // SPEC-2, шаг 9: вернулось то, во что упёрлась (G2), и молчащим (G3)
  | 'stylist:back'
  | 'tryon:back'
  | 'stylist:nudge'
  | 'today:nudge'
  | 'stylist:nudge_item';

export interface PushCopy {
  title: string;
  body: string;
  channel: PushChannelId;
}

const REGISTRY: Record<PushEventType, PushCopy> = {
  // ── Сообщения ───────────────────────────────────────────────────────────────────────────────
  'feedback:replied': {
    title: 'Мы ответили',
    body: 'Ответ ждёт в разделе «Написать нам».',
    channel: PUSH_CHANNEL.chat,
  },

  // ── События ─────────────────────────────────────────────────────────────────────────────────
  // Сервисное, не анонс: адрес или время поменялись у того, кто УЖЕ отреагировал на анонс.
  'event:updated': {
    title: 'Событие переиграли',
    body: 'Проверь время и адрес встречи перед выходом.',
    channel: PUSH_CHANNEL.items,
  },
  'event:cancelled': {
    title: 'Встречи не будет',
    body: 'Событие отменили. Ехать никуда не нужно.',
    channel: PUSH_CHANNEL.items,
  },
  // Пуши по сохранённому в Shop (владелец 04–05.10). Без слова «Реклама» (владелец 05.10). У
  // «подешевела» сервер присылает своё тело с категорией и магазином; строка ниже — запасная.
  'shop:price_drop': {
    title: 'Подешевело',
    body: 'Вещь из сохранённых стала дешевле.',
    channel: PUSH_CHANNEL.items,
  },
  'shop:look': {
    title: 'Новый образ',
    body: 'Собрали образ с вещью из сохранённых.',
    channel: PUSH_CHANNEL.items,
  },
  'shop:gone': {
    title: 'Нет в продаже',
    body: 'Вещи из сохранённых больше нет в продаже. Нашли похожую.',
    channel: PUSH_CHANNEL.items,
  },

  // ── D · Примерка ────────────────────────────────────────────────────────────────────────────
  // Только факт состояния. Ни цен, ни «купи ещё», ни единого слова про фигуру, размер и посадку:
  // Apple 3.1.1(a) плюс privacy.md, где фото фигуры названо повышенно-чувствительной категорией.
  // Тексты 2.0 по таблице пушей холста v82 (зеркало `push_copy.py`).
  'look:tryon_done': {
    title: 'Образ на тебе готов',
    body: 'Посмотри в Шкафу.',
    channel: PUSH_CHANNEL.billing,
  },
  'look:tryon_partial': {
    title: 'Собралось не всё',
    body: 'Одну вещь надеть не вышло, образ в Шкафу.',
    channel: PUSH_CHANNEL.billing,
  },
  'look:tryon_failed': {
    title: 'Примерка не вышла',
    body: 'Бывает. Попробуй ещё раз.',
    channel: PUSH_CHANNEL.billing,
  },
  'billing:credited': {
    title: 'Оплата прошла',
    body: 'Примерки уже в гардеробе.',
    channel: PUSH_CHANNEL.billing,
  },
  // SWAP 2.0, волна 1 (§5.7): образ собран (слейт, 0 ₽), примерка на ней — при открытии. Текст
  // обещает ровно это, а не готовый кадр (ux 19.10). Зеркало `backend/app/services/push_copy_2_0.py`.
  'today:ready': {
    title: 'Образ на сегодня собран',
    body: 'Примерю на тебе, как откроешь.',
    channel: PUSH_CHANNEL.billing,
  },
  'today:week': {
    title: 'Образ на выходные собран',
    body: 'Примерю на тебе, как откроешь.',
    channel: PUSH_CHANNEL.billing,
  },
  // Волна 7: фото нет или «Образ на мне» выключен — без обещания примерки.
  'today:ready_things': {
    title: 'Образ на сегодня готов',
    body: 'Собрала из твоих вещей и отмеченного.',
    channel: PUSH_CHANNEL.billing,
  },
  // SWAP 2.0, волна 3 (5.5): без названия вещи и цены (D-129). Пока она в приложении, сервер его не
  // шлёт (пинг `fg` по сокету). Зеркало `backend/app/services/push_copy_2_0.py`.
  'look:tryon_saved_ready': {
    title: 'Примерка готова',
    body: 'Посмотри, как сидит на тебе.',
    channel: PUSH_CHANNEL.billing,
  },
  // Волна 3, шаг 6: пуши о вкусе. Не реклама (владелец 20.10); без названия, цены и магазина.
  'shop:taste_drop': {
    title: 'Подешевело то, что подойдёт',
    body: 'Одна вещь в твоём стиле стала дешевле.',
    channel: PUSH_CHANNEL.items,
  },
  'shop:taste_new': {
    title: 'Появилось под твой вкус',
    body: 'Новые вещи в твоём направлении.',
    channel: PUSH_CHANNEL.items,
  },
  // SWAP 2.0, волна 4 (1.6): постоянный текст, не текст модели. На экране Нити и в открытом
  // приложении пуша нет — там сокет и тост. Зеркало `backend/app/services/push_copy_2_0.py`.
  'stylist:answered': {
    title: 'Нить ответила',
    body: 'Ответ ждёт в переписке.',
    channel: PUSH_CHANNEL.chat,
  },
  // Волна 5 (9.1): на экране сборки пуша нет — там сокет. Зеркало `push_copy_2_0.WAVE_5`.
  'mood:ready': {
    title: 'Мудборды готовы',
    body: 'Посмотри, что получилось.',
    channel: PUSH_CHANNEL.billing,
  },
  'mood:failed': {
    title: 'Мудборды не нарисовались',
    body: 'Ответы сохранены. Попробуй ещё раз.',
    channel: PUSH_CHANNEL.billing,
  },
  // Волна 6 (2.5, 2.6): зеркало `push_copy_2_0.WAVE_6`. Без тарифа, даты и цены — они в тосте и боте.
  'access:granted': {
    title: 'Доступ включён',
    body: 'Образы на тебе уже работают.',
    channel: PUSH_CHANNEL.billing,
  },
  'access:ending': {
    title: 'До конца доступа 3 дня',
    body: 'Потом образ будет вещами, Шкаф и любимые останутся.',
    channel: PUSH_CHANNEL.billing,
  },
  'access:ended': {
    title: 'Доступ закончился',
    body: 'Образ вещами, Шкаф и любимые на месте.',
    channel: PUSH_CHANNEL.billing,
  },
  'access:revoked': {
    title: 'Доступ закрыт',
    body: 'Оформлен возврат. Шкаф и любимые на месте.',
    channel: PUSH_CHANNEL.billing,
  },
  'tg:linked': {
    title: 'Telegram подключён',
    body: 'К аккаунту привязан чат с ботом. Если это не ты, отключи в профиле.',
    channel: PUSH_CHANNEL.billing,
  },
  // День релиза 2.0: зеркало `push_copy_2_0.RELEASE`. Разовый, ведёт на «Сегодня».
  'release:darom_items': {
    title: 'Даром закрыт',
    body: 'Твои вещи теперь в Шкафу. Собери с ними образ.',
    channel: PUSH_CHANNEL.items,
  },
  'release:darom_closed': {
    title: 'Даром закрыт',
    body: 'Заявки на вещи закрыты. Образы и магазины на месте.',
    channel: PUSH_CHANNEL.items,
  },

  // ── SPEC-2, шаг 9: «снова доступно» и молчащим (зеркало `push_copy_2_0.NUDGE`) ─────────────────
  // Канал `items` (события), не `chat`: это не ответ в переписке.
  'stylist:back': {
    title: 'Нить снова отвечает',
    body: 'Спроси, что надеть сегодня или с чем носить.',
    channel: PUSH_CHANNEL.items,
  },
  'tryon:back': {
    title: 'Примерки снова есть',
    body: 'Примерь сохранённое на себе.',
    channel: PUSH_CHANNEL.items,
  },
  'stylist:nudge': {
    title: 'Что надеть сегодня?',
    body: 'Спроси Нить: подберёт из твоих вещей по погоде.',
    channel: PUSH_CHANNEL.items,
  },
  'today:nudge': {
    title: 'С чем носить на этой неделе?',
    body: 'Открой, соберу образ из твоих вещей.',
    channel: PUSH_CHANNEL.items,
  },
  'stylist:nudge_item': {
    title: 'С чем носить новую вещь?',
    body: 'Покажи её Нити, соберу образы.',
    channel: PUSH_CHANNEL.items,
  },
};

/**
 * Fallback для события, которого клиент не знает (бэк уехал вперёд клиента — обычное дело: деплой
 * бэка виден сразу, OTA доезжает на втором холодном старте). Сюда падает что угодно, включая ответ
 * поддержки и событие сделки, поэтому текст не имеет права утверждать, что дело в вещах.
 * Канал — `deal`: он единственный, который не отключается тумблером, то есть незнакомое событие
 * гарантированно доедет. Промолчать хуже: неизвестное событие всегда транзакционное (в «Подборках»
 * сервер релиза 1 не шлёт ничего).
 */
const FALLBACK: PushCopy = {
  title: 'SWAP',
  body: 'Есть что-то новое. Открой приложение.',
  channel: PUSH_CHANNEL.deal,
};

/** Знает ли клиент это событие. Нужен и роутингу, и телеметрии (какие события реально открывают). */
export function isKnownPushEvent(eventType: string): eventType is PushEventType {
  return Object.prototype.hasOwnProperty.call(REGISTRY, eventType);
}

/** Все известные типы — для тестов и для отладочного экрана; порядок не гарантируется. */
export function knownPushEvents(): PushEventType[] {
  return Object.keys(REGISTRY) as PushEventType[];
}

/**
 * Видимый текст уведомления по `event_type`. Никогда не бросает: неизвестный тип уезжает в
 * fallback, чтобы «бэк впереди клиента» не превращался в молчание.
 */
export function pushCopyFor(eventType: string): PushCopy {
  return isKnownPushEvent(eventType) ? REGISTRY[eventType] : FALLBACK;
}

/** Канал, в котором событие обязано появиться на Android. */
export function pushChannelFor(eventType: string): PushChannelId {
  return pushCopyFor(eventType).channel;
}
