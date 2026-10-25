import { apiForm } from './client';
import type { PhotoFile } from '../types/photo';
import type { WardrobeWarmth } from '../types/wardrobe';

/** §12.2 (feed-signals.md): блок девяти визуальных осей вещи (цвет/принт/крой/…). Для клиента —
 * НЕПРОЗРАЧНЫЙ словарь: он его придерживает и эхом возвращает при создании вещи, ничего не
 * рисуя и не разбирая (валидация — серверная, `parse_visual_attrs`, эхо = недоверенный вход). */
export type VisualAttrs = Record<string, unknown>;

/** D-67 photo auto-detect result → {group_key, title, warmth}. A bare suggestion — each field
 * independently nullable. */
export interface VisionDetection {
  group_key: string | null;
  title: string | null;
  // D-94: полка юзера, если Haiku счёл, что вещь по смыслу на неё ложится.
  custom_category_id: number | null;
  /** D-118: утепление вещи — вход погодного подбора. Приезжает ТЕМ ЖЕ вызовом, что группа и
   * название: отдельного запроса (и отдельных денег, и отдельной трансграничной передачи) под
   * него не появилось. null — не разобрали, вещь считается по кривой своей группы. */
  warmth: WardrobeWarmth | null;
  /** B-77 этап 2: атомарная категория (Category.key), сервером сверенная с group_key. Прокинуть
   * при создании OWN-вещи — на ней стоят штраф открытости и дефолт тепла. null — не уверены,
   * вещь живёт без атомика, как до B-77. */
  category_key: string | null;
  /** §12.2: визуальные оси тем же ответом того же вызова. `{}` — модель не назвала ни одной
   * (штатно: стаб, обрезанный вывод). Клиент прокидывает блок при создании OWN-вещи как есть. */
  visual_attrs: VisualAttrs;
}

/**
 * D-67: stateless photo auto-detect → {group_key, title}. Best-effort and side-effect-free — the
 * caller applies EACH field only to an empty, user-untouched input (fill-only-if-empty) and swallows
 * every rejection. The server itself fails-to-empty (no trans-border consent / bad photo / kill-
 * switch → null fields; only the anti-abuse day quota rejects with 429), so a caught error is just
 * «no suggestion», visually identical to the feature being off.
 */
/**
 * Своя граница ожидания вместо дефолтных 120с у `apiForm`. Автоопределение — ОДИН vision-вызов
 * по одному фото; если оно не уложилось в полминуты, подсказки не будет, и человек впишет
 * название сам — ровно то, что он сделал бы и так. Держать ради этого спиннер две минуты нельзя.
 */
const DETECT_TIMEOUT_MS = 30_000;

export function detectVision(
  photo: PhotoFile,
  flow: 'feed' | 'wardrobe',
  // D-94: имя уже выбранной юзером полки — Haiku учтёт его при подборе названия.
  categoryHint?: string | null,
): Promise<VisionDetection> {
  const form = new FormData();
  form.append('flow', flow);
  // RN FormData accepts a {uri,name,type} file object; TS only knows Blob (same shape as items.ts).
  form.append('photo', { uri: photo.uri, name: photo.name, type: photo.type } as unknown as Blob);
  if (categoryHint) form.append('category_hint', categoryHint);
  return apiForm<VisionDetection>('/vision/detect', form, false, DETECT_TIMEOUT_MS);
}
