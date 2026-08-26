/** Чистые функции lib/wardrobe.ts (ревью-неблокер 2026-07-24): бакеты фильтра-чипов и
 * лейблы слотов примерки. Регрессия здесь тихо ломает и грид гардероба, и композер. */
import type { FavoriteState } from '../../types/favorite';
import { BUCKET_LABEL, WARDROBE_BUCKETS, bucketOf, canImportFavorite, collapseToBucket, favoriteBlockedLabel, isFavoriteImportListed, tryOnFigureLine, tryonSlotLabel, wardrobeFetchFailure } from '../wardrobe';

describe('collapseToBucket', () => {
  it('маппит 10 модераторских групп в 5 бакетов', () => {
    expect(collapseToBucket('TOPS')).toBe('TOPS');
    expect(collapseToBucket('OUTERWEAR')).toBe('OUTERWEAR'); // своя строка с 2026-08-25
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
  // формами и обе копии падали открыто (ревью правок 2026-08-20) — теперь оно одно и проверено.

  // Список состояний выведен из типа, а не написан руками: `satisfies` уронит ЭТОТ файл, если в
  // `FavoriteState` появится состояние, которого тут нет. Голый литерал молча остался бы неполным,
  // и «проверили все состояния» превратилось бы в «проверили те, про которые вспомнили».
  const ALL_STATES = Object.keys({
    available: 0,
    pending: 0,
    reserved: 0,
    paused: 0,
    gone: 0,
    mine: 0,
  } satisfies Record<FavoriteState, 0>) as FavoriteState[];

  // Состояние, которого клиент не знает: бэк уехал вперёд (например `charity_pending`).
  const FUTURE_STATE = 'charity_pending';

  it('принимает только available', () => {
    expect(canImportFavorite('available')).toBe(true);
    for (const s of ALL_STATES.filter((s) => s !== 'available')) {
      expect(canImportFavorite(s)).toBe(false);
    }
  });

  it('падает ЗАКРЫТО на неизвестном состоянии', () => {
    // Главное свойство. Появится новое состояние на бэке — тап не сработает, вместо того чтобы
    // вести человека в 404 про вещь, которую он видит перед собой. Список запрещённых (deny-list)
    // дал бы ровно обратное, и именно так баг и выглядел.
    expect(canImportFavorite(FUTURE_STATE)).toBe(false);
    expect(canImportFavorite('')).toBe(false);
  });

  it('плашка и гейт не разъезжаются ни на одном состоянии', () => {
    // Гейт тапа и подпись — два РАЗНЫХ поля таблицы, заполненных руками, и разъехаться они могут
    // в обе стороны: плитка с плашкой «Забронирована» и работающей кнопкой (importable забыли
    // снять) или мёртвый тап без объяснения (подпись забыли поставить). Проверяем на всех
    // известных состояниях И на неизвестном — именно неизвестное и разъезжалось.
    for (const s of [...ALL_STATES, FUTURE_STATE, '']) {
      expect(favoriteBlockedLabel(s) === null).toBe(canImportFavorite(s));
    }
  });

  it('объясняет причину там, где вещь остаётся в списке', () => {
    expect(favoriteBlockedLabel('reserved')).toBe('Забронирована');
    expect(favoriteBlockedLabel('paused')).toBe('Обновляется');
    expect(favoriteBlockedLabel('gone')).toBe('Уже ушла');
    // Неизвестное состояние: нейтральная подпись вместо пустоты — без неё плитка выглядела бы
    // добавляемой (значок «+»), хотя тап уже закрыт.
    expect(favoriteBlockedLabel(FUTURE_STATE)).toBe('Недоступна');
  });

  it('не придумывает причину для добавляемого', () => {
    expect(favoriteBlockedLabel('available')).toBeNull();
  });

  it('прячет из шторки только свои вещи и то, что на модерации', () => {
    // Второй бывший deny-list (локальный `HIDDEN_STATES` компонента). Неизвестное состояние
    // ПОКАЗЫВАЕМ: исчезнувший лайк читается как «приложение потеряло сохранённое», а мёртвого
    // тапа больше нет — его закрыл allow-list выше.
    expect(isFavoriteImportListed('mine')).toBe(false);
    expect(isFavoriteImportListed('pending')).toBe(false);
    for (const s of ALL_STATES.filter((s) => s !== 'mine' && s !== 'pending')) {
      expect(isFavoriteImportListed(s)).toBe(true);
    }
    expect(isFavoriteImportListed(FUTURE_STATE)).toBe(true);
  });
});

describe('tryOnFigureLine', () => {
  it('не выдаёт «не выбрана» за «ничего не показываем»', () => {
    // Главный случай. Сервер и без выбора рисует образ на средней фигуре, поэтому подпись обязана
    // сказать про неё вслух: человек уже смотрит на чужое тело. Пустая строка тут — регрессия.
    expect(tryOnFigureLine({ chosen_preset_id: null, chosen_url: null })).toBe(
      'Пока показываем на средней фигуре',
    );
  });

  it('различает готовую фигуру и своё фото', () => {
    expect(tryOnFigureLine({ chosen_preset_id: 'l', chosen_url: 'https://s3/models/l.jpg' })).toBe(
      'Образы показываем на этой фигуре',
    );
    expect(tryOnFigureLine({ chosen_preset_id: null, chosen_url: 'https://s3/tryon-model/x.jpg' })).toBe(
      'Образы показываем на твоём фото',
    );
  });

  it('молчит, пока модель не загружена (скелетон вместо догадки)', () => {
    expect(tryOnFigureLine(null)).toBeNull();
  });

  it('нигде не называет размер фигуры', () => {
    // Запрет UX-гейта: подпись про СЕБЯ «я L» — самооценка тела. Идентификаторы пресетов
    // (`xs`…`xl`) внутренние и наружу не выходят ни в каком виде.
    const lines = [
      tryOnFigureLine({ chosen_preset_id: 'xs', chosen_url: 'u' }),
      tryOnFigureLine({ chosen_preset_id: 'xl', chosen_url: 'u' }),
      tryOnFigureLine({ chosen_preset_id: null, chosen_url: 'u' }),
      tryOnFigureLine({ chosen_preset_id: null, chosen_url: null }),
    ];
    for (const line of lines) {
      expect(line).not.toMatch(/\b(XS|S|M|L|XL)\b/i);
    }
  });
});

describe('wardrobeFetchFailure', () => {
  // Дефект 2026-08-26, найденный обеими линиями проверки независимо: отказ ручки гардероба был
  // один на все коды, и постоянный отказ носил одежду транзиентного — «не получилось, повторить».
  // Человек жал повтор по кругу, потому что 403 сам собой не проходит.
  it('403 — ограничение аккаунта: повтор не поможет ни сейчас, ни завтра', () => {
    expect(wardrobeFetchFailure(403)).toBe('blocked');
  });

  it('404 — ручки на сервере нет: это про выкат, а не про человека', () => {
    // Бэкенд старше приехавшего OTA либо серверный флаг гардероба выключен (он читается живьём, и
    // роутер `/wardrobe/*` отвечает 404 целиком).
    expect(wardrobeFetchFailure(404)).toBe('absent');
  });

  it('связь, таймаут и 5xx — временный отказ, и вот тут повтор честен', () => {
    // `status === 0` — транспортный отказ `api()`: сеть или потолок ожидания.
    for (const s of [0, 500, 502, 503, 504]) expect(wardrobeFetchFailure(s)).toBe('transient');
  });

  it('незнакомый код падает в transient — предложить повтор дешевле, чем промолчать', () => {
    // Промолчать там, где повтор бы помог, стоит входа в фичу; лишняя кнопка стоит минуты.
    for (const s of [400, 401, 409, 418, 429]) expect(wardrobeFetchFailure(s)).toBe('transient');
  });
});
