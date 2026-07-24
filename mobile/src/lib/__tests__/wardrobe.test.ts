/** Чистые функции lib/wardrobe.ts (ревью-неблокер 2026-07-24): бакеты фильтра-чипов и
 * лейблы слотов примерки. Регрессия здесь тихо ломает и грид гардероба, и композер. */
import {
  BUCKET_LABEL,
  WARDROBE_BUCKETS,
  bucketOf,
  collapseToBucket,
  tryonSlotLabel,
} from '../wardrobe';

describe('collapseToBucket', () => {
  it('маппит 10 модераторских групп в 5 бакетов', () => {
    expect(collapseToBucket('TOPS')).toBe('TOPS');
    expect(collapseToBucket('OUTERWEAR')).toBe('TOPS'); // нет чипа «верхняя одежда»
    expect(collapseToBucket('BOTTOMS')).toBe('BOTTOMS');
    expect(collapseToBucket('DRESSES')).toBe('DRESSES');
    expect(collapseToBucket('FOOTWEAR')).toBe('FOOTWEAR');
    for (const g of ['BAGS', 'ACCESSORIES', 'UNDERWEAR_HOME', 'SWIMWEAR', 'KIDS']) {
      expect(collapseToBucket(g)).toBe('OTHER');
    }
  });

  it('null/legacy/неизвестное → null (не молчаливый OTHER — это решает bucketOf)', () => {
    expect(collapseToBucket(null)).toBeNull();
    expect(collapseToBucket(undefined)).toBeNull();
    expect(collapseToBucket('WAT')).toBeNull();
  });
});

describe('bucketOf', () => {
  it('неизвестная группа падает в OTHER — вещь не исчезает из всех чипов', () => {
    expect(bucketOf({ group_key: null })).toBe('OTHER');
    expect(bucketOf({ group_key: 'LEGACY_KEY' })).toBe('OTHER');
    expect(bucketOf({ group_key: 'DRESSES' })).toBe('DRESSES');
  });
});

describe('бакеты и лейблы согласованы', () => {
  it('у каждого бакета есть лейбл чипа', () => {
    for (const b of WARDROBE_BUCKETS) expect(BUCKET_LABEL[b]).toBeTruthy();
  });
});

describe('tryonSlotLabel', () => {
  it('надеваемые слоты цепочки названы по-русски', () => {
    expect(tryonSlotLabel('TOP')).toBe('Верх');
    expect(tryonSlotLabel('BOTTOM')).toBe('Низ');
    expect(tryonSlotLabel('DRESS')).toBe('Платье');
    expect(tryonSlotLabel('OUTERWEAR')).toBe('Верхний слой'); // склоняется во всех фразах
    expect(tryonSlotLabel('FOOTWEAR')).toBe('Обувь');
  });

  it('неизвестный слот проходит как есть (forward-совместимость с бэком)', () => {
    expect(tryonSlotLabel('HAT')).toBe('HAT');
  });
});
