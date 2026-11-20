import { create } from 'zustand';

import { ApiClientError } from '../api/client';
import { getMood4, putMood4Answers } from '../api/style';
import { applyPatch, mergePatches, newOrder } from '../lib/mood4';
import type { Mood4Patch, Mood4State } from '../types/style';

/**
 * Анкета v4 — одна на вход и вкладку «Стиль» (SPEC мудборда v4, шаг 7). Правда — сервер
 * (`GET /style/v4`); правка сразу ложится на экран и уходит пакетом через `SAVE_MS`. Не дошла —
 * копится и уходит со следующей правкой или на `flush()` перед переходом шага.
 */
const SAVE_MS = 500;

interface Mood4Store {
  state: Mood4State | null;
  failed: boolean;
  /** Последняя отправка не дошла (сеть) — экран может подсказать, ответы целы на телефоне. */
  unsaved: boolean;
  /** Сервер отверг значение (422): текст для тоста. */
  rejected: string | null;
  load: () => Promise<Mood4State | null>;
  patch: (p: Mood4Patch) => void;
  /** Дождаться отправки накопленного. `false` — не дошло. */
  flush: () => Promise<boolean>;
  setState: (st: Mood4State) => void;
  clearRejected: () => void;
}

let pending: Mood4Patch | null = null;
let timer: ReturnType<typeof setTimeout> | null = null;
let inflight: Promise<boolean> | null = null;

export const useMood4 = create<Mood4Store>((set, get) => {
  const send = async (): Promise<boolean> => {
    if (timer) {
      clearTimeout(timer);
      timer = null;
    }
    if (inflight) await inflight;
    if (!pending) return true;
    const body = pending;
    pending = null;
    inflight = putMood4Answers(body)
      .then((st) => {
        // Пока летело, могли прийти новые правки: поверх ответа сервера кладём их же.
        const merged = pending ? { ...st, answers: applyPatch(st.answers, pending) } : st;
        set({ state: merged, unsaved: false });
        return true;
      })
      .catch((e: unknown) => {
        if (e instanceof ApiClientError && e.status === 422) {
          // Значение не принято (текст с телефоном, рост вне пределов): правку не повторяем.
          set({ rejected: e.message });
          void get().load();
          return false;
        }
        pending = pending ? mergePatches(body, pending) : body;
        set({ unsaved: true });
        return false;
      })
      .finally(() => {
        inflight = null;
      });
    return inflight;
  };

  return {
    state: null,
    failed: false,
    unsaved: false,
    rejected: null,
    load: async () => {
      try {
        let st = await getMood4();
        if (pending) st = { ...st, answers: applyPatch(st.answers, pending) };
        set({ state: st, failed: false });
        // Первый заход: порядок ставится один раз, дальше — её порядок с любого устройства.
        if (!st.answers.order.length) get().patch({ order: newOrder(st.catalog) });
        return get().state;
      } catch {
        set({ failed: true });
        return null;
      }
    },
    patch: (p) => {
      const st = get().state;
      if (!st) return;
      set({ state: { ...st, answers: applyPatch(st.answers, p) } });
      pending = pending ? mergePatches(pending, p) : p;
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => void send(), SAVE_MS);
    },
    flush: send,
    setState: (st) => set({ state: pending ? { ...st, answers: applyPatch(st.answers, pending) } : st }),
    clearRejected: () => set({ rejected: null }),
  };
});

/** Выход из аккаунта: чужие ответы на телефоне не держим. */
export function resetMood4(): void {
  pending = null;
  if (timer) clearTimeout(timer);
  timer = null;
  useMood4.setState({ state: null, failed: false, unsaved: false, rejected: null });
}
