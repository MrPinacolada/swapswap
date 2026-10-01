/** Mirrors backend schemas/deal.py + the deal:* WS payloads (D-18..D-25). */
export type DealStatus =
  | 'REQUESTED'
  | 'AGREED'
  | 'GIVER_CONFIRMED'
  | 'DISPUTED'
  | 'COMPLETED'
  | 'CANCELLED';

export interface Deal {
  id: number;
  item_id: number;
  giver_id: number;
  receiver_id: number;
  status: DealStatus;
  accepted_at: string | null;
  giver_confirmed_at: string | null;
  receiver_confirmed_at: string | null;
  disputed_at: string | null;
  /** Populated by GET /deals (list); null on action responses. */
  item_title: string | null;
  item_photo_url: string | null;
  /** D-83 §5.3: type-group вещи (KIDS / TOPS / …) — по нему список сделок делится на слои
   * ЗАГОЛОВКАМИ секций. Только в списочном ответе; на ответах действий null. Фильтровать по
   * нему нельзя: невидимая сделка повиснет с холдом навсегда — авто-отмены нет (D-141). */
  item_group_key: string | null;
  /** Populated by GET /deals (list); null on action responses. Drives the REQUESTED-row
   * «осталось ~Xч» accept-window countdown (D-39). */
  created_at: string | null;
  /** D-59: кем закрыта COMPLETED-сделка + состояние пост-спора. `post_dispute_available`
   * считает СЕРВЕР (авто-закрытие, окно живо, спор не открывался) — кнопка «Вещь не получена?»
   * рисуется только по нему, клиент по своим часам не гадает. */
  /** D-110: непрочитанные сообщения В ЭТОЙ сделке — сколько написал партнёр после моей отметки
   * прочтения. Только в списочном ответе, на действиях 0 (как item_title).
   *
   * ⚠️ Это МОЁ непрочитанное. Обратной величины («партнёр прочитал») не существует и не будет:
   * тик «прочитано» превратил бы передачу вещи между малознакомыми людьми в социальный трекинг. */
  unread_count: number;
  last_message_at: string | null;
  settled_by: 'RECEIVER' | 'AUTO' | 'ADMIN' | null;
  post_dispute_opened_at: string | null;
  post_dispute_resolved_at: string | null;
  post_dispute_outcome: 'REJECTED' | 'FRAUD_CONFIRMED' | null;
  post_dispute_available: boolean;
}

/** Состояние приложенного фото (D-80). Единственное поле, по которому клиент выбирает рендер:
 *  `none` — обычное текстовое сообщение;
 *  `ready` — кадр есть, `image_url` живёт около часа (presigned);
 *  `hidden` — по сообщению висит неразобранная жалоба, кадр не показываем никому из участников;
 *  `removed` — объект удалён (модератором или по сроку хранения), сообщение осталось. */
export type ChatImageStatus = 'none' | 'ready' | 'hidden' | 'removed';

/** One chat message (D-25). `sender_id` null = platform system message. Immutable.
 *  D-80: `text` может быть null — сообщение из одного фото. */
export interface ChatMessage {
  id: number;
  sender_id: number | null;
  text: string | null;
  created_at: string;
  image_status: ChatImageStatus;
  image_url: string | null;
  image_w: number | null;
  image_h: number | null;
  image_blurhash: string | null;
  /** D-174: моё сообщение собеседник уже прочитал (только из истории; живой сдвиг — WS
   *  `deal:read`). Optional: оптимистичный пузырь его не несёт, старый бэк не шлёт. */
  read_by_partner?: boolean;
  /** Только локально: оптимистичный пузырь до ответа сервера. На сервере такого поля нет. */
  pending?: { uri: string; failed: boolean };
}

/** Trust-profile of the requester, carried on the deal:requested WS event (D-13). `deal_count`
 * = the requester's COMPLETED deals → rendered «★ 4.8 (N сделок)» at the accept-gate. */
export interface TrustProfile {
  id: number;
  name: string | null;
  avatar_url: string | null;
  rating: number;
  deal_count: number;
}

/** An incoming «Хочу забрать» on my item — from the deal:requested WS event OR the
 * GET /deals/incoming fetch on (re)connect (A). The giver accept-gates it. `created_at` drives
 * the «осталось ~Xч» accept-window countdown (D-39). */
export interface IncomingRequest {
  deal_id: number;
  item_id: number;
  item_title: string;
  created_at: string;
  requester: TrustProfile;
}

/** Queued accept-card entry — an IncomingRequest plus a local de-dup/list key. */
export type DealRequest = IncomingRequest & { key: number };

/** The OTHER deal participant's public profile (D-40), GET /deals/{id}/partner. Shown in the deal
 * so both sides know who they meet before the handover. Strict whitelist — no bio/phone/geo. When
 * the partner soft-deleted their account, `name`/`avatar_url` are null and `is_deleted` is true. */
export interface CounterpartyProfile {
  id: number;
  name: string | null;
  /** D-48: pre-declined FIRST name (падежи) for warm copy — «Написать {dative}» / «у {genitive}» /
   * «с {instrumental}». null when the backend couldn't decline confidently → fall back to `name`. */
  name_dative: string | null;
  name_genitive: string | null;
  name_instrumental: string | null;
  avatar_url: string | null;
  rating: number;
  deal_count: number;
  /** D-86: сервисный профиль. Здесь важнее всего — карточка открывается прямо перед личной
   * встречей, и не знать, что приедет представитель сервиса, человек не должен. */
  is_seed: boolean;
  is_deleted: boolean;
}
