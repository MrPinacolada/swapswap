/** Чистые функции lib/wardrobe.ts (ревью-неблокер 2026-07-24): бакеты фильтра-чипов и
 * лейблы слотов примерки. Регрессия здесь тихо ломает и грид гардероба, и композер. */
import { BUCKET_LABEL, WARDROBE_BUCKETS, bucketOf, canImportFavorite, collapseToBucket, favoriteBlockedLabel, tryonSlotLabel } from '../wardrobe';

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

describe('импорт из избранного в гардероб', () => {
  // Зеркало `wardrobe_service.add_feed_item`: бэк принимает только ACTIVE-вещь не-владельца, что
  // в терминах избранного ровно `available`. Раньше правило жило в ДВУХ компонентах разными
  // формами и одна копия падала открыто (ревью правок 2026-08-20) — теперь оно одно и проверено.
  const ALL_STATES = ['available', 'pending', 'reserved', 'paused', 'gone', 'mine'] as const;

  it('принимает только available', () => {
    expect(canImportFavorite('available')).toBe(true);
    for (const s of ALL_STATES.filter((s) => s !== 'available')) {
      expect(canImportFavorite(s)).toBe(false);
    }
  });

  it('падает ЗАКРЫТО на неизвестном состоянии', () => {
    // Главное свойство. Появится новое состояние на бэке — кнопка не покажется, вместо того
    // чтобы вести человека в 404 про вещь, которую он видит перед собой. Список запрещённых
    // (deny-list) дал бы ровно обратное, и именно так баг и выглядел.
    expect(canImportFavorite('some_future_state')).toBe(false);
    expect(canImportFavorite('')).toBe(false);
  });

  it('объясняет причину там, где вещь остаётся в списке', () => {
    expect(favoriteBlockedLabel('reserved')).toBe('Забронирована');
    expect(favoriteBlockedLabel('paused')).toBe('Обновляется');
    expect(favoriteBlockedLabel('gone')).toBe('Уже ушла');
  });

  it('не придумывает причину для добавляемого и для скрытых состояний', () => {
    // `available` рисуется обычной плиткой; `mine`/`pending` в импорт вообще не попадают —
    // плашка для них означала бы, что мы их показываем.
    expect(favoriteBlockedLabel('available')).toBeUndefined();
    expect(favoriteBlockedLabel('mine')).toBeUndefined();
    expect(favoriteBlockedLabel('pending')).toBeUndefined();
  });
});
