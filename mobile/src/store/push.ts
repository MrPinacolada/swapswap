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
 * МОМЕНТ. Триггер — ожидание, у которого есть асинхронный результат: примерка входа (П1) и сборка
 * коллажа мудборда (П2). Праймер обещает ровно этот один пуш, и обещание сбывается.
 *
 * «Не сейчас» — НЕ терминал. Терминальны только `granted` и `denied_os`.
 */

const KEY = 'push_primer_v2';
/** Ключ прежнего праймера. Не читается никогда — он врёт про всю базу (см. заголовок), — но
 *  стирается при первом чтении: мёртвая запись со значением «показан» рано или поздно кого-нибудь
 *  собьёт с толку, а стоит уборка один вызов за холодный старт. */
const LEGACY_KEY = 'push_primer_shown';

export type PrimerOutcome = 'granted' | 'denied_os' | 'postponed';
export type PrimerTrigger =
  // `08-wave1-spec.md` §3, П1: ожидание примерки входа, «пришлю, когда образ готов».
  | 'onboarding_wait'
  // Волна 5 (П2): ожидание коллажа мудборда — на M10′ или по «Потом».
  | 'mood_build'
  // SPEC-0-1, 4.7 (G1): после «Нравится» на образе дня, «к утру соберу следующий».
  | 'today_first_like';

/**
 * ⚠️ `PrimerNeed` / `primerNeed()` УДАЛЕНЫ 31.08.2026 (владелец, D-129), и это не уборка мёртвого
 * кода, а следствие объединения согласий.
 *
 * Условий для рабочих уведомлений было два: разрешение ОС (иначе система не покажет карточку) и
 * согласие на трансграничную доставку (иначе сервер не отправит вовсе — `push_send:no_consent`).
 * Пара «есть/нет» на два условия и давала четыре значения `need`, из которых шторка выбирала, что
 * собирать. Теперь согласие ОДНО и берётся при регистрации — значит к моменту праймера оно уже
 * есть у всех, до кого праймер вообще доходит. Осталось ровно одно условие, и вопрос «чего не
 * хватает» отвечается сам: разрешения ОС.
 *
 * Разбор случая, ради которого `need` и заводили, при этом никуда не делся — он просто перестал
 * быть случаем. На Android до 13-й версии разрешение выдаётся АВТОМАТИЧЕСКИ, без диалога; тогда
 * это давало комбинацию «разрешение есть, согласия нет», в которой праймер молчал, а пуши не
 * доходили ни до кого. Сегодня такой человек согласие УЖЕ дал на регистрации, и у него всё
 * работает без единой шторки.
 */

export interface PrimerRecord {
  outcome: PrimerOutcome | null;
  shownCount: number;
  /** epoch ms последнего показа; 0 — не показывали. */
  lastShownAt: number;
  /** Шторка после «Нравится» уже выходила (SPEC-0-1, 4.7): у неё свой единственный показ. */
  likeShown?: boolean;
}

export const EMPTY_RECORD: PrimerRecord = { outcome: null, shownCount: 0, lastShownAt: 0 };

export interface PrimerContext {
  permission: PushPermission;
}

/**
 * Показывать ли праймер. Чистая функция — вся политика в одном месте и под тестом.
 *
 * Порядок проверок — от «бесполезно» к «рано»:
 * 1. собирать нечего — разрешение ОС уже выдано (согласие после объединения берётся на
 *    регистрации, и отдельно спрашивать его тут нечего);
 * 2. ОС больше не покажет диалог (`denied`) → шторка ничего не изменит, поможет только переход в
 *    системные настройки, а это отдельная поверхность (плашка над лентой);
 * 3. исход уже терминальный;
 * 4. сам показывается один раз: кто уже видел и отложил, второй раз его не получает.
 *
 * ⚠️ ПУНКТ 1 ЗДЕСЬ СНОВА ЧИТАЕТСЯ КАК «разрешение уже есть → не нужен», и с 31.08 это верно, а
 * до объединения согласий было ЖИВЫМ БАГОМ: на Android до 13-й версии разрешение выдаётся
 * автоматически, без диалога, шторка не выходила НИКОГДА — и второе условие, согласие, не
 * собирал никто. Разница ровно в том, что второго условия больше нет: согласие берётся на
 * регистрации у всех. Появится вторая вещь, которую надо собрать в шторке, — это условие обязано
 * снова стать составным, иначе баг вернётся тем же путём.
 */
export function decidePrimer(
  record: PrimerRecord,
  ctx: PrimerContext,
  trigger?: PrimerTrigger,
): boolean {
  if (ctx.permission === 'granted') return false;
  if (ctx.permission === 'denied') return false;
  if (record.outcome === 'granted' || record.outcome === 'denied_os') return false;
  // 5. Исключение из «один раз» (SPEC-0-1, 4.7, гейт удержания 16.11): «Не сейчас» на ожидании
  //    примерки не закрывает шторку после «Нравится». Там просили пуш о примерке, здесь утренний
  //    возврат, и обещание другое. У неё свой единственный показ; всего шторок не больше двух.
  if (trigger === 'today_first_like') return !record.likeShown;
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
      likeShown: r.likeShown === true,
    };
  } catch {
    return EMPTY_RECORD; // повреждённая запись = «ещё не показывали», это безопасная сторона
  }
}

function save(record: PrimerRecord): void {
  void SecureStore.setItemAsync(KEY, JSON.stringify(record)).catch(() => undefined);
}

/** Что именно показывается сейчас. */
export interface PrimerPending {
  trigger: PrimerTrigger;
}

interface PushPrimerState {
  record: PrimerRecord | null; // null — ещё не прочитали с диска
  /** Что показать прямо сейчас. `null` — ничего. Хост (`PushPrimerHost`) слушает это поле. */
  pending: PrimerPending | null;
  hydrate: () => Promise<void>;
  /** Попросить показ. Возвращает, случится ли он. Тяжёлое решение принимает `decidePrimer`. */
  consider: (trigger: PrimerTrigger, ctx: PrimerContext) => boolean;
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

  consider: (trigger, ctx) => {
    const record = get().record;
    // Ещё не прочитали диск — молчим и не считаем это отказом: `hydrate` вызывается на старте, а
    // повторный триггер придёт. Показать «на всякий случай» здесь хуже: это сожгло бы
    // единственную попытку у того, кто уже отказал.
    if (!record) return false;
    if (get().pending) return false;
    if (!decidePrimer(record, ctx, trigger)) return false;
    set({ pending: { trigger } });
    return true;
  },

  markShown: () => {
    const record = get().record ?? EMPTY_RECORD;
    const next: PrimerRecord = {
      ...record,
      shownCount: record.shownCount + 1,
      lastShownAt: Date.now(),
      likeShown: record.likeShown || get().pending?.trigger === 'today_first_like',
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
    // «Не сейчас» — тоже исход: без него доли по поводу не сходятся к показам (гейт удержания).
    if (outcome === 'postponed') {
      track('client:push_primer_later', { trigger: get().pending?.trigger ?? 'unknown' });
    }
    set({ record: next, pending: null });
    save(next);
  },

  clearPending: () => set({ pending: null }),
}));
