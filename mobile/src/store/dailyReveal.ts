import AsyncStorage from '@react-native-async-storage/async-storage';
import { create } from 'zustand';

import { getDailySlate, markDailyLookRevealed } from '../api/wardrobe';
import { markUninvitedShown, uninvitedGapPassed } from '../lib/uninvitedGap';
import { weatherLine } from '../lib/weather';
import type { WeatherBadge } from '../types/wardrobe';

const FATIGUE_KEY = 'swap.dailyLook.fatigue';

/** Сколько молчаливых закрытий подряд считаем отказом. */
const GIVE_UP_AFTER = 3;
/** На сколько дней замолкаем после отказа. */
const MUTE_DAYS = 7;

/**
 * D-120: полноэкранный показ образа дня.
 *
 * ЧТО ЭТО И ПОЧЕМУ НЕ ЦЕРЕМОНИЯ. Раз в сутки человеку показывается его собственный образ,
 * отрисованный на фигуре, с одним действием — забрать его себе. Это ПРЕДЛОЖЕНИЕ, а не награда:
 * человек ничего не совершил, мы сами принесли. Поэтому здесь нет грамматики праздника
 * (`SignatureMomentHost`) и, что важнее, нет `haptics.moment()` — он закреплён за двумя
 * социальными пиками воронки, и третий повод обесценил бы оба.
 *
 * КТО РЕШАЕТ, ПОКАЗЫВАТЬ ЛИ. Сервер, полем `reveal`: условий три (образ есть, кадр дошёл, сегодня
 * ещё не показывали), и вторая их копия здесь неизбежно разъехалась бы с первой. Про согласие на
 * трансграничную передачу отдельного условия нет и быть не может: на стоковой фигуре оно вообще не
 * требуется (D-122), а там, где требуется, без него не было бы и кадра — то есть второе условие
 * уже всё сказало.
 *
 * ЧТО РЕШАЕТ КЛИЕНТ. Только усталость: закрыл три раза подряд, не нажав кнопку, — молчим неделю.
 * Это про поведение на конкретном устройстве, а не про данные, поэтому AsyncStorage, а не колонка.
 * Потерялось при переустановке — худшее, что случится, это один лишний показ.
 *
 * ЧАСТОТА САМООГРАНИЧЕНА и без нас: образ дня не повторяется, а когда свежие составы кончились,
 * слейт приходит пустым. Шкаф из двух составов даёт два показа и двенадцать дней тишины.
 */
export interface RevealCard {
  lookId: number;
  url: string;
  title: string | null;
  /** «Сейчас +15° · облачно» — тот же текст, что в ленте; собирается здесь, чтобы экран не знал
   *  про словарь погоды. */
  weather: string | null;
  badge: WeatherBadge | null;
  /** B-77 этап 2: образ собран МИМО погоды — экран подписывает это сам, независимо от баджа
   *  (тот пересчитывается по текущей погоде и может честно молчать «в этом норм»). */
  offWeather: boolean;
  /** Полоса уместности off_weather-образа; null — полосы нет, подпись generic по флагу. */
  comfortBand: { min_c: number | null; max_c: number | null } | null;
  /** Образ уже сохранён к себе: кнопка тогда не предлагает сохранить ещё раз. */
  saved: boolean;
  /** Дата слейта (YYYY-MM-DD). Экран ротирует по ней заголовок — ежедневный показ с одной
   *  зашитой строкой первым превращается в фон, который закрывают не глядя (гейт 2026-08-26). */
  date: string;
  /** Фото вещей, из которых собран образ (до трёх). Доказательство «это ТВОИ вещи»: рендер на
   *  фигуре сам по себе легко принять за сток из каталога, а весь смысл предложения — в том, что
   *  оно собрано из уже лежащего в шкафу. */
  items: string[];
  /** Монотонный ключ: хост по нему заново проигрывает вход и хаптику. */
  key: number;
}

interface Fatigue {
  streak: number;
  mutedUntil: string | null; // YYYY-MM-DD
}

interface DailyRevealState {
  card: RevealCard | null;
  /** Слейт запрошен, но ответа ещё нет. Нужен не этому экрану, а соседям по полноэкранному месту:
   *  анонс образа дня (D-125) решает, показываться ли, на монтировании ленты — то есть пока этот
   *  запрос в полёте. Без флага он занял бы место первым, потратил свою единственную за жизнь
   *  отметку, и карточка образа легла бы сверху. Читается через `store/fullScreen.ts`. */
  checking: boolean;
  /** Спросить сервер и показать, если он разрешил. Зовётся с ленты: на её монтировании и на
   *  возвращении приложения из фона — там же, где это делает анонс офлайн-свопа. Никогда посреди
   *  жеста и никогда поверх другого потока. */
  check: () => Promise<void>;
  /** Закрыл, ничего не нажав. Копит отказ. */
  dismiss: () => void;
  /** Нажал кнопку. Отказы обнуляются: человек ответил, а не отмахнулся. */
  taken: () => void;
}

let seq = 0;

function today(): string {
  return new Date().toISOString().slice(0, 10);
}

async function readFatigue(): Promise<Fatigue> {
  try {
    const raw = await AsyncStorage.getItem(FATIGUE_KEY);
    if (!raw) return { streak: 0, mutedUntil: null };
    const parsed = JSON.parse(raw) as Partial<Fatigue>;
    return {
      streak: typeof parsed.streak === 'number' ? parsed.streak : 0,
      mutedUntil: typeof parsed.mutedUntil === 'string' ? parsed.mutedUntil : null,
    };
  } catch {
    // Битое значение — не повод молчать вечно: считаем, что отказов не было.
    return { streak: 0, mutedUntil: null };
  }
}

function writeFatigue(f: Fatigue): void {
  void AsyncStorage.setItem(FATIGUE_KEY, JSON.stringify(f)).catch(() => undefined);
}

export const useDailyReveal = create<DailyRevealState>((set, get) => ({
  card: null,
  checking: false,

  check: async () => {
    if (get().card != null || get().checking) return; // уже на экране или уже спрашиваем
    // Флаг держим на весь поход в сеть и снимаем в finally — после того, как карточка уже
    // проставлена, чтобы у соседей не было кадра «запроса нет и экрана ещё нет».
    set({ checking: true });
    try {
      const fatigue = await readFatigue();
      if (fatigue.mutedUntil != null && today() <= fatigue.mutedUntil) return;
      // Час после прошлого непрошеного полноэкранного (owner 2026-08-27). Проверяем ЗДЕСЬ, а не
      // раньше: отметка о показе ставится только когда карточка появилась, поэтому отложенный
      // показ не пропадает — он всплывёт при следующем поводе в тот же день.
      if (!uninvitedGapPassed()) return;

      let slate;
      try {
        slate = await getDailySlate();
      } catch {
        return; // сеть моргнула — просто не показываем, это не ошибка для человека
      }
      const look = slate.looks[0];
      if (slate.reveal !== true || look?.tryon_result_url == null) return;

      seq += 1;
      set({
        card: {
          lookId: look.id,
          url: look.tryon_result_url,
          title: look.title,
          weather:
            slate.weather != null
              ? weatherLine(slate.weather.feels_like_c, slate.weather.condition)
              : null,
          badge: look.weather_badge ?? null,
          offWeather: look.off_weather === true,
          comfortBand: look.comfort_band ?? null,
          saved: look.saved === true,
          date: slate.date,
          items: look.items
            .map((li) => li.item.photo)
            .filter((u) => u.length > 0)
            .slice(0, 3),
          key: seq,
        },
      });
      markUninvitedShown();
      // Отметка ставится ПОСЛЕ того, как экран действительно появился. На выдаче слейта её ставить
      // нельзя: слейт запрашивается и при обычном заходе в гардероб, и единственный за сутки показ
      // сгорал бы, ни разу не показавшись.
      void markDailyLookRevealed().catch(() => undefined);
    } finally {
      set({ checking: false });
    }
  },

  dismiss: () => {
    set({ card: null });
    void readFatigue().then((f) => {
      const streak = f.streak + 1;
      writeFatigue(
        streak >= GIVE_UP_AFTER
          ? { streak: 0, mutedUntil: addDays(today(), MUTE_DAYS) }
          : { streak, mutedUntil: null },
      );
    });
  },

  taken: () => {
    set({ card: null });
    writeFatigue({ streak: 0, mutedUntil: null });
  },
}));

function addDays(iso: string, days: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}
