import * as SecureStore from 'expo-secure-store';
import { create } from 'zustand';

import { track } from '../lib/telemetry';
import type { PushPermission } from '../lib/registerForPush';

/**
 * Праймер разрешения на уведомления — состояние и правила показа (D-129, ресёрч §6.5).
 *
 * ЧТО БЫЛО СЛОМАНО И ПОЧЕМУ КЛЮЧ НОВЫЙ. Прежний праймер жил на ключе `push_primer_shown` и ставил
 * его В SecureStore ДО вызова `present()` и независимо от исхода (`FavoritesScreen.tsx:160`).
 * Значит вся действующая база помечена «праймер показан» — при том, что показ ничего не давал:
 * `POST_NOTIFICATIONS` был вырезан из манифеста, и системный диалог не появлялся ВООБЩЕ. Переиспользовать
 * старый ключ нельзя: он врёт про всех сразу. Отсюда `push_primer_v2` и новая семантика — счётчик
 * показов пишется в момент показа (это счётчик), а ИСХОД пишется по исходу (это результат).
 *
 * ВТОРАЯ ПОЧИНЕННАЯ ОШИБКА — МОМЕНТ. Старый праймер стрелял по входу в сегмент «Сделки», без
 * проверки роли и без проверки, что у человека вообще есть сделка, а текст был написан строго под
 * получательницу. Отдающая, зашедшая посмотреть свои заявки, получала шторку про то, что «кто-то
 * ей ответит», и на этом сгорала единственная попытка (на iOS — буквально единственная за
 * установку). Теперь триггер — СОВЕРШЁННОЕ действие с асинхронным ответом: публикация первой вещи
 * (роль «отдаю») или отправка первой заявки (роль «беру»).
 *
 * «Не сейчас» — НЕ терминал. Терминальны только `granted` и `denied_os`.
 */

const KEY = 'push_primer_v2';
/** Ключ прежнего праймера. Не читается никогда — он врёт про всю базу (см. заголовок), — но
 *  стирается при первом чтении: мёртвая запись со значением «показан» рано или поздно кого-нибудь
 *  собьёт с толку, а стоит уборка один вызов за холодный старт. */
const LEGACY_KEY = 'push_primer_shown';

/** 30 дней между показами и не больше двух показов за всю жизнь аккаунта на этом устройстве. */
const SECOND_CHANCE_GAP_MS = 30 * 24 * 60 * 60 * 1000;
const MAX_SHOWS = 2;

export type PrimerOutcome = 'granted' | 'denied_os' | 'postponed';
/** Кто перед нами. Тексты праймера расходятся по ролям — обещать отдающей, что «тебе ответят»,
 *  значит соврать (правило копирайта «не утверждать то, что верно не для всех»). */
export type PrimerRole = 'giver' | 'taker';
export type PrimerTrigger = 'first_item' | 'first_request' | 'second_chance';

export interface PrimerRecord {
  outcome: PrimerOutcome | null;
  shownCount: number;
  /** epoch ms последнего показа; 0 — не показывали. */
  lastShownAt: number;
}

export const EMPTY_RECORD: PrimerRecord = { outcome: null, shownCount: 0, lastShownAt: 0 };

export interface PrimerContext {
  permission: PushPermission;
  now: number;
  /** Для второго шанса: есть ли прямо сейчас живая сделка, которая ждёт ответа. Без неё нудж
   *  беспредметен — человеку нечего не пропустить. */
  hasLiveDeal?: boolean;
}

/**
 * Показывать ли праймер. Чистая функция — вся политика в одном месте и под тестом.
 *
 * Порядок проверок — от «бесполезно» к «рано»:
 * 1. разрешение уже есть → праймер не нужен (и был бы обманом: он обещает спросить);
 * 2. ОС больше не покажет диалог (`denied`) → шторка ничего не изменит, поможет только переход в
 *    системные настройки, а это отдельная поверхность;
 * 3. исход уже терминальный;
 * 4. лимит показов за жизнь;
 * 5. правила конкретного триггера.
 */
export function decidePrimer(
  record: PrimerRecord,
  trigger: PrimerTrigger,
  ctx: PrimerContext,
): boolean {
  if (ctx.permission === 'granted') return false;
  if (ctx.permission === 'denied') return false;
  if (record.outcome === 'granted' || record.outcome === 'denied_os') return false;
  if (record.shownCount >= MAX_SHOWS) return false;

  if (trigger === 'second_chance') {
    // Узкий второй шанс: только тем, кто отложил, только при живой сделке и не раньше чем через
    // 30 дней. Всё остальное — «берём на измор», за что Юла и получила свою репутацию.
    if (record.outcome !== 'postponed') return false;
    if (!ctx.hasLiveDeal) return false;
    return ctx.now - record.lastShownAt >= SECOND_CHANCE_GAP_MS;
  }

  // Первый показ — ровно один, кто бы ни наступил первым: опубликовал вещь или отправил заявку.
  return record.shownCount === 0;
}

async function load(): Promise<PrimerRecord> {
  try {
    const raw = await SecureStore.getItemAsync(KEY);
    if (!raw) return EMPTY_RECORD;
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== 'object' || parsed === null) return EMPTY_RECORD;
    const r = parsed as Partial<PrimerRecord>;
    return {
      outcome:
        r.outcome === 'granted' || r.outcome === 'denied_os' || r.outcome === 'postponed'
          ? r.outcome
          : null,
      shownCount: typeof r.shownCount === 'number' ? r.shownCount : 0,
      lastShownAt: typeof r.lastShownAt === 'number' ? r.lastShownAt : 0,
    };
  } catch {
    return EMPTY_RECORD; // повреждённая запись = «ещё не показывали», это безопасная сторона
  }
}

function save(record: PrimerRecord): void {
  void SecureStore.setItemAsync(KEY, JSON.stringify(record)).catch(() => undefined);
}

interface PushPrimerState {
  record: PrimerRecord | null; // null — ещё не прочитали с диска
  /** Что показать прямо сейчас. `null` — ничего. Хост (`PushPrimerHost`) слушает это поле. */
  pending: { trigger: PrimerTrigger; role: PrimerRole } | null;
  hydrate: () => Promise<void>;
  /** Попросить показ. Возвращает, случится ли он. Тяжёлое решение принимает `decidePrimer`. */
  consider: (trigger: PrimerTrigger, role: PrimerRole, ctx: PrimerContext) => boolean;
  /** Хост показал шторку: считаем показ. Счётчик — не исход. */
  markShown: () => void;
  /** Исход: грант, отказ ОС или «не сейчас». Только здесь пишется терминальное состояние. */
  markOutcome: (outcome: PrimerOutcome) => void;
  clearPending: () => void;
}

export const usePushPrimer = create<PushPrimerState>((set, get) => ({
  record: null,
  pending: null,

  hydrate: async () => {
    if (get().record) return;
    set({ record: await load() });
    void SecureStore.deleteItemAsync(LEGACY_KEY).catch(() => undefined);
  },

  consider: (trigger, role, ctx) => {
    const record = get().record;
    // Ещё не прочитали диск — молчим и не считаем это отказом: `hydrate` вызывается на старте, а
    // повторный триггер придёт (человек публикует не один раз). Показать «на всякий случай» здесь
    // хуже: это сожгло бы единственную попытку у того, кто уже отказал.
    if (!record) return false;
    if (get().pending) return false;
    if (!decidePrimer(record, trigger, ctx)) return false;
    set({ pending: { trigger, role } });
    return true;
  },

  markShown: () => {
    const record = get().record ?? EMPTY_RECORD;
    const next: PrimerRecord = {
      ...record,
      shownCount: record.shownCount + 1,
      lastShownAt: Date.now(),
    };
    set({ record: next });
    save(next);
    // Знаменатель для grant-rate. Без него измерять нечего — ровно эту ошибку допустил старый
    // праймер: флаг ставился до показа, а событие не эмитилось вовсе.
    track('client:push_primer_shown', { trigger: get().pending?.trigger ?? 'unknown' });
  },

  markOutcome: (outcome) => {
    const record = get().record ?? EMPTY_RECORD;
    const next: PrimerRecord = { ...record, outcome };
    set({ record: next, pending: null });
    save(next);
  },

  clearPending: () => set({ pending: null }),
}));
