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
/** `banner` — не момент воронки, а явный тап человека по плашке над лентой. Он отличается от
 *  остальных тем, что не спрашивает разрешения у политики показов: человек сам попросил. */
export type PrimerTrigger =
  | 'first_item'
  | 'first_request'
  | 'second_chance'
  | 'banner'
  // SWAP 2.0 (`08-wave1-spec.md` §3, П1): ожидание примерки входа, «пришлю, когда образ готов».
  | 'onboarding_wait'
  // Волна 5 (П2): ожидание коллажа мудборда — на M10′ или по «Потом».
  | 'mood_build';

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
 * 1. собирать нечего — разрешение ОС уже выдано (согласие после объединения берётся на
 *    регистрации, и отдельно спрашивать его тут нечего);
 * 2. ОС больше не покажет диалог (`denied`) → шторка ничего не изменит, поможет только переход в
 *    системные настройки, а это отдельная поверхность (плашка над лентой);
 * 3. исход уже терминальный;
 * 4. лимит показов за жизнь;
 * 5. правила конкретного триггера.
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

/**
 * Что именно показывается сейчас.
 *
 * `source` разделяет два разных события, которые раньше были одним. `auto` — мы сами выбрали
 * момент, и такой показ живёт по правилам: считается в лимит, пишет исход, может стать
 * терминальным. `user` — человек тапнул по плашке и попросил сам; такой показ НИЧЕГО не пишет на
 * диск. Иначе три тапа по плашке сожгли бы лимит авто-показов, а закрытие шторки свайпом записало
 * бы «postponed» тому, кто вообще-то пытался включить.
 */
export interface PrimerPending {
  trigger: PrimerTrigger;
  role: PrimerRole;
  source: 'auto' | 'user';
}

interface PushPrimerState {
  record: PrimerRecord | null; // null — ещё не прочитали с диска
  /** Что показать прямо сейчас. `null` — ничего. Хост (`PushPrimerHost`) слушает это поле. */
  pending: PrimerPending | null;
  hydrate: () => Promise<void>;
  /** Попросить показ. Возвращает, случится ли он. Тяжёлое решение принимает `decidePrimer`. */
  consider: (trigger: PrimerTrigger, role: PrimerRole, ctx: PrimerContext) => boolean;
  /**
   * Показ ПО ПРОСЬБЕ ЧЕЛОВЕКА (тап по плашке над лентой). Мимо `decidePrimer` намеренно: та
   * функция решает, уместно ли ЛЕЗТЬ к человеку самим, а здесь он попросил. Лимит показов,
   * терминальный исход и 30-дневная пауза к этому отношения не имеют — иначе единственная
   * поверхность починки оказалась бы заперта тем же счётчиком, из-за которого её и построили.
   *
   * Единственное, чего `demand` не умеет: поднять системный диалог там, где ОС его больше не
   * покажет (`denied`). Этот случай ведёт в системные настройки и до шторки не доходит.
   */
  demand: (role: PrimerRole, ctx: { permission: PushPermission }) => boolean;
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
    set({ pending: { trigger, role, source: 'auto' } });
    return true;
  },

  demand: (role, ctx) => {
    if (get().pending) return false;
    if (ctx.permission === 'denied') return false; // диалога не будет, помогут только настройки
    if (ctx.permission === 'granted') return false; // всё уже включено — показывать нечего
    set({ pending: { trigger: 'banner', role, source: 'user' } });
    return true;
  },

  markShown: () => {
    // Показ по просьбе человека не пишется на диск вовсе: он не тратит лимит и не двигает
    // 30-дневную паузу. В телеметрию он при этом попадает — знаменатель grant-rate обязан
    // считать все показы, иначе доля гранта завышается ровно на самые осознанные из них.
    if (get().pending?.source === 'user') {
      track('client:push_primer_shown', { trigger: 'banner' });
      return;
    }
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
    // См. `markShown`: у показа по просьбе человека исход не записывается. Записать «granted»
    // значило бы сделать состояние терминальным (праймер больше не вернётся) на основании того,
    // что человек один раз тапнул плашку — а плашка на то и плашка, что висит, пока не работает.
    if (get().pending?.source === 'user') {
      set({ pending: null });
      return;
    }
    const record = get().record ?? EMPTY_RECORD;
    const next: PrimerRecord = { ...record, outcome };
    set({ record: next, pending: null });
    save(next);
  },

  clearPending: () => set({ pending: null }),
}));
