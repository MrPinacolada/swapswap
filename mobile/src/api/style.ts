import type {
  StarsCard,
  StarsPreview,
  StyleAnswersIn,
  StyleExplain,
  StyleShopRow,
  StyleState,
  TryonSaved,
  TryonSavedIn,
} from '../types/style';
import type { Birth } from '../types/onboarding';
import { api } from './client';

/** Вкладка «Стиль» (волна 3): всё за флагом 2.0 на бэке, посеву закрыто. */
export function getStyle(): Promise<StyleState> {
  return api<StyleState>('/style');
}

/** Ответы пакетом на каждом шаге; доски и статусы сервер сливает по ключу доски. */
export function putStyleAnswers(body: StyleAnswersIn): Promise<StyleState> {
  return api<StyleState>('/style/answers', { method: 'PUT', body: JSON.stringify(body) });
}

/** «Собрать мудборд». Повтор — пересборка по тем же ответам. */
export function completeStyle(): Promise<StyleState> {
  return api<StyleState>('/style/complete', { method: 'POST' });
}

/** «Сбросить мудборд»: ответы и профиль стираются целиком. */
export function resetStyle(): Promise<void> {
  return api<void>('/style/profile', { method: 'DELETE' });
}

export function getStyleExplain(): Promise<StyleExplain> {
  return api<StyleExplain>('/style/explain');
}

/** «Вещи в твоём направлении · из магазинов ›» на результате мудборда. */
export function getStyleShop(): Promise<StyleShopRow> {
  return api<StyleShopRow>('/style/shop');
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
