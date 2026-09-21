/**
 * Замки на «двери» со стороны колоды (docs/architecture/doors-card-spec.md §1–3, §6).
 *
 * Этот jest компонентов не рендерит (jest.config.js — не jest-expo), поэтому проверяем ИСХОДНИК:
 * тот же приём, что в `feedCard.test.ts` и `lib/__tests__/photoPager.test.ts`. Ассерты по тексту
 * ловят не «работает ли», а «не вернулось ли обратно» — а вернуться здесь может ровно то, что
 * решением уже убрали: заметка на закрытой карточке, белый текст на светлом фото, живые жесты
 * колоды под открытым детальным экраном.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const read = (name: string): string => {
  const text = readFileSync(join(__dirname, '..', name), 'utf8');
  // Промах по пути (файл переименовали) обязан упасть, а не тихо пройти пустой строкой.
  expect(text.length).toBeGreaterThan(0);
  return text;
};

// «Карточка» здесь — это её ДВА файла: сама карточка и её «одежда» (`CardChrome`), вынесенная
// 2026-09-10 в общий компонент с копией карточки внутри дверей. Разделение чисто техническое:
// человек видит один объект, и все замки ниже — про то, что он видит. Отдельный файл появился
// потому, что копия обязана совпадать с оригиналом попиксельно, а второй экземпляр разметки
// разъезжается с первым на первой же правке.
const SWIPE_CARD = read('SwipeCard.tsx');
// Второй экран карточки (тест «Подробнее 2», owner 2026-09-11) — это «вся информация», включая
// заметку хозяйки; замки закрытой карточки ниже проверяют только её ПЕРВЫЙ экран.
const infoPageAt = SWIPE_CARD.indexOf('function CardInfoPage');
expect(infoPageAt).toBeGreaterThan(0);
const CARD = [SWIPE_CARD.slice(0, infoPageAt), read('CardChrome.tsx')].join('\n');
const CHROME = read('CardChrome.tsx');
const DECK = read('SwipeDeck.tsx');

describe('закрытая карточка стала тише (§1)', () => {
  it('заметка хозяйки с неё уехала — её место в детальном экране', () => {
    // `condition_note` — единственная строка карточки, которую читают дольше секунды. На закрытой
    // она конкурировала с названием и ручкой; вернуть её сюда значит отменить решение владельца.
    expect(CARD).not.toMatch(/item\.condition_note/);
    expect(CARD).not.toMatch(/styles\.note/);
  });

  it('чипы изъянов ОСТАЛИСЬ: это политика B-84 «изъяны до решения», а не украшение', () => {
    expect(CARD).toMatch(/defectChips\(item\.defect_flags\)/);
    expect(CARD).toMatch(/styles\.defectChip/);
  });

  it('скрима-плиты нет, есть виньетка; тень заголовка остаётся (owner 2026-09-15)', () => {
    expect(CARD).toMatch(/Скрима нет \(owner/);
    expect(CARD).toMatch(/textShadowColor/);
    expect(CHROME).toMatch(/const VIGNETTE_H = 290;/);
  });
});

describe('ручка «Подробнее» (§2)', () => {
  it('пилюля есть, подписана словом и названа скринридеру: «о вещи» у вещи, «о товаре» у товара', () => {
    expect(CARD).toMatch(/Подробнее/);
    expect(CARD).toMatch(/accessibilityRole="button"/);
    // SHOP_FEED (D-0.20): одна карточка на вещь и товар, подпись идёт от предмета. Оба текста
    // заперты: «о вещи» не должно пропасть, «о товаре» не должно стать «о вещи».
    expect(CARD).toMatch(/accessibilityLabel=\{subject\.handleLabel\}/);
    expect(CARD).toMatch(/handleLabel: 'Подробнее о вещи',/);
    expect(CARD).toMatch(/handleLabel: 'Подробнее о товаре',/);
    expect(CARD).not.toMatch(/accessibilityLabel="Подробнее о вещи"/);
  });

  it('стоит в одном ряду с названием и не ужимается', () => {
    expect(CARD).toMatch(/titleRow: \{[^}]*justifyContent: 'space-between'/);
    expect(CARD).toMatch(/handle: \{\s*flexShrink: 0/);
    expect(CARD).toMatch(/borderWidth: 1\.5/);
  });

  it('приоритет сжатия задан явно: режется название, НИКОГДА не пилюля', () => {
    // Симулятор 09/10 против 13: с `flex: 1` на заголовке порядок сжатия зависел от ширин
    // контента и переворачивался — на одних карточках многоточие ловил заголовок, на других
    // flexbox добирался до пилюли и печатал «Подробне ›». Обрезанная ручка перестаёт быть
    // аффордансом; обрезанное название остаётся названием. Поэтому явные flexShrink с обеих
    // сторон, `minWidth: 0` на тексте-жертве и никакого maxWidth на пилюле.
    expect(CARD).toMatch(/title: \{ flexShrink: 1, minWidth: 0/);
    expect(CARD).not.toMatch(/title: \{ flex: 1/);
    expect(CARD).toMatch(/handleText: \{ flexShrink: 0/);
    const handleBlock = /handle: \{[\s\S]*?\n {2}\},/.exec(CARD);
    expect(handleBlock).not.toBeNull();
    expect(handleBlock?.[0]).not.toMatch(/maxWidth/);
  });

  it('высота пилюли — именованная константа, и её видно снаружи', () => {
    // Детальный экран строит нижнюю панель под ту же метрику: голое «32» в двух файлах разъедется
    // молча, и ручка дрогнет ровно в кадре открытия дверей.
    expect(CARD).toMatch(/export const HANDLE_H = 32;/);
    expect(CARD).toMatch(/height: HANDLE_H,/);
  });

  it('ручка компактная, и название не уходит в многоточие', () => {
    // Симулятор 2026-09-10: пилюля в полном кегле занимала треть ряда (~116pt), и обрезалось
    // КАЖДОЕ название сида. Название — первое, что читают на карточке; многоточие в нём дороже
    // пары пунктов кегля. Высота пилюли при этом не трогается: тап ловит вся полоса, не пилюля.
    expect(CARD).toMatch(
      /handleText: \{ flexShrink: 0, fontFamily: font\.semibold, fontSize: 12 \}/,
    );
    expect(CARD).toMatch(/export const HANDLE_PAD_X = 10;/);
    expect(CARD).toMatch(/paddingHorizontal: HANDLE_PAD_X,/);
    expect(CARD).toMatch(/export const HANDLE_CHEVRON = 12;/);
    expect(CARD).toMatch(/name="chevron-forward" size=\{HANDLE_CHEVRON\}/);
    expect(CARD).toMatch(/fontFamily: font\.bold, fontSize: 20,/);
  });

  it('название встаёт в ДВЕ строки, а не в многоточие', () => {
    // Даже с компактной пилюлей 18 знаков в строку не влезали, и обрезалось почти каждое название
    // сида. Полоса прибита к низу карточки абсолютом — вторая строка растит её ВВЕРХ, ничего под
    // ней не двигается, пилюля остаётся по центру ряда.
    // Название — обычный `Text` в потоке полосы: двери увозят полосу целиком, ничего не меряют и
    // не подменяют (редакция §4б, 2026-09-10).
    const title =
      /<Text style=\{\[styles\.title, band\.title\]\} numberOfLines=\{2\}>[\s\S]*?<\/Text>/.exec(
        CHROME,
      );
    expect(title).not.toBeNull(); // мета-замок: пустой разбор прошёл бы toMatch молча
    expect(title?.[0]).toMatch(/numberOfLines=\{2\}/);
    // `subject.title`, не `item.title`: с D-0.20 одежда одна на вещь и товар, название берётся из
    // общей формы предмета (`itemSubject` / `productSubject`), а у вещи это по-прежнему `item.title`.
    expect(title?.[0]).toMatch(/\{subject\.title\}/);
    expect(CHROME).toMatch(/title: item\.title,/);
    expect(CARD).toMatch(/titleRow: \{[^}]*alignItems: 'center'/);
  });

  it('двум строкам дан воздух: интерлиньяж и зазор до ряда чипов', () => {
    // Дефолтный интерлиньяж прижимал вторую строку к чипам, и заголовок с фактами слипались.
    expect(CARD).toMatch(/fontSize: 20, lineHeight: 25 \}/);
    const info = /info: \{[\s\S]*?\n {2}\},/.exec(CARD);
    expect(info).not.toBeNull();
    expect(info?.[0]).toMatch(/gap: 12,/);
    // Полоса по-прежнему растёт ВВЕРХ: она прибита к низу карточки, а не к верху.
    expect(info?.[0]).toMatch(/position: 'absolute'/);
    expect(info?.[0]).toMatch(/bottom: 46,/);
    expect(info?.[0]).not.toMatch(/\btop:/);
  });

  it('хинт — ОДИН раз на холодный старт и не при reduced motion', () => {
    // Модульный флаг, как у шеврона листания: переживает ремоунт карточки, сбрасывается запуском.
    expect(CARD).toMatch(/let handleHintShown = false/);
    expect(CARD).toMatch(/if \(!active \|\| handleHintShown \|\| reduceMotion\) return/);
    expect(CARD).toMatch(/HANDLE_HINT_DELAY_MS = 900/);
    expect(CARD).toMatch(/withSequence\(/);
    expect(CARD).toMatch(/withTiming\(1\.06/);
    expect(CARD).toMatch(/useReducedMotion\(\)/);
  });

  it('флаг сгорает, только когда пульс ДЕЙСТВИТЕЛЬНО пошёл', () => {
    // Через `withDelay` флаг взводился в момент запуска: свайпнула карточку за те же 900 мс —
    // единственный на весь холодный старт хинт потрачен, а показан не был. Поэтому настоящий
    // таймер, присвоение флага ВНУТРИ него и снятие таймера на размонтировании.
    const effect = /const timer = setTimeout\(\(\) => \{[\s\S]*?\}, HANDLE_HINT_DELAY_MS\);/.exec(
      CARD,
    );
    expect(effect).not.toBeNull();
    expect(effect?.[0]).toMatch(/handleHintShown = true/);
    expect(CARD).toMatch(/return \(\) => clearTimeout\(timer\);/);
    // И флаг больше нигде не взводится — иначе замок выше проверяет пустое место.
    expect(CARD.match(/handleHintShown = true/g)).toHaveLength(1);
    expect(CARD).not.toMatch(/withDelay\(\s*HANDLE_HINT_DELAY_MS/);
  });

  it('пилюля визуальная: своего обработчика нажатия у неё нет — тап ловит дека', () => {
    // Собственный Pressable/onPress здесь дрался бы со свайпом, главным жестом экрана.
    const handle = /<Animated\.View\s+style=\{\[styles\.handle[\s\S]*?<\/Animated\.View>/.exec(
      CARD,
    );
    expect(handle).not.toBeNull(); // мета-замок: пустой разбор прошёл бы not.toMatch молча
    expect(handle?.[0]).not.toMatch(/onPress/);
  });
});

describe('тема полосы под фото (§3)', () => {
  it('дека считает тему по blurhash текущего кадра и отдаёт карточке', () => {
    expect(DECK).toMatch(
      /import \{ bandThemeFor, blurhashBandLuma \} from '\.\.\/\.\.\/lib\/bandLuma'/,
    );
    expect(DECK).toMatch(/const hash = item\.photo_blurhashes\?\.\[photoIndex\]/);
    expect(DECK).toMatch(/bandTheme: bandThemeFor\(blurhashBandLuma\(hash\)\)/);
    // Мемо по вещи + индексу кадра: декод не должен ехать на каждый кадр драга соседней карточки.
    expect(DECK).toMatch(/\}, \[item\.photo_blurhashes, photoIndex\]\);/);
    expect(DECK).toMatch(/bandTheme=\{bandTheme\}/);
  });

  it('карточка красит темой и заголовок, и чипы, и изъяны', () => {
    // Половинчатая тема хуже отсутствующей: ink-заголовок над белыми чипами читается как баг.
    for (const key of ['title', 'chip', 'chipText', 'defectChip', 'defectText']) {
      expect(CARD).toMatch(new RegExp(`band\\.${key}\\b`));
    }
  });

  it('у пилюли СВОЙ тон: она стоит над другим куском фотографии', () => {
    // Кадр 16: светлая стена слева (полоса → light), чёрная рубашка справа под пилюлей. Общая
    // тема печатала ink-кольцо и ink-текст поверх чёрного — «…добнее ›».
    expect(DECK).toMatch(/pillTone: bandThemeFor\(blurhashBandLuma\(hash, 0\.62, 1, 1, 0\.7\)\)/);
    expect(DECK).toMatch(/pillTone=\{pillTone\}/);
    // Под виньеткой (2026-09-15) полоса и пилюля всегда тёмные, но идут по-прежнему разными
    // ссылками. Под стеклом (SHOP_FEED, D-0.20) виньетки нет, и тема снова по яркости кадра —
    // области полосы, левые 70 % для полосы и правые 30 % для пилюли (`lib/glassBand.glassPlan`).
    // Без флага — ровно прежнее `BAND.dark` для обеих.
    expect(CARD).toMatch(/const band = SHOP_FEED \? BAND\[glass\.theme\] : BAND\.dark;/);
    expect(CARD).toMatch(/const pill = SHOP_FEED \? BAND\[glass\.pillTheme\] : BAND\.dark;/);
    expect(CARD).toMatch(/source=\{VIGNETTE\}/);
    expect(CARD).toMatch(/resizeMode="stretch"/);
    // Все три части пилюли идут за pill, а не за band: половинчатая пилюля — тот же баг, вид сбоку.
    for (const key of ['handle', 'handleText', 'handleFg']) {
      expect(CARD).toMatch(new RegExp(`pill\\.${key}\\b`));
      expect(CARD).not.toMatch(new RegExp(`band\\.${key}\\b`));
    }
  });

  it('обе темы описаны целиком — светлая не «доедает» тёмную', () => {
    expect(CARD).toMatch(/const BAND = \{/);
    expect(CARD).toMatch(/satisfies Record<BandTheme, unknown>/);
    // Значения из таблицы спеки, дословно.
    expect(CARD).toMatch(/textShadowColor: 'rgba\(255,255,255,0\.55\)'/);
    expect(CARD).toMatch(/defectChipLight: \{ backgroundColor: 'rgba\(39,33,40,0\.55\)' \}/);
    expect(CARD).toMatch(/handleLight: \{ borderColor: 'rgba\(39,33,40,0\.85\)' \}/);
    expect(CARD).toMatch(/handleDark: \{ borderColor: 'rgba\(255,255,255,0\.85\)' \}/);
  });

  it('светлые факт-чипы имеют настоящую подложку, а не 8% чернил', () => {
    // Кадр 16: 8% по фотографии не заливка — чипы читались как рассыпанный текст и пропадали
    // совсем над оранжевой и чёрной вещью. Матовый белый работает и на бумаге, и на одежде.
    const chipLight = /chipLight: \{[\s\S]*?\n {2}\},/.exec(CARD);
    expect(chipLight).not.toBeNull(); // мета-замок: пустой разбор прошёл бы toMatch молча
    expect(chipLight?.[0]).toMatch(/backgroundColor: 'rgba\(255,255,255,0\.78\)'/);
    expect(chipLight?.[0]).toMatch(/borderWidth: 1,/);
    expect(chipLight?.[0]).toMatch(/borderColor: 'rgba\(39,33,40,0\.12\)'/);
    expect(CARD).not.toMatch(/rgba\(39,33,40,0\.08\)/);
    // Тёмная тема не тронута: там 22% белого по фото читаются.
    expect(CARD).toMatch(/chipDark: \{ backgroundColor: 'rgba\(255,255,255,0\.22\)' \}/);
  });
});

describe('тон ВЕРХА кадра: сегмент-бар и «Примерить» (§3)', () => {
  const DASHES = read('PhotoDashes.tsx');
  const TRYON = read('TryOnBadge.tsx');

  it('верх меряется отдельно от полосы — это разные куски фотографии', () => {
    // Кадр «светлая стена сверху, тёмный пол снизу» разводит их в противоположные стороны: одной
    // темы на всё не хватает, и невидимым оказывается то одно, то другое.
    expect(DECK).toMatch(/blurhashBandLuma\(hash, 0, 1, 0\.16\)/);
    expect(DECK).toMatch(/topTone: bandThemeFor/);
    // Все тона в ОДНОМ мемо: тот же хэш декодируется один раз.
    expect(DECK).toMatch(/const \{ bandTheme, topTone, pillTone \} = useMemo\(/);
    expect(DECK).toMatch(/tone=\{topTone\}/);
  });

  it('карточка раздаёт тон обоим верхним элементам', () => {
    expect(CARD).toMatch(/<PhotoDashes count=\{count\} index=\{idx\} tone=\{tone\} \/>/);
    expect(CARD).toMatch(/<TryOnBadge compact=\{fit\.tryOnCompact\} tone=\{tone\} \/>/);
    // Ценовой чип не трогаем: у него собственная заливка primaryDeep, он читается на любом фото.
    expect(CARD).toMatch(/backgroundColor: color\.primaryDeep/);
  });

  it('по умолчанию тон «dark» — прежний вид для вызовов, которым считать его неоткуда', () => {
    // Шторки вещи ставят чёрточки без тона (blurhash там не считается); молчаливая смена вида
    // там была бы регрессом, а не фичей.
    expect(CARD).toMatch(/tone = 'dark',/);
    expect(DASHES).toMatch(/tone = 'dark' \}: Props/);
    expect(TRYON).toMatch(/tone = 'dark',/);
    expect(TRYON).toMatch(/export type TryOnTone = 'dark' \| 'light'/);
  });

  it('светлый вариант чёрточек — чернильный, а не «чуть менее белый»', () => {
    expect(DASHES).toMatch(/dashOnLight: \{ backgroundColor: 'rgba\(39,33,40,0\.85\)' \}/);
    expect(DASHES).toMatch(/dashLight: \{ backgroundColor: 'rgba\(39,33,40,0\.25\)' \}/);
  });

  it('длинных полос SegmentBar больше нет нигде: шторки вещи тоже на чёрточках (owner 2026-09-16)', () => {
    for (const f of [
      '../favorites/FavoriteDetailSheet.tsx',
      '../deals/DealItemSheet.tsx',
      '../items/ItemPreviewSheet.tsx',
    ]) {
      const src = read(f);
      expect(src).not.toMatch(/SegmentBar/);
      expect(src).toMatch(/<PhotoDashes count=/);
    }
  });

  it('«Try on» — белая пилюля в градиентной рамке с искрами, от тона не зависит (референс 2026-09-14)', () => {
    // Тон принимается ради общего интерфейса ряда, но материал не переворачивает: белое с
    // чернильным словом стоит на любом фото. Рамка — растянутый растр под клипом пилюли, без
    // SVG и масок; слово по-английски по решению владельца.
    for (const part of ['l', 'm', 'r']) {
      expect(TRYON).toContain(`require('../../assets/tryon-ring-${part}.png')`);
    }
    expect(TRYON).toMatch(
      /ring: \{\s*height: PILL_H,\s*borderRadius: radius\.pill,\s*overflow: 'hidden',\s*padding: RING_W/,
    );
    expect(TRYON).toMatch(/backgroundColor: 'rgba\(255,255,255,0\.62\)',\s*\}/);
    expect(TRYON).toMatch(/text: \{ color: color\.ink, fontFamily: font\.medium/);
    expect(TRYON).toMatch(/const RING_W = 1;/);
    expect(TRYON).toMatch(/name="sparkles-outline"/);
    expect(TRYON).toMatch(/>\s*Try on\s*</);
    expect(TRYON).not.toMatch(/withRepeat|pillLight|shirt-outline|>\s*Примерить\s*</);
  });
});

describe('тап-зона и порядок разбора тапа (§2)', () => {
  it('инфо-блок меряется onLayout и уезжает в деку', () => {
    expect(CARD).toMatch(/onInfoLayout\?\.\(\{ x, y, w, h \}\)/);
    expect(DECK).toMatch(/onInfoLayout=\{onInfoLayout\}/);
    expect(DECK).toMatch(/infoFrame\.value = f/);
  });

  it('порядок зон: примерка → владелица → инфо-блок (второй экран) → листание фото', () => {
    // Порядок — это решение, а не случайность: owner-чип лежит ВНУТРИ инфо-блока и обязан
    // проверяться раньше, иначе профиль хозяйки станет недостижим одним тапом.
    // Считаем от зоны примерки: ветка второго экрана стоит выше и тоже зовёт openOwner.
    const tryOn = DECK.indexOf('runOnJS(openTryOn)');
    const owner = DECK.indexOf('runOnJS(openOwner)', tryOn);
    const info = DECK.indexOf('runOnJS(openInfo)', tryOn);
    const photo = DECK.indexOf('runOnJS(stepPhoto)(e.x <');
    expect(tryOn).toBeGreaterThan(0);
    expect(owner).toBeGreaterThan(tryOn);
    expect(info).toBeGreaterThan(owner);
    expect(photo).toBeGreaterThan(info);
  });

  it('тап по полосе тикает хаптикой и открывает второй экран; вся полоса — ручка, не пилюля', () => {
    const body = /const openInfo = useCallback\(\(\) => \{[\s\S]*?\}, \[\]\);/.exec(DECK);
    expect(body).not.toBeNull(); // мета-замок: пустой разбор прошёл бы toMatch молча
    expect(body?.[0]).toMatch(/haptics\.tick\(\)/);
    expect(body?.[0]).toMatch(/setInfoOpen\(true\)/);
    expect(DECK).toMatch(
      /if \(inFrame\(infoFrame\.value, e\.x, e\.y, INFO_SLOP, INFO_SLOP\)\) \{\s*runOnJS\(openInfo\)\(\);/,
    );
  });
});

describe('второй экран карточки (итог владельца 2026-09-11)', () => {
  const INFO = SWIPE_CARD.slice(infoPageAt);

  it('никаких «дверей»: ни хоста, ни стора, ни геометрии, ни заморозки колоды', () => {
    for (const gone of [
      'DoorsDetail',
      'doorsCard',
      'frozen',
      'onOpen',
      'measureInWindow',
      'CardFrame',
    ]) {
      expect(DECK).not.toContain(gone);
      expect(SWIPE_CARD).not.toContain(gone);
    }
    expect(CHROME).not.toMatch(/bandAnchor|showSegmentBar|parts=|Подробнее 2|INFO_PAGE_TEST/);
  });

  it('два экрана в одном клипе: фото уезжает влево, информация въезжает справа, до layout — за экраном', () => {
    expect(SWIPE_CARD).toMatch(/transform: \[\{ translateX: -cardW\.value \* slide\.value \}\]/);
    expect(SWIPE_CARD).toMatch(
      /translateX: cardW\.value > 0 \? cardW\.value \* \(1 - slide\.value\) : 10000/,
    );
    expect(SWIPE_CARD).toMatch(/slide\.value = withTiming\(infoOpen \? 1 : 0, \{/);
    expect(SWIPE_CARD).toMatch(/reduceMotion: ReduceMotion\.System/);
  });

  it('на втором экране — вся информация без фото: название, баллы, хозяйка, чипы, изъяны с заметкой, карта, описание', () => {
    expect(INFO).toMatch(/\{item\.title\}/);
    expect(INFO).toMatch(/pointsLabel\(item\.price_points\)/);
    expect(INFO).toMatch(/<OwnerAvatar item=\{item\} size=\{40\} \/>/);
    expect(INFO).toMatch(
      /<ItemDefects flags=\{item\.defect_flags\} note=\{item\.condition_note \?\? null\} \/>/,
    );
    expect(INFO).toMatch(/<PickupZoneMap/);
    expect(INFO).toMatch(/full\?\.description\?\.trim\(\)/);
    // Полная вещь — один раз при первом показе экрана, не на маунте карточки.
    expect(INFO).toMatch(/if \(!visible \|\| requested\.current\) return;/);
    expect(INFO).toMatch(/getItem\(item\.id\)/);
  });

  it('на втором экране тап знает две зоны — «‹ Фото» и ряд хозяйки; фото не листаются', () => {
    const page2 = /if \(infoOpenSV\.value\) \{[\s\S]*?return;\s*\}/.exec(DECK);
    expect(page2).not.toBeNull();
    expect(page2?.[0]).toMatch(/runOnJS\(closeInfo\)/);
    expect(page2?.[0]).toMatch(/runOnJS\(openOwner\)/);
    expect(page2?.[0]).not.toMatch(/stepPhoto|openInfo|openTryOn/);
    // Зоны второго экрана меряются на нём же и уезжают деке в координатах карточки.
    expect(INFO).toMatch(/onBackPillFrame\?\.\(\{ x: INFO_PAD \+ x, y: INFO_PAD \+ y, w, h \}\)/);
    expect(INFO).toMatch(/onOwnerRowFrame\?\.\(\{ x, y, w, h \}\)/);
  });

  it('свайп работает на обоих экранах: жесты деки зависят только от active', () => {
    expect(DECK).toMatch(/Gesture\.Pan\(\)\s*\.enabled\(active\)/);
    expect(DECK).toMatch(/Gesture\.Tap\(\)\s*\.enabled\(active\)/);
  });
});

describe('«полароид» — копия карточки по концепту SOMI (owner 2026-09-14)', () => {
  // Четыре поправки владельца к концепту, каждая — отдельный замок. Копия, а не режим: прежняя
  // одежда (`CardChrome`) не трогается, переключает `lib/feedCard.ts`.
  const POLAROID = read('CardChromePolaroid.tsx');
  const FLAG = readFileSync(join(__dirname, '..', '..', '..', 'lib', 'feedCard.ts'), 'utf8');

  it('переключатель один, и его читают и карточка, и дека', () => {
    expect(FLAG).toMatch(/export const FEED_CARD_POLAROID = (true|false);/);
    // `&& item`: копия-полароид знает только вещь; товар (D-0.20, `kind="product"`) всегда идёт
    // классической одеждой, флаг это не переключает.
    expect(SWIPE_CARD).toMatch(/FEED_CARD_POLAROID && item \? \(/);
    expect(DECK).toMatch(/FEED_CARD_POLAROID \? null : \(/);
    expect(CHROME).not.toMatch(/FEED_CARD_POLAROID|Polaroid/);
  });

  it('1: короткие чёрточки по центру вместо длинных полос (общий PhotoDashes, с 15.09 и в классике)', () => {
    const DASHES = read('PhotoDashes.tsx');
    expect(DASHES).toMatch(/dash: \{ width: 16, height: 3/);
    expect(DASHES).toMatch(/justifyContent: 'center'/);
    expect(POLAROID).toMatch(/<PhotoDashes count=\{count\} index=\{idx\} tone=\{tone\} \/>/);
    expect(POLAROID).not.toMatch(/SegmentBar/);
    expect(CARD).not.toMatch(/SegmentBar/);
  });

  it('2: «Примерить» там же, где была, а кнопки «в избранное» нет вовсе', () => {
    expect(POLAROID).toMatch(/<TryOnBadge compact=\{fit\.tryOnCompact\} tone=\{tone\} \/>/);
    expect(POLAROID).toMatch(/chipRow: \{\s*position: 'absolute',\s*top: 22/);
    expect(POLAROID).not.toMatch(/name="heart/);
    expect(POLAROID).not.toMatch(/<Pressable|onPress=/);
  });

  it('3: бейдж баллов на своём месте и той же пилюлей, что у прежней карточки', () => {
    expect(POLAROID).toMatch(/style=\{chromeStyles\.pointsPill\}/);
    expect(POLAROID).toMatch(/pointsLabel\(item\.price_points\)/);
  });

  it('4: «Подробнее» — в белой полосе под фото, той же высоты, что «‹ Фото» на втором экране', () => {
    const strip = POLAROID.indexOf('style={styles.strip}');
    const handle = POLAROID.indexOf('accessibilityLabel="Подробнее о вещи"');
    expect(strip).toBeGreaterThan(0);
    expect(handle).toBeGreaterThan(strip);
    expect(POLAROID).toMatch(/height: HANDLE_H/);
  });

  it('ручка второго экрана — только пилюля, а не вся полоса (owner 2026-09-14)', () => {
    // Полоса под фото — подпись, кнопка — кнопка: деке уезжает фрейм пилюли, у самой полосы
    // `onInfoLayout` не зовётся.
    expect(POLAROID).toMatch(/const reportHandleFrame = useCallback/);
    expect(POLAROID).toMatch(/handleFrame\.current = \{ x, y, w, h \}/);
    expect(POLAROID).not.toMatch(/onInfoLayout\?\.\(\{ x, y, w, h \}\)/);
  });

  it('изъяны остались на закрытой карточке — B-84 действует и в полароиде', () => {
    expect(POLAROID).toMatch(/defectChips\(item\.defect_flags\)/);
    expect(POLAROID).toMatch(/styles\.defectChip/);
  });

  it('дека под флагом не рисует круги ✕/♥, но `fling` и undo не выпилены', () => {
    expect(DECK).toMatch(/deckPolaroid/);
    expect(DECK).toMatch(/activeRef\.current\?\.fling\('take'\)/);
  });

  it('без кругов жест показывает сама карточка: влево до «МИМО», вправо до «ХОЧУ», пока не тронут', () => {
    // Демо едет по `tx` до полного порога в обе стороны и повторяется с паузой; первое касание
    // колоды гасит его до перезапуска и снимает бегущую анимацию прямо в onBegin пана, а лайк И
    // дизлайк — насовсем (`lib/swipeDemo`, кэш приложения): дека пишет каждое решение.
    // `screenFocused`: сцены табов держатся смонтированными, демо не должно крутить карточку под
    // невидимой лентой (трасса Time Profiler 2026-09-14).
    expect(DECK).toMatch(
      /if \(!FEED_CARD_POLAROID \|\| !active \|\| !screenFocused \|\| returning \|\| reduceMotion \|\| !shouldDemo\(\)\)\s*return;/,
    );
    expect(DECK).toMatch(/timer = setTimeout\(cycle, DEMO_REPEAT_MS\);/);
    expect(DECK).toMatch(/runOnJS\(noteTouched\)\(\);\s*cancelAnimation\(tx\);/);
    expect(DECK).toMatch(/noteSwipe\(dir\);/);
    expect(DECK).toMatch(/withTiming\(-threshold, \{ duration: DEMO_OUT_MS/);
    expect(DECK).toMatch(/withTiming\(threshold, \{ duration: DEMO_OUT_MS/);
    expect(DECK).toMatch(/tx\.value = e\.translationX;/);
    expect(DECK).toMatch(/>ХОЧУ</);
    expect(DECK).not.toMatch(/СОХРАНИТЬ/);
  });
});
