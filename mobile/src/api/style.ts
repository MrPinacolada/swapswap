import type {
  MoodReportReason,
  StarsCard,
  StarsPreview,
  StyleAnswersIn,
  StyleCollage,
  StyleCollageIn,
  StyleCollageState,
  StyleExplain,
  StyleShare,
  StyleShopRow,
  StyleState,
  TryonSaved,
  TryonSavedIn,
} from '../types/style';
import type { Birth } from '../types/onboarding';
import type { User } from '../types/user';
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

/** «Вернуть прежний»: без генерации и без счёта. 404 — прежнего нет. */
export function restoreCollage(reqId: string): Promise<StyleCollage> {
  return api<StyleCollage>('/style/collage/restore', {
    method: 'POST',
    body: JSON.stringify({ req_id: reqId, trigger: 'refine' }),
  });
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

/** Согласие «её фото с лицом → коллаж» (M10⁰, переключатель на M11, профиль → согласия).
 *  `granted` требует `onlyMe` (галочка «На фото я одна»), иначе 422 `mood_face_only_me`.
 *  Демо-аккаунт сторов — 403 `mood_face_demo`. */
export function setMoodFaceConsent(granted: boolean, onlyMe: boolean, platform?: string | null): Promise<User> {
  return api<User>('/users/me/mood-face-consent', {
    method: 'POST',
    body: JSON.stringify({ granted, only_me: onlyMe, platform: platform ?? null }),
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
