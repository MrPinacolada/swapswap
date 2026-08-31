/**
 * B-88, редизайн карточки вещи в чужом профиле. Замки на то, ЧЕМ эта правка была, — иначе всё
 * перечисленное возвращается по одному, тихо и поодиночке.
 *
 * Этот jest компонентов не рендерит (см. jest.config.js — не jest-expo), поэтому свойства формы
 * проверяются двумя способами: поведением чистой функции (строка фактов) и ассертами по
 * ИСХОДНИКУ (приём из `lib/__tests__/photoPager.test.ts`, где так же заперты call-site'ы).
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { conditionLabel, itemFactsLine, itemFactsSpoken, sizeChipLabel } from '../../../lib/itemText';

const read = (name: string): string => {
  const text = readFileSync(join(__dirname, '..', name), 'utf8');
  // Промах по пути (файл переименовали) обязан упасть, а не тихо пройти пустой строкой.
  expect(text.length).toBeGreaterThan(0);
  return text;
};

const CARD = read('FeedCard.tsx');
const SKELETON = read('FeedCardSkeleton.tsx');

/** Спецификаторы одного импорта из `react-native` — чтобы отличить `Img` от `Image`. */
const reactNativeImports = (src: string): string[] => {
  const m = /import \{([^}]*)\} from 'react-native';/.exec(src);
  const inside = m?.[1] ?? '';
  return inside.split(',').map((s) => s.trim()).filter(Boolean);
};

describe('строка фактов о вещи', () => {
  it('размер и состояние — одной строкой через точку', () => {
    expect(itemFactsLine('APPAREL_44', 'LIKE_NEW')).toBe('р. 44 · почти новое');
  });

  it('без состояния остаётся один размер, без размера — одно состояние', () => {
    expect(itemFactsLine('APPAREL_44', null)).toBe('р. 44');
    expect(itemFactsLine(null, 'LIKE_NEW')).toBe('почти новое');
  });

  it('когда фактов нет вовсе — null, а не пустая строка', () => {
    // Пустая строка отрисовалась бы пустым `Text` и съела бы высоту: у строки фактов нет вида
    // «пусто», её просто нет (то же правило, что у бейджа размера).
    expect(itemFactsLine(null, null)).toBeNull();
    expect(itemFactsLine(undefined, undefined)).toBeNull();
    expect(itemFactsLine('', null)).toBeNull();
  });

  it('не заводит второй словарь — слова те же, что на других поверхностях', () => {
    expect(itemFactsLine('SHOE_40', null)).toBe(sizeChipLabel('SHOE_40'));
    expect(itemFactsLine(null, 'FAIR')).toBe(conditionLabel.FAIR);
  });

  it('незнакомое с бэка состояние молча выпадает, а не печатается кодом', () => {
    // Мобилка ездит OTA отдельно от бэкенда: значение, о котором клиент ещё не слышал, не должно
    // вылезти латиницей на карточку.
    const facts = itemFactsLine('APPAREL_44', 'WAT' as never);
    expect(facts).toBe('р. 44');
  });

  it('для скринридера размер произносится словом, а не «эр точка»', () => {
    expect(itemFactsSpoken('APPAREL_44', 'LIKE_NEW')).toBe('размер 44, почти новое');
    // Детский рост самоописателен и произносится как есть.
    expect(itemFactsSpoken('KIDS_H_92', null)).toBe('92 см');
    expect(itemFactsSpoken(null, null)).toBeNull();
  });
});

describe('карточка грида', () => {
  it('рисует фото через обёртку Img, а не сырым Image из react-native', () => {
    // Сырой `Image` был последней такой поверхностью в приложении: без blurhash, без общего с
    // шторкой кэша (то же фото качалось второй раз) и без плавного проявления.
    // Мета-проверка замка: пустой разбор импорта прошёл бы `not.toContain` молча.
    expect(reactNativeImports(CARD).length).toBeGreaterThan(0);
    expect(reactNativeImports(CARD)).not.toContain('Image');
    expect(CARD).not.toMatch(/<Image\b/);
    expect(CARD).toMatch(/<Img\b/);
  });

  it('даёт expo-image ключ ресайкла из хелпера, а не собранный руками', () => {
    // B-82: ключ идентифицирует ВЕЩЬ; номер кадра в нём означал бы «сотри содержимое вьюхи».
    expect(CARD).toMatch(/recyclingKey=\{photoRecyclingKey\(item\.id\)\}/);
  });

  it('показывает blurhash, который и так приезжает с лентой', () => {
    expect(CARD).toMatch(/blurhash=\{item\.photo_blurhashes/);
  });

  it('набрана фирменной гарнитурой, а не системным весом', () => {
    // В RN вес живёт в ФАЙЛЕ шрифта (theme.ts): `fontWeight` рендерит системным SF Pro / Roboto
    // посреди экрана, набранного Golos. Это были последние два вхождения во всей мобилке.
    expect(CARD).not.toMatch(/fontWeight/);
    expect(CARD).toMatch(/fontFamily: font\./);
  });

  it('кадр 4:5 — тот же ратио, что у соседнего грида одежды', () => {
    expect(CARD).toMatch(/FEED_CARD_PHOTO_RATIO = 0\.8/);
    expect(CARD).toMatch(/aspectRatio: FEED_CARD_PHOTO_RATIO/);
  });

  it('не резервирует место под вторую строку заголовка', () => {
    // Резерв оставлял дыру под однословным названием, а названия от нейромодерации именно такие
    // («Джинсы», «Пальто»). Высота карточек теперь равна ПО ПОСТРОЕНИЮ.
    expect(CARD).not.toMatch(/minHeight/);
    expect(CARD).toMatch(/numberOfLines=\{1\}/);
  });

  it('не повторяет двадцать раз чип расстояния', () => {
    // `distance_bucket` считается от района хозяйки — в её профиле он одинаков на всех вещах.
    expect(CARD).not.toMatch(/distanceLabel|distance_bucket/);
  });

  it('отвечает на палец', () => {
    expect(CARD).toMatch(/\(\{ pressed \}\)/);
    expect(CARD).toMatch(/haptics\.tick/);
  });

  it('называет вещь скринридеру вместе с фактами', () => {
    expect(CARD).toMatch(/accessibilityLabel=\{spoken \?/);
  });
});

describe('заглушка карточки', () => {
  it('берёт форму из констант карточки, а не переписывает числа', () => {
    // Иначе редизайн карточки молча осиротит заглушку, и грид дёрнется ровно в тот момент,
    // ради которого заглушка и стоит.
    expect(SKELETON).toMatch(/from '\.\/FeedCard'/);
    expect(SKELETON).toMatch(/aspectRatio: FEED_CARD_PHOTO_RATIO/);
    expect(SKELETON).toMatch(/FEED_CARD_TITLE_LINE/);
    expect(SKELETON).toMatch(/FEED_CARD_FACTS_LINE/);
  });

  it('не хранит собственного 4:3 и собственного резерва', () => {
    expect(SKELETON).not.toMatch(/4 \/ 3/);
    expect(SKELETON).not.toMatch(/minHeight/);
  });
});
