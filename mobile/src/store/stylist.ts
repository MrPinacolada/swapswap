/**
 * Нить на телефоне (волна 4, `18-wave4-spec.md` 6.3): переписка, очередь неотправленного, лимит,
 * быстрые вопросы и шаги ответа из сокета.
 *
 * - Последние 50 сообщений лежат на телефоне: без связи переписка видна из кэша (12л), роза на
 *   «Стиле» рисует последнюю реплику сразу.
 * - Вопрос без связи встаёт в очередь «Отправлю, когда будет связь» и уходит позже ТЕМ ЖЕ
 *   `client_msg_id`: сервер узнаёт повтор и не задаёт вопрос дважды и не тратит лимит дважды.
 * - Ответ по одному (1.3): следующий из очереди уходит, когда предыдущий ответ готов.
 * - Выход из аккаунта стирает всё (`clearStylist` из `signOut`): это переписка ЭТОГО человека.
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import { create } from 'zustand';

import { ApiClientError } from '../api/client';
import {
  clearStylistThread,
  getStylistThread,
  retryStylistAnswer,
  sendStylistMessage,
} from '../api/stylist';
import { reportAppMetricaOnce } from '../lib/appMetrica';
import { newInteractionId } from '../lib/feedSignals';
import { lastAnswer, mergeMessages } from '../lib/stylist';
import type {
  StylistChip,
  StylistContext,
  StylistFailure,
  StylistMessage,
  StylistQuota,
  StylistSendIn,
  StylistStep,
  StylistThread,
} from '../types/stylist';

const KEY = 'swap.stylist.v1';
const KEEP = 50;

/** Вопрос, который ещё не принят сервером. */
export interface Outgoing {
  /** Отрицательный id временного пузыря в ленте. */
  localId: number;
  body: StylistSendIn;
  /** Подпись полосы контекста — пузырь рисуется до ответа сервера. */
  context: StylistContext | null;
  photoUri: string | null;
  createdAt: string;
  /** `queued` — ждёт связи; `sending` — в полёте. */
  state: 'queued' | 'sending';
}

interface StylistState {
  messages: StylistMessage[];
  hasMore: boolean;
  quota: StylistQuota | null;
  consent: boolean;
  available: boolean;
  memory: boolean;
  /** Своих вещей в Шкафу нет (макет Д6). */
  wardrobeEmpty: boolean;
  chips: StylistChip[];
  /** Быстрые вопросы входа с «Сегодня» и из своей вещи. */
  contextChips: StylistThread['context_chips'];
  /** Сервер ответил хоть раз за сессию (иначе — кэш или пусто). */
  loaded: boolean;
  /** Первая загрузка не удалась: скелетон ждать больше нечего, чат всё равно работает. */
  loadFailed: boolean;
  /** Шаг ответа из сокета (`stylist:status`), по id ответа. */
  steps: Record<number, StylistStep>;
  outbox: Outgoing[];
  /** Последний увиденный ответ — точка на розе (6.4). */
  lastSeenId: number;
}

const EMPTY: StylistState = {
  messages: [],
  hasMore: false,
  quota: null,
  consent: true,
  available: true,
  memory: false,
  wardrobeEmpty: false,
  chips: [],
  contextChips: {},
  loaded: false,
  loadFailed: false,
  steps: {},
  outbox: [],
  lastSeenId: 0,
};

export const useStylist = create<StylistState>(() => ({ ...EMPTY }));

let generation = 0;
let open = false;
let hydrated = false;
let inflight: Promise<void> | null = null;
let localSeq = 0;

function persist(): void {
  if (!open) return;
  const { messages, outbox, lastSeenId } = useStylist.getState();
  const data = { messages: messages.slice(-KEEP), outbox, lastSeenId };
  void AsyncStorage.setItem(KEY, JSON.stringify(data)).catch(() => undefined);
}

function patch(p: Partial<StylistState>, gen: number): boolean {
  if (gen !== generation || !open) return false;
  useStylist.setState(p);
  persist();
  return true;
}

function isNetwork(e: unknown): boolean {
  return e instanceof ApiClientError && (e.code === 'network_error' || e.code === 'timeout');
}

/** Сессия этого человека началась: телефон, потом сервер (вызывается вместе с `warmStyleTab`). */
export function warmStylist(): void {
  open = true;
  void hydrateStylist().then(() => loadStylist());
}

async function hydrateStylist(): Promise<void> {
  if (hydrated) return;
  hydrated = true;
  const gen = generation;
  const raw = await AsyncStorage.getItem(KEY).catch(() => null);
  if (gen !== generation || !raw) return;
  try {
    const cached = JSON.parse(raw) as Partial<Pick<StylistState, 'messages' | 'outbox' | 'lastSeenId'>>;
    const cur = useStylist.getState();
    useStylist.setState({
      messages: cur.loaded ? cur.messages : (cached.messages ?? []),
      // Пузырь «в полёте» после перезапуска — снова в очереди: ответа о нём мы не знаем.
      outbox: cur.outbox.length
        ? cur.outbox
        : (cached.outbox ?? []).map((o) => ({ ...o, state: 'queued' as const })),
      lastSeenId: Math.max(cur.lastSeenId, cached.lastSeenId ?? 0),
    });
    localSeq = Math.min(0, ...useStylist.getState().outbox.map((o) => o.localId));
  } catch {
    // битый кэш — ждём сервер
  }
}

/** Первая страница с сервера. */
export function loadStylist(): Promise<void> {
  // Сессия Нити не открыта (1.x без 2.0 или после выхода) — в сеть не ходим.
  if (!open) return Promise.resolve();
  if (inflight) return inflight;
  const gen = generation;
  inflight = getStylistThread()
    .then((t) => {
      patch(
        {
          messages: mergeMessages([], t.messages),
          hasMore: t.has_more,
          quota: t.quota,
          consent: t.consent,
          available: t.available,
          memory: t.memory,
          wardrobeEmpty: t.wardrobe_empty ?? false,
          chips: t.chips,
          contextChips: t.context_chips ?? {},
          loaded: true,
          loadFailed: false,
        },
        gen,
      );
      void flushStylist();
    })
    .catch(() => {
      patch({ loadFailed: true }, gen);
    })
    .finally(() => {
      inflight = null;
    });
  return inflight;
}

/** Догрузка после последнего известного (фокус экрана, переподключение сокета, 6.5). */
export async function catchUpStylist(): Promise<void> {
  if (!open) return;
  const gen = generation;
  const cur = useStylist.getState();
  if (!cur.loaded) return loadStylist();
  const known = cur.messages.filter((m) => m.id > 0);
  const after = known.length ? known[known.length - 1]!.id : 0;
  // Ответы «в работе» перечитываем тоже: их статус мог смениться, пока сокета не было.
  const waiting = known.filter((m) => m.status === 'queued' || m.status === 'answering');
  const since = waiting.length ? Math.min(after, waiting[0]!.id - 1) : after;
  try {
    const t = await getStylistThread({ after_id: since });
    patch(
      {
        messages: mergeMessages(useStylist.getState().messages, t.messages),
        quota: t.quota,
        consent: t.consent,
        available: t.available,
        memory: t.memory,
        wardrobeEmpty: t.wardrobe_empty ?? false,
        chips: t.chips,
        contextChips: t.context_chips ?? {},
      },
      gen,
    );
    void flushStylist();
  } catch {
    // нет связи — останемся на кэше
  }
}

/** Страница раньше (прокрутка вверх). */
export async function loadOlderStylist(): Promise<void> {
  const gen = generation;
  const cur = useStylist.getState();
  const first = cur.messages.find((m) => m.id > 0);
  if (!cur.hasMore || !first) return;
  try {
    const t = await getStylistThread({ before_id: first.id });
    patch({ messages: mergeMessages(useStylist.getState().messages, t.messages), hasMore: t.has_more }, gen);
  } catch {
    // попробуем на следующей прокрутке
  }
}

export interface SendInput {
  text?: string;
  chipId?: string;
  chipLabel?: string;
  context?: StylistContext | null;
  photoId?: string;
  photoUri?: string | null;
}

/** Вопрос: временный пузырь сразу, отправка — в порядке очереди. */
export function sendStylist(input: SendInput): void {
  const cur = useStylist.getState();
  localSeq -= 1;
  const out: Outgoing = {
    localId: localSeq,
    body: {
      client_msg_id: newInteractionId(),
      text: input.text ?? null,
      chip_id: input.chipId ?? null,
      // `collage` ставит только сервер (вход по мудборду): клиент его не шлёт.
      context:
        input.context && input.context.kind !== 'collage' ? { kind: input.context.kind, id: input.context.id } : null,
      photo_id: input.photoId ?? null,
    },
    context: input.context ?? null,
    photoUri: input.photoUri ?? null,
    createdAt: new Date().toISOString(),
    state: 'queued',
  };
  if (!open) return;
  useStylist.setState({ outbox: [...cur.outbox, out] });
  persist();
  void flushStylist();
}

/** Временный пузырь вопроса из очереди — тот же вид, что у принятого. */
export function outgoingMessage(o: Outgoing, chipLabel?: string): StylistMessage {
  return {
    id: o.localId,
    author: 'user',
    kind: 'text',
    status: 'done',
    text: o.body.text ?? chipLabel ?? null,
    created_at: o.createdAt,
    reply_to: null,
    context: o.context,
    photo_url: o.photoUri,
    photo_gone: false,
    looks: [],
    shop_line: null,
    chips: [],
    failure: null,
    reported: false,
  };
}

export type SendError = { code: string; message: string; text?: string };
let onSendError: ((e: SendError) => void) | null = null;

/** Экран подписывается на отказы сервера (409, 429, 503…): тост с понятным текстом. */
export function setStylistSendErrorHandler(handler: ((e: SendError) => void) | null): void {
  onSendError = handler;
}

let flushing = false;

/** Отправить первый вопрос из очереди, если ответ сейчас не в работе. */
export async function flushStylist(): Promise<void> {
  if (flushing || !open) return;
  const gen = generation;
  const st = useStylist.getState();
  const next = st.outbox[0];
  if (!next) return;
  const busy = st.messages.some((m) => m.author === 'nit' && (m.status === 'queued' || m.status === 'answering'));
  if (busy) return;
  flushing = true;
  useStylist.setState({
    outbox: st.outbox.map((o) => (o.localId === next.localId ? { ...o, state: 'sending' } : o)),
  });
  try {
    const res = await sendStylistMessage(next.body);
    if (gen !== generation) return;
    const now = useStylist.getState();
    // Быстрый вопрос отвечается сразу, без сокета.
    if (res.answer.status === 'done') reportAppMetricaOnce('first_ask');
    patch(
      {
        messages: mergeMessages(now.messages, [res.question, res.answer]),
        outbox: now.outbox.filter((o) => o.localId !== next.localId),
      },
      gen,
    );
  } catch (e) {
    if (gen !== generation) return;
    const now = useStylist.getState();
    if (isNetwork(e)) {
      patch(
        { outbox: now.outbox.map((o) => (o.localId === next.localId ? { ...o, state: 'queued' } : o)) },
        gen,
      );
    } else {
      // Отказ сервера — вопрос снимаем, текст возвращаем экрану тостом.
      patch({ outbox: now.outbox.filter((o) => o.localId !== next.localId) }, gen);
      if (e instanceof ApiClientError) {
        if (e.code === 'stylist_consent') patch({ consent: false }, gen);
        onSendError?.({ code: e.code, message: e.message, text: next.body.text ?? undefined });
      }
    }
  } finally {
    flushing = false;
  }
}

/** Убрать вопрос из очереди до отправки (долгое нажатие на пузырь «Отправлю, когда…»). */
export function dropOutgoing(localId: number): void {
  const st = useStylist.getState();
  useStylist.setState({ outbox: st.outbox.filter((o) => o.localId !== localId) });
  persist();
}

export async function retryStylist(answerId: number): Promise<void> {
  const gen = generation;
  try {
    const msg = await retryStylistAnswer(answerId);
    patch({ messages: mergeMessages(useStylist.getState().messages, [msg]) }, gen);
  } catch (e) {
    if (e instanceof ApiClientError) onSendError?.({ code: e.code, message: e.message });
  }
}

// ── сокет (6.5) ──────────────────────────────────────────────────────────────────────────────

export function applyStylistAnswer(msg: StylistMessage): void {
  const gen = generation;
  const st = useStylist.getState();
  const steps = { ...st.steps };
  delete steps[msg.id];
  // SPEC-0-1, 1.6: первый вопрос Нити получил ответ — активация для трекеров, раз на устройство.
  if (msg.status === 'done') reportAppMetricaOnce('first_ask');
  if (patch({ messages: mergeMessages(st.messages, [msg]), steps }, gen)) {
    // Лимит мог измениться — тихо перечитаем, и следующий из очереди уходит.
    void catchUpStylist();
  }
}

export function applyStylistStatus(answerId: number, step: StylistStep): void {
  const st = useStylist.getState();
  if (!open) return;
  useStylist.setState({
    steps: { ...st.steps, [answerId]: step },
    messages: st.messages.map((m) => (m.id === answerId && m.status === 'queued' ? { ...m, status: 'answering' } : m)),
  });
}

export function applyStylistFailed(answerId: number, reason: StylistFailure): void {
  const gen = generation;
  const st = useStylist.getState();
  patch(
    {
      messages: st.messages.map((m) => (m.id === answerId ? { ...m, status: 'failed', failure: reason } : m)),
      consent: reason === 'consent' ? false : st.consent,
    },
    gen,
  );
  void flushStylist();
}

/** Ответ на месте: реакция, жалоба (сервер вернул новое состояние образа). */
export function replaceStylistMessage(msg: StylistMessage): void {
  patch({ messages: mergeMessages(useStylist.getState().messages, [msg]) }, generation);
}

/** Экран Нити открыт — ответы увидены, точка на розе гаснет. */
export function markStylistSeen(): void {
  const last = lastAnswer(useStylist.getState().messages);
  if (last && last.id > useStylist.getState().lastSeenId) patch({ lastSeenId: last.id }, generation);
}

/** «Очистить переписку» (12м): на сервере и здесь. */
export async function clearStylistConversation(): Promise<void> {
  const gen = generation;
  await clearStylistThread();
  patch({ messages: [], hasMore: false, memory: false, steps: {}, outbox: [], lastSeenId: 0 }, gen);
}

/** Выход из аккаунта: переписка ЭТОГО человека следующему на устройстве не видна. */
export function clearStylist(): void {
  generation += 1;
  open = false;
  hydrated = false;
  inflight = null;
  flushing = false;
  localSeq = 0;
  useStylist.setState({ ...EMPTY });
  void AsyncStorage.removeItem(KEY).catch(() => undefined);
}
