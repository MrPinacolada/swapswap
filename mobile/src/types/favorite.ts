import type { ItemCondition, ItemSize } from './item';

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
  /** D-0.20: blurhash'и по индексу фото, как у `FeedItem` — цвет стекла и тема текста на
   * карточке избранного. НЕОБЯЗАТЕЛЬНОЕ: `FavoriteRead` на бэке поля пока не шлёт; без него
   * заливка скримом (тёмное стекло), как под виньеткой. */
  photo_blurhashes?: (string | null)[] | null;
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
  /** B-80: размер вещи (D-52, тот же namespaced-код, что в ленте). `null` — one-size / не указан,
   * бейджа тогда нет вовсе. НЕОБЯЗАТЕЛЬНОЕ поле: бэкенд и OTA катятся раздельно, и до деплоя
   * серверной половины ответ приезжает без него (`undefined`) — рисовать по нему пустой чип
   * нельзя, решение принимает `sizeChipLabel`. */
  size?: ItemSize | null;
  /** B-84: изъяны вещи — теги нейромодерации и примечание к состоянию, те же, что на карточке
   * ленты. В избранном их не было ни в данных, ни в разметке: человек видел «есть дырка» в ленте,
   * сохранял вещь и открывал её из избранного уже без единого изъяна — а решение «Хочу забрать»
   * (и заморозка баллов под него) принимается ИМЕННО здесь.
   *
   * НЕОБЯЗАТЕЛЬНЫЕ по той же причине, что `size` и `in_wardrobe`: OTA доезжает до людей раньше,
   * чем деплой серверной половины, и до тех пор ответ приходит без полей. `undefined` читается как
   * «изъянов не заявлено» — ровно прежнее поведение, без пустого блока (см. ItemDefects). */
  defect_flags?: string[] | null;
  condition_note?: string | null;
  /** B-80: вещь УЖЕ снята в гардероб этим человеком — источник правды по строке «В гардероб»
   * (D-66). Серверный, потому что гардероб переживает переустановку и смену устройства, а
   * прежний локальный `useState` умирал вместе со шторкой и звал добавить второй раз.
   * НЕОБЯЗАТЕЛЬНОЕ по той же причине, что `size`: старый бэк поля не шлёт, `undefined` = как
   * раньше. */
  in_wardrobe?: boolean;
}
