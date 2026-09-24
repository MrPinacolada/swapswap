/** Mirrors backend schemas/item.py + models/enums.py. */
export type ItemType = 'GIVEAWAY' | 'BARTER' | 'SALE';
export type ItemStatus =
  | 'PENDING'
  | 'NEEDS_REVIEW' // low-confidence moderation → human queue; owner-only, not in the feed
  | 'ACTIVE'
  | 'PENDING_ACCEPTANCE' // D-18: a receiver tapped «Хочу забрать»; item left the feed, awaiting the owner
  | 'RESERVED'
  | 'HANDED_OVER'
  | 'REJECTED'
  | 'CHARITY_PENDING'; // D-51 §6: owner chose «передать в благотворительность» (intent only, no transfer yet)
// B-05: 4-level freshness scale (NEW > LIKE_NEW > GOOD > FAIR), user-declared + neuro-verified.
export type ItemCondition = 'NEW' | 'LIKE_NEW' | 'GOOD' | 'FAIR';
// D-52: scale-namespaced size code (e.g. 'APPAREL_44', 'SHOE_40'). The catalog's size_scales maps
// each to a display label; we treat it as an opaque string (server owns the taxonomy).
export type ItemSize = string;

export interface Item {
  id: number;
  owner_id: number;
  type: ItemType;
  condition: ItemCondition | null; // B-05: effective (priced) condition
  category_id: number;
  price_points: number | null;
  /** D-150: цена по шкале D-02 — потолок, выше которого отдающий цену не поднимет. Итоговая
   *  (с учётом снижения) — `price_points`. Старый бэк поле не шлёт. */
  system_price_points?: number | null;
  photos: string[];
  title: string;
  description: string | null;
  // B-05: neuro defect tags + optional user note (shown to the receiver, descriptive only).
  defect_flags: string[] | null;
  condition_note: string | null;
  size: ItemSize | null; // D-52: user-declared size (null = one-size / skipped)
  status: ItemStatus;
  rejected_reason: string | null;
  // B-53/D-44: machine-readable reject reason — the card branches on it.
  rejected_reason_code:
    | 'photo_unclear'
    | 'wrong_category'
    | 'prohibited'
    | 'ambiguous_multiple'
    | 'category_mismatch'
    | null;
  // B-53: sanitized tap-chip labels for «какую вещь отдаёшь?» (AMBIGUOUS_MULTIPLE), else [].
  clarify_options: string[];
  // D-44: for 'category_mismatch' — the type-group the moderator detected (e.g. 'OUTERWEAR');
  // the card shows «похоже, это X» + pre-scrolls the picker. null otherwise.
  suggested_group: string | null;
  // PR-3 (moderation-rework): ready-made atomic for one-tap accept («похоже, это шорты») — the
  // picker pre-scopes to its group AND pre-selects it. May arrive with suggested_group=null.
  suggested_category_key: string | null;
  // PR-2: mismatch flavour (zero_match / zero_match_text_backs_declared / atomic) — the card
  // branches its copy (re-pick category vs re-shoot photo).
  mismatch_kind: string | null;
  // PR-4: objective shot problems for the PHOTO_UNCLEAR card's per-tag hints (server-whitelisted).
  photo_issues: string[];
  // B-53: resubmit attempts the owner still has.
  resubmits_left: number | null;
  district: string | null;
  // B-55: Airbnb-style location. The true lat/lon is NEVER sent by the backend — only the
  // obfuscated circle (approx_* filled iff has_precise_location; center is shifted off the truth).
  has_precise_location: boolean;
  approx_lat: number | null;
  approx_lon: number | null;
  approx_radius_m: number | null;
  created_at: string;
  // D-51 §6 off-ramp: a live charity/keep/remove offer on this unclaimed item → the card shows the
  // prompt. Reflected on the item so it works even if the WS push was missed.
}

/** D-51 §6: the owner's reply to the off-ramp offer. */

/** Feed card — NO raw lat/lon (privacy, D-03). */
export interface FeedItem {
  id: number;
  title: string;
  photos: string[];
  /** D-64 perf: blurhash-плейсхолдеры, индекс = фото; null-элементы/поле — best-effort. */
  photo_blurhashes?: (string | null)[] | null;
  price_points: number;
  condition: ItemCondition | null;
  size: ItemSize | null; // D-52: shown as a badge on the swipe card
  defect_flags: string[]; // B-05: neuro defect tags shown to the receiver before pickup
  condition_note: string | null;
  distance_bucket: 'own' | 'neighbor';
  category_name: string;
  /** D-44 type-group — the swipe card gates the try-on icon to fit-relevant groups (D-46). */
  group_key: string | null;
  /** «Есть кадр, пригодный для примерки»; false → мягкий дисклеймер в шите try-on; null (легаси) → молчим. */
  tryon_photo_ok: boolean | null;
  /** Play-P0 (UGC): владелица на карточке → тап в публичный профиль. Все null, если профиль
   * скрыт opt-out'ом #41 — пилюля тогда не рисуется. */
  owner_id: number | null;
  owner_name: string | null;
  owner_avatar_url: string | null;
  /** D-86: сервисный профиль платформы — вещи, собранные на выездном расхламлении. Пометка
   * ПУБЛИЧНАЯ: человек должен видеть, с кем имеет дело, до того как договорится о встрече. */
  owner_is_seed: boolean;
  /** B-83: вещь УЖЕ снята в гардероб этим человеком (D-66) — источник правды строки «В гардероб»
   * в шторке вещи из чужого профиля. Признак ТРЁХЗНАЧНЫЙ: `null` = сервер его не считал, и это
   * не «нет». Так приезжает ЛЕНТА — она ядро продукта, лишний запрос в `wardrobe_items` на её
   * открытие недопустим, а строки «В гардероб» на свайп-карточке нет. `undefined` — то же самое
   * от бэка, который поля ещё не шлёт (OTA доезжает раньше деплоя). Обе пустоты клиент читает
   * как «не знаем» — см. `components/wardrobe/wardrobeRow`. */
  in_wardrobe?: boolean | null;
}
