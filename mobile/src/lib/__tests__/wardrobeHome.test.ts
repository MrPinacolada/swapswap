import {
  DEFICIT_LINE_OWN_MIN,
  SEED_OWN_MAX,
  SORT_DECK_CAP,
  SORT_ENTRY_OWN_MIN,
  WARDROBE_CHIPS_FROM,
  WARDROBE_SEARCH_FROM,
  filterWardrobeItems,
  hasLivePublication,
  ownCount,
  sortSummaryLines,
  tileMarker,
  wardrobeHomeState,
  wardrobeSizeBucket,
} from '../wardrobeHome';
import type { WardrobeItem } from '../../types/wardrobe';

function item(over: Partial<WardrobeItem> & { id: number }): WardrobeItem {
  return {
    source_type: 'OWN',
    item_id: null,
    title: null,
    group_key: 'TOPS',
    custom_category_id: null,
    warmth: null,
    bg_status: 'DONE',
    display_mode: 'AUTO',
    has_cutout: true,
    photo: 'https://example/p.png',
    given_away: false,
    ...over,
  };
}

describe('wardrobeSizeBucket', () => {
  it('bins sizes into the five telemetry buckets', () => {
    expect(wardrobeSizeBucket(0)).toBe('0');
    expect(wardrobeSizeBucket(1)).toBe('1-2');
    expect(wardrobeSizeBucket(2)).toBe('1-2');
    expect(wardrobeSizeBucket(3)).toBe('3-5');
    expect(wardrobeSizeBucket(5)).toBe('3-5');
    expect(wardrobeSizeBucket(6)).toBe('6-11');
    expect(wardrobeSizeBucket(11)).toBe('6-11');
    expect(wardrobeSizeBucket(12)).toBe('12+');
    expect(wardrobeSizeBucket(400)).toBe('12+');
  });

  it('never reports a negative count as a live bucket', () => {
    expect(wardrobeSizeBucket(-1)).toBe('0');
  });
});

describe('wardrobeHomeState', () => {
  it('is empty only when the wardrobe holds nothing at all', () => {
    expect(wardrobeHomeState(0, 0)).toBe('empty');
  });

  it('stays in seed while own items are at or below the threshold', () => {
    // Чужие снимки из избранного шкаф НЕ наполняют: 39% медианного шкафа — они (D-108).
    expect(wardrobeHomeState(0, 9)).toBe('seed');
    expect(wardrobeHomeState(SEED_OWN_MAX, 20)).toBe('seed');
  });

  it('becomes filled one own item past the threshold', () => {
    expect(wardrobeHomeState(SEED_OWN_MAX + 1, SEED_OWN_MAX + 1)).toBe('filled');
  });
});

describe('пороги раскрытия', () => {
  it('идут по возрастанию: seed → нехватка → разбор и поиск → бирки', () => {
    // Разъезд этих чисел с доком ловится тут, а не глазами на четырёх состояниях экрана.
    expect(SEED_OWN_MAX).toBeLessThan(DEFICIT_LINE_OWN_MIN);
    expect(DEFICIT_LINE_OWN_MIN).toBeLessThan(SORT_ENTRY_OWN_MIN);
    // D-142: разбор и поиск открываются ОДНОВРЕМЕННО (владелец: «от 10 вещей... ровно как и
    // возможность текстового поиска по ним»). Порог разбора считается по СВОИМ вещам, поиска — по
    // всем, поэтому равенство чисел не значит равенство условий: у шкафа из чужих снимков поиск
    // появится раньше разбора, и это правильно — искать есть что, разбирать нечего.
    expect(SORT_ENTRY_OWN_MIN).toBe(WARDROBE_SEARCH_FROM);
    expect(WARDROBE_SEARCH_FROM).toBeLessThan(WARDROBE_CHIPS_FROM);
  });
});

describe('hasLivePublication', () => {
  it('treats a server that never mentioned the field as «no publication»', () => {
    expect(hasLivePublication({ item_status: undefined })).toBe(false);
    expect(hasLivePublication({ item_status: null })).toBe(false);
    expect(hasLivePublication({ item_status: '' })).toBe(false);
  });

  it('counts every non-terminal status as live', () => {
    for (const st of ['PENDING', 'NEEDS_REVIEW', 'ACTIVE', 'PENDING_ACCEPTANCE', 'RESERVED']) {
      expect(hasLivePublication({ item_status: st })).toBe(true);
    }
  });

  it('frees the item again after a terminal status', () => {
    for (const st of ['REJECTED', 'WITHDRAWN', 'HANDED_OVER', 'CHARITY_PENDING']) {
      expect(hasLivePublication({ item_status: st })).toBe(false);
    }
  });
});

describe('ownCount', () => {
  it('counts OWN rows only', () => {
    expect(
      ownCount([item({ id: 1 }), item({ id: 2, source_type: 'FEED_ITEM' }), item({ id: 3 })]),
    ).toBe(2);
  });
});

describe('filterWardrobeItems', () => {
  const items = [
    item({ id: 1, group_key: 'TOPS', title: 'Белая рубашка' }),
    item({ id: 2, group_key: 'BOTTOMS', title: 'Джинсы Zara' }),
    item({ id: 3, group_key: 'TOPS', custom_category_id: 7, title: 'Кардиган' }),
    item({ id: 4, source_type: 'FEED_ITEM', group_key: 'DRESSES', title: null }),
  ];

  it('«Все» returns everything', () => {
    expect(filterWardrobeItems(items, 'ALL').map((i) => i.id)).toEqual([1, 2, 3, 4]);
  });

  it('a bucket skips items that live on a custom shelf (D-94)', () => {
    expect(filterWardrobeItems(items, 'TOPS').map((i) => i.id)).toEqual([1]);
  });

  it('a shelf filters by its own id', () => {
    expect(filterWardrobeItems(items, 'c7').map((i) => i.id)).toEqual([3]);
  });

  it('«Избранное» is a cross-cut over source, not a bucket', () => {
    expect(filterWardrobeItems(items, 'FEED').map((i) => i.id)).toEqual([4]);
  });

  it('search is case- and position-insensitive and combines with the chip', () => {
    expect(filterWardrobeItems(items, 'ALL', 'ЗАРА').map((i) => i.id)).toEqual([]);
    expect(filterWardrobeItems(items, 'ALL', 'zara').map((i) => i.id)).toEqual([2]);
    expect(filterWardrobeItems(items, 'ALL', 'ка').map((i) => i.id)).toEqual([1, 3]);
    expect(filterWardrobeItems(items, 'TOPS', 'ка').map((i) => i.id)).toEqual([1]);
  });

  it('an untitled item survives only an empty query', () => {
    expect(filterWardrobeItems(items, 'FEED', '   ').map((i) => i.id)).toEqual([4]);
    expect(filterWardrobeItems(items, 'FEED', 'платье')).toEqual([]);
  });
});

describe('sortSummaryLines', () => {
  it('prints only what actually happened, in a fixed order', () => {
    expect(sortSummaryLines({ keep: 5, give: 2 }).map((r) => r.text)).toEqual([
      'Оставила себе — 5',
      'Отдаю даром — 2',
    ]);
  });

  it('drops zero rows', () => {
    expect(sortSummaryLines({ keep: 0, give: 3 }).map((r) => r.key)).toEqual(['give']);
  });

  it('says nothing at all when nothing was decided', () => {
    expect(sortSummaryLines({ keep: 0, give: 0 })).toEqual([]);
  });
});

describe('tileMarker', () => {
  const it_ = (over: Record<string, unknown>) =>
    ({ given_away: false, item_status: null, ...over }) as never;

  it('доступная вещь метки не получает — иначе метку получат почти все', () => {
    expect(tileMarker(it_({}))).toBeNull();
    expect(tileMarker(it_({ item_status: undefined }))).toBeNull();
  });

  it('публикация в ленте и на модерации вещь НЕ забирает', () => {
    // Вещь лежит в шкафу, из неё собирают образы. Метка тут была бы шумом — владелец срезал её
    // прямо на просмотре первой версии.
    for (const st of ['ACTIVE', 'PENDING', 'NEEDS_REVIEW', 'REJECTED', 'WITHDRAWN'] as const) {
      expect(tileMarker(it_({ item_status: st }))).toBeNull();
    }
  });

  it('недоступна — когда вещи фактически нет или она вот-вот уедет', () => {
    for (const st of ['HANDED_OVER', 'RESERVED', 'PENDING_ACCEPTANCE', 'UNAVAILABLE'] as const) {
      expect(tileMarker(it_({ item_status: st }))).toEqual({ label: 'Недоступна' });
    }
  });

  it('своя отданная вещь называется своим словом', () => {
    expect(tileMarker(it_({ given_away: true, item_status: 'HANDED_OVER' }))).toEqual({
      label: 'Отдана',
    });
  });

  it('состояние снимается само: сделку отменили — вещь снова доступна', () => {
    expect(tileMarker(it_({ item_status: 'RESERVED' }))).not.toBeNull();
    expect(tileMarker(it_({ item_status: 'ACTIVE' }))).toBeNull();
  });

  it('незнакомый статус читается как ДОСТУПНА, а не наоборот', () => {
    // OTA доезжает раньше сервера. Прочитай мы «всё кроме известного» как недоступное — новый
    // статус завесил бы плашками половину шкафа.
    expect(tileMarker(it_({ item_status: 'SOMETHING_NEW' }))).toBeNull();
  });
});
