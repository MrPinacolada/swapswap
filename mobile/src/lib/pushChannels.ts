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
import * as Notifications from 'expo-notifications';
import { Platform } from 'react-native';

import { PUSH_CHANNEL, type PushChannelId } from './pushCopy';

interface ChannelDef {
  id: PushChannelId;
  name: string;
  description: string;
  importance: Notifications.AndroidImportance;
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
    importance: Notifications.AndroidImportance.HIGH,
  },
  {
    id: PUSH_CHANNEL.chat,
    name: 'Сообщения',
    description: 'Сообщения в чате сделки и ответы команды на твои обращения.',
    importance: Notifications.AndroidImportance.HIGH,
  },
  {
    id: PUSH_CHANNEL.items,
    name: 'Моя одежда',
    description: 'Результат проверки вещи и события по твоим вещам.',
    importance: Notifications.AndroidImportance.DEFAULT,
  },
  {
    id: PUSH_CHANNEL.billing,
    name: 'Примерка',
    description: 'Готова ли примерка и зачислена ли оплата.',
    importance: Notifications.AndroidImportance.DEFAULT,
  },
];

/** Идентификаторы каналов релиза 1 — для тестов и для проверки «канал есть под каждое событие». */
export const RELEASE_1_CHANNEL_IDS: readonly PushChannelId[] = CHANNELS.map((c) => c.id);

let ensured: Promise<void> | null = null;

async function createAll(): Promise<void> {
  for (const c of CHANNELS) {
    // Последовательно, а не Promise.all: создание канала — запись в системную базу уведомлений,
    // и параллелить четыре записи ради миллисекунд на холодном старте незачем.
    await Notifications.setNotificationChannelAsync(c.id, {
      name: c.name,
      description: c.description,
      importance: c.importance,
      lockscreenVisibility: Notifications.AndroidNotificationVisibility.PRIVATE,
      lightColor: ACCENT,
      showBadge: true,
    });
  }
}

/**
 * Создать каналы, если их ещё нет. Идемпотентно (повторный вызов с теми же параметрами — no-op на
 * стороне ОС), выполняется один раз за запуск, на iOS — пустышка.
 *
 * Ошибку глотаем осознанно: единственный реалистичный сбой здесь — нативного модуля нет вовсе
 * (Expo Go), и падать из-за этого приложению нельзя. Цена глотка — пуш уедет в fallback-канал,
 * что заметно, но не смертельно; цена падения — белый экран на старте.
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
