/**
 * Android notification channels релиза 1 (D-129, таксономия §2 ресёрча).
 *
 * ⚠️ ЭТОТ ФАЙЛ — НЕОБРАТИМОЕ РЕШЕНИЕ, А НЕ НАСТРОЙКА. Android разрешает менять у СУЩЕСТВУЮЩЕГО
 * канала только имя и описание: importance, звук и вибрация после первого создания приложением
 * больше не меняются никогда. Выкатили `deal` с DEFAULT, потом захотели HIGH — не сработает,
 * придётся заводить `deal_v2` и удалять старый, а человек потеряет свою настройку. Поэтому
 * таксономия проектировалась ДО первой пуш-сборки и правится только через D-решение.
 *
 * ⚠️ КАНАЛ ОБЯЗАН СУЩЕСТВОВАТЬ ДО ПОЛУЧЕНИЯ ТОКЕНА. Пуш с несуществующим `channelId` уходит в
 * `expo_notifications_fallback_notification_channel` (`BaseNotificationBuilder.kt`) — уведомление
 * покажется, но в безымянном канале, и вся категоризация в системных настройках развалится.
 * `minSdkVersion: 26` → каналы обязательны для ВСЕХ наших пользователей, не для части.
 *
 * ⚠️ КАНАЛА `discovery` («Подборки») ЗДЕСЬ НЕТ И БЫТЬ НЕ ДОЛЖНО. Категория едет релизом 2 и требует
 * отдельного согласия (реклама, ст. 18 ФЗ-38). Создать канал заранее — значит повесить человеку в
 * системных настройках тумблер от фичи, которой нет: он его увидит, потрогает и не поймёт, почему
 * ничего не происходит. Заперто тестом.
 *
 * Имена каналов = будущим подписям тумблеров на экране «Уведомления» (релиз 2). Расхождение имени
 * в системных настройках и в приложении читается как два разных выключателя на одно и то же.
 */
import { Platform } from 'react-native';

import { PUSH_CHANNEL, type PushChannelId } from './pushCopy';
import { pushNative } from './pushNative';

/**
 * Важность — ИМЕНЕМ константы, а не значением enum'а. Причина техническая: `Notifications` теперь
 * приходит из `pushNative` и в сборке без нативной части равен `null`, а таблица каналов ниже
 * вычисляется на загрузке модуля — обращение к `AndroidImportance.HIGH` прямо здесь снова уронило
 * бы старт. Значение достаётся из SDK в момент создания канала, когда модуль уже проверен.
 */
type ImportanceKey = 'HIGH' | 'DEFAULT';

interface ChannelDef {
  id: PushChannelId;
  name: string;
  description: string;
  importance: ImportanceKey;
}

/** Цвет светодиода/акцента уведомления — бренд (`theme.color.primaryDeep`). Захардкожен, а не
 *  импортирован из темы: тема тянет `Platform.select` и целиком не нужна ради одной строки. */
const ACCENT = '#9b3a57';

const CHANNELS: ChannelDef[] = [
  {
    id: PUSH_CHANNEL.deal,
    name: 'Сделки',
    // Тумблера у этой категории в приложении не будет: она про исполнение договорённости с живым
    // человеком. Отключается либо системно (вот этим каналом), либо отзывом согласия на доставку.
    description: 'Заявки, принятие, передача вещи, отмены и напоминания по сделке.',
    importance: 'HIGH',
  },
  {
    id: PUSH_CHANNEL.chat,
    name: 'Сообщения',
    description: 'Сообщения в чате сделки и ответы команды на твои обращения.',
    importance: 'HIGH',
  },
  {
    id: PUSH_CHANNEL.items,
    name: 'Моя одежда',
    description: 'Результат проверки вещи и события по твоим вещам.',
    importance: 'DEFAULT',
  },
  {
    id: PUSH_CHANNEL.billing,
    name: 'Примерка',
    description: 'Готова ли примерка и зачислена ли оплата.',
    importance: 'DEFAULT',
  },
];

/** Идентификаторы каналов релиза 1 — для тестов и для проверки «канал есть под каждое событие». */
export const RELEASE_1_CHANNEL_IDS: readonly PushChannelId[] = CHANNELS.map((c) => c.id);

let ensured: Promise<void> | null = null;

async function createAll(): Promise<void> {
  const native = pushNative;
  // Нативной части нет — создавать каналы негде и незачем. Не ошибка: в такой сборке пушей нет
  // вовсе, и единственное последствие — их отсутствие, о котором уже сказано в логе на старте.
  if (!native) return;
  for (const c of CHANNELS) {
    // Последовательно, а не Promise.all: создание канала — запись в системную базу уведомлений,
    // и параллелить четыре записи ради миллисекунд на холодном старте незачем.
    await native.setNotificationChannelAsync(c.id, {
      name: c.name,
      description: c.description,
      importance: native.AndroidImportance[c.importance],
      lockscreenVisibility: native.AndroidNotificationVisibility.PRIVATE,
      lightColor: ACCENT,
      showBadge: true,
    });
  }
}

/**
 * Создать каналы, если их ещё нет. Идемпотентно (повторный вызов с теми же параметрами — no-op на
 * стороне ОС), выполняется один раз за запуск, на iOS — пустышка.
 *
 * Ошибку глотаем осознанно: падать из-за каналов приложению нельзя. Цена глотка — пуш уедет в
 * fallback-канал, что заметно, но не смертельно; цена падения — белый экран на старте. Случай
 * «нативного модуля нет вовсе» (Expo Go, дев-клиент до релиза пушей) сюда уже не доходит: он
 * отсечён в `createAll` явной проверкой, а не пойман этим catch'ем.
 */
export function ensurePushChannels(): Promise<void> {
  if (Platform.OS !== 'android') return Promise.resolve();
  ensured ??= createAll().catch(() => undefined);
  return ensured;
}

/** ТОЛЬКО ДЛЯ ТЕСТОВ: забыть, что каналы уже создавались. */
export function __resetPushChannelsForTests(): void {
  ensured = null;
}
