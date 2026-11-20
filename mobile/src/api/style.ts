import type {
  Mood4Patch,
  Mood4Slot,
  Mood4State,
  MoodReportReason,
  StarsCard,
  StarsPreview,
  StyleCollage,
  StyleCollageIn,
  StyleCollageState,
  StyleExplain,
  StyleShare,
  TryonSaved,
  TryonSavedIn,
} from '../types/style';
import type { Birth } from '../types/onboarding';
import { api, apiForm } from './client';

export function getStyleExplain(): Promise<StyleExplain> {
  return api<StyleExplain>('/style/explain');
}

/** «Убрать» у «Из разговоров с Нитью» (волна 4, 7.5): сказанное Нити уходит из подбора;
 *  переписка остаётся. С осью и значением — одно сказанное. */
export function deleteNitPrefs(axis?: string, value?: string): Promise<void> {
  const tail = axis && value ? `/${encodeURIComponent(axis)}/${encodeURIComponent(value)}` : '';
  return api<void>(`/style/nit${tail}`, { method: 'DELETE' });
}

/** «Вернуть скрытое»: все скрытия в магазинах кончаются сейчас. */
export function unhideAllShop(): Promise<void> {
  return api<void>('/shop/hidden', { method: 'DELETE' });
}

// ── Анкета v4 (тест 4) ────────────────────────────────────────────────────────────────────────

/** Каталог 28 стилей, вопросов и границ + её ответы и фото мудбордов. */
export function getMood4(): Promise<Mood4State> {
  return api<Mood4State>('/style/v4');
}

/** Частичное сохранение шага. 422 `style_v4_invalid` — значение не из каталога. */
export function putMood4Answers(body: Mood4Patch): Promise<Mood4State> {
  return api<Mood4State>('/style/v4/answers', { method: 'PUT', body: JSON.stringify(body) });
}

/** Её фото в слот. 403 `consent_required` — выключено «Моё фото в мудбордах», `demo_body_photo` —
 *  демо-аккаунт сторов. Потолок ожидания — по размеру файла (вызывающий знает его заранее). */
export function putMood4Photo(
  slot: Mood4Slot,
  photo: { uri: string; name: string; type: string },
  timeoutMs: number,
): Promise<Mood4State> {
  const form = new FormData();
  form.append('photo', photo as unknown as Blob);
  return apiForm<Mood4State>(`/style/v4/photos/${slot}`, form, false, timeoutMs);
}

export function deleteMood4Photo(slot: Mood4Slot): Promise<Mood4State> {
  return api<Mood4State>(`/style/v4/photos/${slot}`, { method: 'DELETE' });
}

// ── Коллаж мудборда (волна 5) ─────────────────────────────────────────────────────────────────

/** Живая сборка, иначе последняя готовая; решение по её фото и запас пересборок. 404 — коллаж
 *  выключен на сервере (`MOOD_COLLAGE_ENABLED`): экран остаётся с досками волны 3. */
export function getCollage(): Promise<StyleCollageState> {
  return api<StyleCollageState>('/style/collage');
}

/** 202 — поставлена, 200 — тот же `req_id`. 409 `mood_build_busy` (`details.build_id`),
 *  409 `style_nothing_to_build`, 429 `mood_gen_limit` (`details.gen_next_at`), 503 `mood_unavailable`. */
export function startCollage(body: StyleCollageIn): Promise<StyleCollage> {
  return api<StyleCollage>('/style/collage', { method: 'POST', body: JSON.stringify(body) });
}

/** Картинка для сторис. 409 `mood_nothing_to_share` — коллажа ещё нет. */
export function shareStyle(kind: 'mood' | 'stars'): Promise<StyleShare> {
  return api<StyleShare>('/style/share', { method: 'POST', body: JSON.stringify({ kind }) });
}

export function reportCollage(buildId: number, reason: MoodReportReason, comment?: string | null): Promise<void> {
  return api<void>('/style/collage/report', {
    method: 'POST',
    body: JSON.stringify({ build_id: buildId, reason, comment: comment || null }),
  });
}

// ── Звёзды ────────────────────────────────────────────────────────────────────────────────────

/** Карта знака. 409 `no_sign` — знака нет. */
export function getStarsCard(): Promise<StarsCard> {
  return api<StarsCard>('/stars/card');
}

/** Выбор Венеры на границе (Z1″): только один из кандидатов её даты. */
export function putVenus(sign: string): Promise<Birth> {
  return api<Birth>('/stars/venus', { method: 'PUT', body: JSON.stringify({ sign }) });
}

/** Знаки по дате без сохранения: живая строка Z1′ и выбор на границе Z1″. */
export function getStarsPreview(day: number, month: number, year: number | null): Promise<StarsPreview> {
  const q = `day=${day}&month=${month}${year != null ? `&year=${year}` : ''}`;
  return api<StarsPreview>(`/stars/preview?${q}`);
}

// ── Фоновая примерка одной вещи ───────────────────────────────────────────────────────────────

/** 202 — запущено, 200 — повтор того же `req_id`. 402 `no_credits`, 429 `tryon_in_progress`
 *  (`details.look_id`), 403 согласие, 409 `model_required`, 422 не примеряется, 503. */
export function startTryonSaved(body: TryonSavedIn): Promise<TryonSaved> {
  return api<TryonSaved>('/tryon/saved', { method: 'POST', body: JSON.stringify(body) });
}

export function getTryonSaved(lookId: number): Promise<TryonSaved> {
  return api<TryonSaved>(`/tryon/saved/${lookId}`);
}

/** Восстановление после выгрузки: идущие и готовые, ещё не показанные в ленте. */
export function getTryonSavedPending(): Promise<TryonSaved[]> {
  return api<TryonSaved[]>('/tryon/saved/pending');
}

export function markTryonSavedSeen(lookId: number): Promise<void> {
  return api<void>(`/tryon/saved/${lookId}/seen`, { method: 'POST' });
}

/** «Удалить моё фото»: фото тела и кадры на нём уходят, фигура — готовая по размеру. */
export function deleteModelPhoto(): Promise<unknown> {
  return api<unknown>('/wardrobe/model', { method: 'DELETE' });
}
