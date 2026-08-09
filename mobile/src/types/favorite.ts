import type { ItemCondition } from './item';

/** Mirrors backend schemas/favorite.py. `state` drives the card badge + button (D-18). */
/** `paused` — хозяйка обновляет вещь, она вернётся. Раньше такая вещь падала в `gone`, и
 *  сохранившим показывали «Отдано» + «0 баллов»: одна переотправка стирала накопленный спрос. */
export type FavoriteState =
  | 'available'
  | 'pending'
  | 'reserved'
  | 'paused'
  | 'gone'
  | 'mine';

export interface FavoriteItem {
  item_id: number;
  title: string;
  photos: string[];
  price_points: number;
  condition: ItemCondition | null;
  category_name: string;
  distance_bucket: 'own' | 'neighbor';
  state: FavoriteState;
  // B-55: obfuscated pickup zone («примерно здесь»). Filled iff has_precise_location; the true
  // point is never sent — the circle's centre is shifted off it server-side.
  has_precise_location: boolean;
  approx_lat: number | null;
  approx_lon: number | null;
  approx_radius_m: number | null;
  /** «Есть кадр, пригодный для примерки»; false → мягкий дисклеймер у кнопки try-on. */
  tryon_photo_ok: boolean | null;
  /** D-57: type-group — detail-шит гейтит try-on по fit-группам (KIDS/обувь/сумки — нельзя). */
  group_key: string | null;
  /** UX-gate (item 4): владелец вещи → переход в профиль отдающего из detail-шита. null, если
   * профиль скрыт opt-out'ом #41 (public_hidden) — строки «профиль отдающего» тогда нет. */
  owner_id: number | null;
  owner_name: string | null;
  owner_avatar_url: string | null;
  /** D-86: сервисный профиль платформы. */
  owner_is_seed: boolean;
}
