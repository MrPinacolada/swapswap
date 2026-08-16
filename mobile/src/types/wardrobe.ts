/** Mirrors backend schemas/wardrobe.py (WardrobeItemRead) + models/enums.py. No shared package —
 * keep in sync when the Pydantic contract changes (CLAUDE.md §1). */

export type WardrobeSourceType = 'OWN' | 'FEED_ITEM';
export type BgStatus = 'PENDING' | 'DONE' | 'FAILED';
export type WardrobeDisplayMode = 'AUTO' | 'ORIGINAL';

/** D-94: пользовательская «полка» гардероба (GET /wardrobe/categories). */
export interface WardrobeCustomCategory {
  id: number;
  name: string;
}

export interface WardrobeItem {
  id: number;
  source_type: WardrobeSourceType;
  item_id: number | null; // provenance (FEED_ITEM); null for OWN
  title: string | null;
  group_key: string | null;
  // D-94: полка ПОВЕРХ тонкой группы. Видимая категория вещи = полка ?? bucketOf(group_key);
  // group_key при этом не теряет 10-групповую точность (примерка/слоты живут на нём).
  custom_category_id: number | null;
  bg_status: BgStatus;
  display_mode: WardrobeDisplayMode;
  has_cutout: boolean; // a real cutout exists → the «Без фона / Оригинал» toggle is live
  photo: string; // effective display URL per display_mode + bg_status
  given_away: boolean; // FEED_ITEM the owner GAVE away → grey + «Отдана» (wardrobe.md §7.4)
}

/** Look slots (D-66), mirrors backend models/enums.py LookSlot. One item per slot EXCEPT ACCESSORY
 * (multiple, capped server-side). D-98: платье уживается с верхом/низом — слоистые образы. */
export type LookSlot =
  | 'TOP'
  | 'BOTTOM'
  | 'DRESS'
  | 'OUTERWEAR'
  | 'FOOTWEAR'
  | 'BAG'
  | 'ACCESSORY';

export interface LookItem {
  slot: LookSlot;
  item: WardrobeItem;
}

/** A saved outfit. Every look mutation returns the full LookRead — the client replaces its copy. */
export interface Look {
  id: number;
  title: string | null;
  items: LookItem[];
  /** §4.1: последний результат примерки цепочкой (presigned на чтении; null — не примеряли).
   * failed_slot != null — кадр частичный: этот слот надеть не вышло. */
  tryon_result_url: string | null;
  tryon_failed_slot: LookSlot | null;
}

/** Mirrors backend LookTryOnAccepted (§4.1): the 202 on chain start. Progress and the result
 * arrive over WS (`look:tryon_step` → `look:tryon_done`/`_partial`/`_failed`). */
export interface LookTryOnAccepted {
  steps: LookSlot[]; // порядок проходов (от тела наружу)
  total: number;
  promo: boolean; // промо-запуск — бесплатный, счётчик не тратится
  free_looks_left: number; // ДО этого запуска (списание — только по успеху, в воркере)
}
