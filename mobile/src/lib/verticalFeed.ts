/**
 * Сигналы вертикальной ленты магазинов 2.0 (`11-wave2-spec.md` 5.2, `04-feed-vertical-signals.md`
 * §4–§5). Чистый модуль: экран сообщает «вещь стала видна / ушла / пауза / плюс / крестик», модуль
 * считает время на экране и решает, что и когда отправить.
 *
 * - Время на экране — пока вещь видна ≥ 80 % и экран не на паузе (фон, шторка перехода, поиск,
 *   примерка, «Похожие»).
 * - Пролистнула (на экране ≥ 0,5 с) — скип `gesture = scroll` с полями внимания и скоростью жеста.
 *   Отправка отложена: когда вещь ушла на две позиции или по `flush` (уход из ленты, фон, перед
 *   следующей страницей). Вернулась до отправки — та же строка (`returns`).
 * - Пролёт быстрее 0,5 с и повторный проход после отправки — строка просмотров (`shop_views`).
 * - По вещи с плюсом (сердце, «В шкаф», шторка, «Примерить», «Похожие») и по скрытой крестиком
 *   скипа нет; показ с плюсом без сердца — строка просмотров.
 * - Дедуп по (вещь, сессия): одна вещь — одно решение-пролистывание за сессию.
 */

import { blurhashBandColor } from './bandLuma';

/** Ниже — пролёт, а не решение (04 §3 таблица). */
export const SCROLL_MIN_MS = 500;
/** Через сколько позиций вниз отправляется отложенный скип. */
export const SEND_DISTANCE = 2;
/** Скорость жеста, с которой уход считается фликом, а не медленным протягом (pt/с). */
export const FLICK_PT_S = 1200;
/** Серверный потолок скорости (`EXIT_V_MAX`). */
export const EXIT_V_MAX = 20_000;

export type PlusKind = 'heart' | 'other';

export interface ViewRecord {
  id: number;
  /** Индекс в списке ленты. */
  index: number;
  /** Номер показа в сессии (`session_seq`) — с первого появления. */
  seq: number;
  firstDwell: number | null;
  totalMs: number;
  returns: number;
  visibleSince: number | null;
  exitV: number | null;
  plus: PlusKind | null;
  dismissed: boolean;
  skipSent: boolean;
  /** Строка просмотров уже ушла (пролёт / показ с плюсом без сердца). */
  viewLogged: boolean;
  /** Сколько возвратов после отправки уже записано строкой просмотров. */
  returnsLogged: number;
}

export interface Due {
  skips: ViewRecord[];
  views: ViewRecord[];
}

/** Скорость отпускания из `onScrollEndDrag` в pt/с. iOS отдаёт pt/мс, Android — px/мс. */
export function exitVelocity(raw: number | undefined, os: string, pixelRatio: number): number | null {
  if (raw == null || !Number.isFinite(raw)) return null;
  const ptMs = os === 'android' ? Math.abs(raw) / Math.max(pixelRatio, 1) : Math.abs(raw);
  return Math.min(Math.round(ptMs * 1000), EXIT_V_MAX);
}

export function exitKind(v: number | null): 'drag' | 'flick' | null {
  if (v == null) return null;
  return v >= FLICK_PT_S ? 'flick' : 'drag';
}

export class ViewTracker {
  private readonly recs = new Map<number, ViewRecord>();
  private current: number | null = null;
  private paused = false;

  constructor(private readonly nextSeq: () => number) {}

  get(id: number): ViewRecord | undefined {
    return this.recs.get(id);
  }

  /** Вещь стала видна ≥ 80 % (и стала текущей). Прошлая текущая уходит. */
  show(id: number, index: number, now: number): void {
    if (this.current === id) return;
    this.hide(now);
    let rec = this.recs.get(id);
    if (!rec) {
      rec = {
        id,
        index,
        seq: this.nextSeq(),
        firstDwell: null,
        totalMs: 0,
        returns: 0,
        visibleSince: null,
        exitV: null,
        plus: null,
        dismissed: false,
        skipSent: false,
        viewLogged: false,
        returnsLogged: 0,
      };
      this.recs.set(id, rec);
    } else {
      rec.returns += 1;
      rec.index = index;
    }
    this.current = id;
    rec.visibleSince = this.paused ? null : now;
  }

  /** Текущая вещь ушла с экрана. */
  hide(now: number): void {
    if (this.current == null) return;
    const rec = this.recs.get(this.current);
    if (rec) this.stop(rec, now);
    this.current = null;
  }

  setPaused(paused: boolean, now: number): void {
    if (paused === this.paused) return;
    this.paused = paused;
    const rec = this.current != null ? this.recs.get(this.current) : undefined;
    if (!rec) return;
    if (paused) this.stop(rec, now);
    else rec.visibleSince = now;
  }

  /** Скорость жеста, унёсшего вещь (для веса пролистывания по скорости, решение 20.10). */
  noteExit(id: number, v: number | null): void {
    const rec = this.recs.get(id);
    if (rec && v != null) rec.exitV = v;
  }

  markPlus(id: number, kind: PlusKind): void {
    const rec = this.recs.get(id);
    if (!rec) return;
    // Сердце сильнее прочих плюсов: строка решения уже есть, просмотр писать незачем.
    if (rec.plus !== 'heart') rec.plus = kind;
  }

  markDismissed(id: number, dismissed: boolean): void {
    const rec = this.recs.get(id);
    if (rec) rec.dismissed = dismissed;
  }

  /** Время на экране к моменту `now` (с идущим отрезком). */
  dwell(id: number, now: number): { first: number; total: number } | null {
    const rec = this.recs.get(id);
    if (!rec) return null;
    const live = rec.visibleSince != null ? now - rec.visibleSince : 0;
    return { first: rec.firstDwell ?? live, total: rec.totalMs + live };
  }

  /** Что пора отправить. `currentIndex` — индекс текущей вещи; `force` — всё (уход, фон, смена
   *  режима); `keepCurrent` с `force` — всё, кроме вещи на экране (перед следующей страницей: её
   *  ещё могут отметить, 5.2). */
  due(currentIndex: number, force: boolean, keepCurrent = false): Due {
    const out: Due = { skips: [], views: [] };
    for (const rec of this.recs.values()) {
      if (rec.id === this.current && (!force || keepCurrent)) continue;
      const farEnough = force || rec.index <= currentIndex - SEND_DISTANCE;
      if (rec.dismissed || rec.plus === 'heart') continue;
      if (rec.plus === 'other') {
        if (!rec.viewLogged) {
          rec.viewLogged = true;
          out.views.push(rec);
        }
        continue;
      }
      if (rec.skipSent) {
        if (rec.returns > rec.returnsLogged && rec.id !== this.current) {
          rec.returnsLogged = rec.returns;
          out.views.push(rec);
        }
        continue;
      }
      if (rec.totalMs >= SCROLL_MIN_MS) {
        if (farEnough) {
          rec.skipSent = true;
          out.skips.push(rec);
        }
      } else if (rec.totalMs > 0 && !rec.viewLogged && rec.id !== this.current && farEnough) {
        rec.viewLogged = true;
        out.views.push(rec);
      }
    }
    return out;
  }

  /** Уход из выдачи (смена режима, уход из ленты): всё, как при `force`, но вещь на экране —
   *  просмотром, а не пропуском. С неё уходят в «Похожие» и поиск, это интерес; а без строки её
   *  время на экране пропадало вместе с `reset` (перепроверка 26.10). */
  leave(currentIndex: number, now: number): Due {
    const cur = this.current != null ? this.recs.get(this.current) : undefined;
    if (cur) this.stop(cur, now);
    const out = this.due(currentIndex, true, true);
    if (cur && !cur.dismissed && cur.plus !== 'heart' && !cur.viewLogged && !cur.skipSent && cur.totalMs > 0) {
      cur.viewLogged = true;
      out.views.push(cur);
    }
    return out;
  }

  /** Новая сессия ленты (новая выдача, смена запроса): всё прошлое уже отправлено `flush`. */
  reset(): void {
    this.recs.clear();
    this.current = null;
  }

  private stop(rec: ViewRecord, now: number): void {
    if (rec.visibleSince == null) return;
    const span = Math.max(now - rec.visibleSince, 0);
    if (rec.firstDwell == null) rec.firstDwell = span;
    rec.totalMs += span;
    rec.visibleSince = null;
  }
}

/** Нижние 45 % кадра — там текст и плашка кнопок. */
const SCRIM_Y_FROM = 0.55;
/** Верхние 16 % — шапка «Для тебя» с лупой и чёрточки кадров. */
const SHADE_Y_TO = 0.16;

/**
 * Затемнение под белым текстом по светлоте кадра (blurhash): `bottom` — стекло строк и плашка,
 * `top` — тень под шапкой. Тема текста одна на все карточки (владелец 21.09), поэтому на светлом
 * фото на модели белый текст держится не сменой цвета, а плотностью подложки: тёмный кадр — 0
 * (стекло как было), светлый — до 0,45. Пэкшот на светлом фоне сюда не идёт: у него тёмный текст
 * (решение 20.10).
 */
export function glassScrimAlpha(blurhash: string | null | undefined, band: 'bottom' | 'top' = 'bottom'): number {
  const rgb = band === 'top' ? blurhashBandColor(blurhash, 0, 1, SHADE_Y_TO) : blurhashBandColor(blurhash, SCRIM_Y_FROM);
  return alphaFor(rgb);
}

/**
 * То же затемнение, но по светлоте кадра под конкретным прямоугольником (доли кадра 0…1). Плашку
 * кнопок считаем по её собственному месту (impeccable 20.10): белая вещь под плашкой на в целом
 * тёмном кадре иначе получала бы .24, и подписи 11 pt пропадали бы.
 */
export function scrimAlphaRect(
  blurhash: string | null | undefined,
  r: { x0: number; y0: number; x1: number; y1: number },
): number {
  return alphaFor(blurhashBandColor(blurhash, r.y0, r.x1, r.y1, r.x0));
}

function alphaFor(rgb: [number, number, number] | null): number {
  // Кадр ещё не обработан воркером (`shop_media`): светлоты не знаем — берём сторону читаемости.
  if (!rgb) return 0.3;
  const lin = rgb.map((c) => {
    const v = c / 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  });
  const luma = 0.2126 * (lin[0] ?? 0) + 0.7152 * (lin[1] ?? 0) + 0.0722 * (lin[2] ?? 0);
  return Math.round(Math.min(0.45, Math.max(0, (luma - 0.2) * 0.75)) * 100) / 100;
}
