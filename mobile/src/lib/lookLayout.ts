/**
 * D-119: ручная раскладка вещей образа — что уходит на сервер.
 *
 * Сервер (`schemas/wardrobe.LookLayout`) принимает сдвиг в долях кадра −1…1, масштаб 0,5…2,
 * поворот −180…180 и слой 0…64, а набор проверяет ЦЕЛИКОМ: одно значение за границей — 422 на весь
 * PUT, и не сохраняется ни одна вещь. Прод 01.10: мелкая вещь в углу (аксессуарный слот) тащилась
 * на 1,3 кадра, а её раскладка оставалась в наборе и после того, как вещь убрали из образа, — образ
 * перестал сохраняться совсем. Поэтому всё, что уходит на сервер, проходит здесь.
 */
import type { LookLayout } from '../types/wardrobe';

/** Границы серверной схемы. Расходиться с `backend/app/schemas/wardrobe.py::LookLayout` нельзя. */
export const LAYOUT_BOUNDS = { shift: 1, scaleMin: 0.5, scaleMax: 2, deg: 180, zMax: 64 } as const;

function clampNum(v: number, lo: number, hi: number, fallback: number): number {
  if (!Number.isFinite(v)) return fallback;
  return v < lo ? lo : v > hi ? hi : v;
}

/** Раскладка, гарантированно проходящая серверную схему. */
export function clampLayout(l: LookLayout): LookLayout {
  const B = LAYOUT_BOUNDS;
  return {
    dx: clampNum(l.dx, -B.shift, B.shift, 0),
    dy: clampNum(l.dy, -B.shift, B.shift, 0),
    scale: clampNum(l.scale, B.scaleMin, B.scaleMax, 1),
    deg: clampNum(l.deg, -B.deg, B.deg, 0),
    z: l.z == null || !Number.isFinite(l.z) ? null : Math.round(clampNum(l.z, 0, B.zMax, 0)),
  };
}

/**
 * Тело `PUT /wardrobe/looks/{id}/layout`: только вещи, которые сейчас в образе, и только значения в
 * границах схемы. Раскладка вещи, убранной из образа, не едет: сервер и так сбрасывает раскладку
 * вещей, которых нет в списке, а лишняя строка могла уронить весь запрос.
 */
export function layoutPayload(
  layouts: ReadonlyMap<number, LookLayout>,
  liveIds: ReadonlySet<number>,
): { wardrobe_item_id: number; layout: LookLayout }[] {
  return [...layouts.entries()]
    .filter(([id]) => liveIds.has(id))
    .map(([wardrobe_item_id, layout]) => ({ wardrobe_item_id, layout: clampLayout(layout) }));
}
