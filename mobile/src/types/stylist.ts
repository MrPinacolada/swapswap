/**
 * Нить — переписка с ИИ-стилистом (SWAP 2.0, волна 4, `18-wave4-spec.md` шаги 1–5). Зеркало
 * `backend/app/schemas/stylist.py` — источник правды там; при смене контракта правим обе стороны.
 *
 * В ответе Нити нет цен, брендов и ссылок: вещь магазина — плиткой и строкой «где взять», переход
 * в магазин — только шторкой с «Реклама» и erid.
 */

export type StylistAuthor = 'user' | 'nit' | 'human';
export type StylistKind = 'text' | 'look' | 'chips' | 'system';
export type StylistStatus = 'queued' | 'answering' | 'done' | 'failed';
export type StylistFailure = 'consent' | 'timeout' | 'provider' | 'unavailable';
/** `photo` — вещь с фото вопроса: картинка — `photo_url` вопроса по `reply_to`. */
export type StylistMemberRole = 'own' | 'saved' | 'fill' | 'complement' | 'photo';
export type StylistMehReason = 'not_my_style' | 'not_weather' | 'too_bold' | 'other' | 'too_much_shop';
export type StylistReportReason = 'body_health' | 'offensive' | 'wrong' | 'ads' | 'other';
/** `product` — товар магазина: вопрос «с чем носить» из карточки и из сохранённого (SPEC-0-1, B3). */
export type StylistContextKind = 'look' | 'item' | 'product';
/** В ответе ещё и `collage`: первый ответ входа по мудборду, вопрос задаёт сервер (SPEC-3, шаг 14). */
export type StylistContextReadKind = StylistContextKind | 'collage';
export type StylistStep = 'look_photo' | 'look_wardrobe' | 'build_looks' | 'pick_shop';

export interface StylistContextIn {
  kind: StylistContextKind;
  id: number;
}

/** Ровно одно из `text` и `chip_id`; `client_msg_id` — идемпотентность отправки. */
export interface StylistSendIn {
  client_msg_id: string;
  text?: string | null;
  chip_id?: string | null;
  context?: StylistContextIn | null;
  photo_id?: string | null;
}

export interface StylistChip {
  id: string;
  label: string;
}

export interface StylistContext {
  kind: StylistContextReadKind;
  id: number;
  label: string;
}

export interface StylistLookMember {
  slot: string;
  role: StylistMemberRole;
  wardrobe_item_id: number | null;
  product_id: number | null;
  image: string | null;
  word: string;
  gone: boolean;
}

export interface StylistLook {
  n: number;
  members: StylistLookMember[];
  look_id: number | null;
  reaction: 'like' | 'meh' | null;
  reasons: StylistMehReason[];
  off_weather: boolean;
  /** Образ «На мне» (SPEC-2, шаг 12): `pending` — рисуется, `ready` — кадр в `on_me_url`;
   *  пусто — раскладка и кнопка. Необязательные: бэк может быть старше бандла. */
  on_me?: 'pending' | 'ready' | null;
  on_me_url?: string | null;
}

export interface StylistShopLine {
  text: string;
  product_id: number;
  look_n: number;
}

export interface StylistMessage {
  id: number;
  author: StylistAuthor;
  kind: StylistKind;
  status: StylistStatus;
  text: string | null;
  created_at: string;
  reply_to: number | null;
  context: StylistContext | null;
  photo_url: string | null;
  photo_gone: boolean;
  looks: StylistLook[];
  shop_line: StylistShopLine | null;
  chips: StylistChip[];
  failure: StylistFailure | null;
  reported: boolean;
}

/** `left: null` — без потолка в интерфейсе (Pro). */
export interface StylistQuota {
  left: number | null;
  period_end: string | null;
}

export interface StylistThread {
  messages: StylistMessage[];
  has_more: boolean;
  quota: StylistQuota;
  consent: boolean;
  available: boolean;
  chips: StylistChip[];
  /** Быстрые вопросы входа с контекстом (12з «Сегодня», 12ж своя вещь). */
  context_chips: Partial<Record<StylistContextKindSurface, StylistChip[]>>;
  memory: boolean;
  /** Своих вещей в Шкафу нет: приветствие зовёт прислать фото вещи (макет Д6). */
  wardrobe_empty?: boolean;
}

export type StylistContextKindSurface = 'today' | 'item';

export interface StylistSendResult {
  question: StylistMessage;
  answer: StylistMessage;
}

export interface StylistReactionResult {
  look: StylistLook;
  not_added: number[];
}

export interface StylistPhoto {
  photo_id: string;
  expires_at: string;
}
