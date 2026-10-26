/**
 * «Сегодня» SWAP 2.0 (волна 1, `08-wave1-spec.md` §5). Зеркало `backend/app/schemas/today.py`.
 */
import type { ShopProductCard } from './shop';
import type { Look } from './wardrobe';

export type TodayScreen =
  | 'first_day'
  | 'first_day_meh'
  | 'no_photo'
  | 'no_photo_later'
  | 'day'
  | 'week'
  | 'wall'
  /** Платная, бюджет «образа на ней» на неделю выбран: из любимых (или вещами), без кассы. */
  | 'liked'
  | 'empty';

export type TodayTryon = 'ready' | 'pending' | 'failed' | 'none' | 'wall';

export interface TodayShopSlot {
  role: 'missing' | 'to_look';
  group_key: string | null;
  product: ShopProductCard;
  /** «в магазинах Москвы»: падеж с сервера. Необязательное: OTA раньше бэка. */
  where?: string;
}

export interface TodayLook {
  kind: 'onboarding' | 'daily' | 'week';
  look: Look;
  composition: string;
  why: string | null;
  /** Состав словами для 9д: «Пальто, свитер и джинсы». Необязательное: OTA раньше бэка. */
  items_line?: string | null;
  tryon: TodayTryon;
  video_url: string | null;
  reaction: 'like' | 'meh' | null;
  shop_slot: TodayShopSlot | null;
}

export interface TodayWall {
  hero_look_id: number | null;
  hero_url: string | null;
  hero_date: string | null;
  /** Новая своя вещь ещё даст утро на ней — только тогда стена зовёт «Сними свою вещь». */
  can_earn?: boolean;
  /** Любимый образ («Из любимых») или образ входа, который она не выбирала. */
  hero_kind?: 'liked' | 'onboarding' | null;
  /** Экран `liked`: с какого дня образы на ней вернутся; null — в этом сроке уже нет. */
  next_at?: string | null;
}

export interface TodayOut {
  date: string;
  city: string | null;
  weather: { temp_c: number; condition: string } | null;
  screen: TodayScreen;
  source: 'fresh' | 'favorite' | 'flatlay';
  look: TodayLook | null;
  reveal: boolean;
  push_row: boolean;
  wall_hint: boolean;
  wall: TodayWall | null;
}

export interface TodayAlternative {
  look: Look;
}

export type Reaction = 'like' | 'meh';

export interface LookReactionOut {
  look_id: number;
  reaction: Reaction | null;
  reasons: string[];
  saved_look_id: number | null;
}
