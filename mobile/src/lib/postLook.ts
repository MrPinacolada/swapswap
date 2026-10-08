/**
 * Образ из Telegram-канала на экране `ShopLook` (D-175, спек
 * `docs/research/tg-autopost-2026-10-07/README.md` §6.4). Чистые функции: строка температур,
 * раскладка вещей на коллаж и строки, тело «Примерить в гардеробе». Без RN, под тестом
 * `lib/__tests__/postLook.test.ts`.
 */
import type {
  PostLook,
  PostLookMember,
  PostLookTemps,
  ShopLookMember,
  ShopProductCard,
} from '../types/shopApi';
import type { LookSlot } from '../types/wardrobe';

export const POST_LOOK_COPY = {
  title: 'Образ из канала',
  notFoundTitle: 'Образ не нашёлся',
  notFoundBody: 'Ссылка устарела или образ сняли. Свежие вещи ждут в ленте Shop.',
  goneTitle: 'Вещей из образа больше нет',
  goneBody: 'Магазины сняли их с продажи. Похожее найдётся в ленте Shop.',
  feedCta: 'В ленту',
  soldOut: 'Больше не продаётся',
} as const;

/** Города в порядке поста и их подписи. «Питер», как в тексте поста (§2, плейсхолдер `temps`). */
const CITIES: readonly (readonly [keyof PostLookTemps, string])[] = [
  ['msk', 'Москва'],
  ['kzn', 'Казань'],
  ['spb', 'Питер'],
];

/** «+9°», «0°», «−3°» (минус типографский, не дефис). */
export function formatTemp(t: number): string {
  if (t > 0) return `+${t}°`;
  if (t < 0) return `−${Math.abs(t)}°`;
  return '0°';
}

/** «Москва +9° · Казань +7° · Питер +8°». Город без погоды выпадает; ни одного — пустая строка. */
export function formatTemps(temps: PostLookTemps): string {
  return CITIES.filter(([k]) => temps[k] != null)
    .map(([k, name]) => `${name} ${formatTemp(temps[k] as number)}`)
    .join(' · ');
}

const SLOT_LABEL: Record<LookSlot, string> = {
  TOP: 'Верх',
  BOTTOM: 'Низ',
  DRESS: 'Платье',
  OUTERWEAR: 'Верхняя одежда',
  FOOTWEAR: 'Обувь',
  BAG: 'Сумка',
  ACCESSORY: 'Аксессуар',
};

export function slotLabel(slot: LookSlot): string {
  return SLOT_LABEL[slot] ?? '';
}

/** Первый кадр товара: превью из `pictures_meta`, иначе `pictures`. */
function photoOf(p: ShopProductCard): string | null {
  return p.pictures_meta[0]?.url ?? p.pictures[0] ?? null;
}

export interface PostLookView {
  /** Вещи в продаже для строк товаров: фото магазина (вид `shop`). */
  available: ShopLookMember[];
  /** Те же вещи для коллажа: пэкшот из поста, где он есть (§12.1), иначе фото магазина. */
  collage: ShopLookMember[];
  /** Снятые с продажи: строка без перехода, в шкаф не уходят. */
  soldOut: PostLookMember[];
  /** Коллаж и «Примерить» — только когда в продаже хотя бы две вещи: одна вещь не образ
   *  (то же правило, что у карточки образа в колоде, `parseShopLookCard`). */
  complete: boolean;
  /** §14.4: собранная сцена поста одним кадром — вместо коллажа, когда образ полный;
   *  `null` — коллаж из плиток, как раньше. */
  scene: string | null;
  /** Ширина к высоте этого кадра (`aspectRatio`): из размера холста поста, без него —
   *  `SCENE_ASPECT`. */
  sceneAspect: number;
}

/** Пропорция сцены, когда бэк не прислал размер холста: шаблон `look-scene` — 2:3. */
export const SCENE_ASPECT = 2 / 3;

export function postLookView(look: PostLook): PostLookView {
  const available: ShopLookMember[] = [];
  const collage: ShopLookMember[] = [];
  const soldOut: PostLookMember[] = [];
  for (const m of look.members) {
    if (m.product == null) {
      soldOut.push(m);
      continue;
    }
    const row: ShopLookMember = {
      slot: m.slot,
      kind: 'shop',
      wardrobe_item_id: null,
      product: m.product,
      photo_url: photoOf(m.product),
      title: m.product.title,
    };
    available.push(row);
    collage.push(m.packshot_url ? { ...row, photo_url: m.packshot_url, packshot: true } : row);
  }
  const complete = available.length >= 2;
  return {
    available,
    collage,
    soldOut,
    complete,
    scene: complete ? look.scene_url : null,
    sceneAspect: look.scene ? look.scene.w / look.scene.h : SCENE_ASPECT,
  };
}

/** Тело `POST /shop/look-card/apply` (§6.4): только вещи в продаже. Заголовок режется до 80, как
 *  у карточки образа (`applyShopLookCard`). */
export function postLookApplyBody(look: PostLook): {
  title: string;
  members: { slot: LookSlot; product_id: number }[];
} {
  const members: { slot: LookSlot; product_id: number }[] = [];
  for (const m of look.members) {
    if (m.product != null) members.push({ slot: m.slot, product_id: m.product.id });
  }
  return { title: (look.title || POST_LOOK_COPY.title).slice(0, 80), members };
}
