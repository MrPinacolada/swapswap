/**
 * Вкладка «Стиль» без мигания состояний (владелец 21.10: «видно, как дёргаются стейты»).
 *
 * Мудборд (`GET /style`) и карта знака (`GET /stars/card`) живут здесь, а не в экране:
 * - грузятся сразу при входе в приложение (`TabNavigator2`), вкладка открывается уже с данными;
 * - последнее известное лежит на телефоне: холодный старт рисует его сразу и тихо обновляет;
 * - экраны, которые меняют мудборд или знак, кладут свежее сюда — вкладка не показывает старое
 *   на кадр после возврата;
 * - выход из аккаунта стирает всё (`clearStyleTab` из `signOut`): это данные ЭТОГО человека.
 *
 * `null` — «ещё не знаем» (вкладка рисует заглушку той же формы), `'none'` — знака нет.
 *
 * Коллаж мудборда (волна 5) — тоже здесь, но только в памяти: ссылка на картинку подписанная и
 * живёт минуты, на телефон её писать незачем. `'off'` — коллаж выключен на сервере (404).
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import { create } from 'zustand';

import { ApiClientError } from '../api/client';
import { getCollage, getStarsCard, getStyle } from '../api/style';
import type { StarsCard, StyleCollageState, StyleState } from '../types/style';

const KEY = 'swap.style_tab.v1';
/** Прежний кэш карты знака (до 21.10) — стирается вместе с новым. */
const OLD_CARD_KEY = 'swap.stars_card.v1';

export type StarsSlot = StarsCard | 'none';
export type CollageSlot = StyleCollageState | 'off';

interface StyleTabState {
  style: StyleState | null;
  stars: StarsSlot | null;
  collage: CollageSlot | null;
  setStyle: (style: StyleState) => void;
  setStars: (stars: StarsSlot) => void;
  refresh: () => Promise<void>;
}

let inflight: Promise<void> | null = null;
/** Растёт на выходе из аккаунта: поздний ответ прошлого аккаунта не ложится в стор. */
let generation = 0;
let hydrated = false;
/** Сессия открыта: прогрев на входе открывает, выход закрывает. Данные, пришедшие после выхода, не
 *  принимаются и на телефон не пишутся (security 21.10, L-5). */
let open = false;

function persist(): void {
  const { style, stars } = useStyleTab.getState();
  void AsyncStorage.setItem(KEY, JSON.stringify({ style, stars })).catch(() => undefined);
}

export const useStyleTab = create<StyleTabState>((set) => ({
  style: null,
  stars: null,
  collage: null,
  setStyle: (style) => {
    if (!open) return;
    set({ style });
    persist();
  },
  setStars: (stars) => {
    if (!open) return;
    set({ stars });
    persist();
  },
  refresh: () => {
    if (inflight) return inflight;
    const gen = generation;
    inflight = Promise.allSettled([getStyle(), getStarsCard(), getCollage()])
      .then(([style, card, collage]) => {
        if (gen !== generation) return;
        const patch: Partial<Pick<StyleTabState, 'style' | 'stars'>> = {};
        if (style.status === 'fulfilled') patch.style = style.value;
        if (card.status === 'fulfilled') patch.stars = card.value;
        else if (card.reason instanceof ApiClientError && card.reason.code === 'no_sign') patch.stars = 'none';
        if (collage.status === 'fulfilled') set({ collage: collage.value });
        else if (collage.reason instanceof ApiClientError && collage.reason.status === 404) set({ collage: 'off' });
        if (Object.keys(patch).length) {
          set(patch);
          persist();
        }
      })
      .finally(() => {
        inflight = null;
      });
    return inflight;
  },
}));

/** Последнее известное с телефона — один раз за сессию, не поверх уже пришедшего с сервера. */
export async function hydrateStyleTab(): Promise<void> {
  if (hydrated) return;
  hydrated = true;
  const gen = generation;
  const raw = await AsyncStorage.getItem(KEY).catch(() => null);
  if (gen !== generation || !raw) return;
  try {
    const cached = JSON.parse(raw) as { style?: StyleState | null; stars?: StarsSlot | null };
    const cur = useStyleTab.getState();
    useStyleTab.setState({
      style: cur.style ?? cached.style ?? null,
      stars: cur.stars ?? cached.stars ?? null,
    });
  } catch {
    // битый кэш — просто ждём сервер
  }
}

/** Прогрев на входе в приложение: сначала телефон, затем сервер. */
/** Сессия этого человека началась: стор принимает данные. */
export function openStyleTab(): void {
  open = true;
}

export function warmStyleTab(): void {
  openStyleTab();
  void hydrateStyleTab().then(() => useStyleTab.getState().refresh());
}

export function clearStyleTab(): void {
  generation += 1;
  inflight = null;
  hydrated = false;
  open = false;
  useStyleTab.setState({ style: null, stars: null, collage: null });
  for (const key of [KEY, OLD_CARD_KEY]) void AsyncStorage.removeItem(key).catch(() => undefined);
}
