import { useEffect, useLayoutEffect, useRef } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, {
  cancelAnimation,
  Easing,
  ReduceMotion,
  runOnJS,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withRepeat,
  withTiming,
} from 'react-native-reanimated';

import { haptics } from '../../lib/haptics';
import { originPill, tileMarker } from '../../lib/wardrobeHome';
import { color, dur, easeOut, font, radius } from '../../theme';
import type { WardrobeItem } from '../../types/wardrobe';
import { Img } from '../ui/Img';
import { Skeleton } from '../ui/Skeleton';

interface Props {
  /** null = слот партии (D-93): вещь ещё создаётся на сервере. ФАКТИЧЕСКОЕ положение (ревью
   * 2026-09-04): заглушку партии экран рисует своим `WardrobeStubTile`, и сюда null не приходит —
   * ветка оставлена ради контракта типа, а не как живой путь. История: раньше слот рисовался
   * отдельным WardrobePendingVisual, и смена типа компонента на приходе вещи пересоздавала дерево
   * с перезапуском дыхания — стык стадий был виден (owner 2026-08-15). */
  item: WardrobeItem | null;
  onPress?: () => void;
  /** Батч (D-93): локальный кадр из галереи вместо перекачки оригинала с сервера (owner
   * 2026-08-14). С 2026-09-04 у созданной вещи в PENDING рисуется скелетон, а не фото, так что
   * этот кадр здесь читается только в полароидных состояниях; сама экономия перекачки живёт
   * в `WardrobeStubTile`. Проп и его обвязка в экране — кандидат на снос отдельным заходом. */
  overrideUri?: string;
}

const EASING = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
const PRESS_IN = { duration: 120, easing: EASING, reduceMotion: ReduceMotion.System } as const;
const PRESS_OUT = { duration: dur.d1, easing: EASING, reduceMotion: ReduceMotion.System } as const;
const CEREMONY = { duration: dur.d3, easing: EASING, reduceMotion: ReduceMotion.System } as const;

/** Ателье: вырезанные вещи висят чуть под углом — фиксированный per-item наклон, чтобы сетка
 * читалась как рейл с одеждой, а не таблица превью. Deterministic from id → стабильно между
 * рендерами и после recycle. */
const TILTS = [-1.8, 1.2, -0.9, 1.6] as const;

const AnimatedPressable = Animated.createAnimatedComponent(Pressable);

/** «Дыхание» заглушки партии: сам кадр мягко пульсирует прозрачностью — никакой мебели поверх
 *  фото (owner 2026-08-15: шиммер-бар не понравился). Reduce-motion → статичные 0.7.
 *
 *  Относится ТОЛЬКО к заглушке (вещь ещё создаётся). Ожидание фона у уже созданной вещи с
 *  2026-09-04 рисуется скелетоном, а не дышащим фото: с пэкшотом оно длится 20–30 с вместо 1–2,
 *  и полароид с тёмным домашним кадром внутри на такой срок читался как зависание
 *  (owner: «как-то странно выглядит лоадер» → «замени на скелетон без подписи»). */
const BREATH_LO = 0.55;
const BREATH_HI = 0.85;
const BREATH_MS = 900;

/** One garment in the wardrobe grid — TWO materials («Ателье»):
 *  - cutout (has_cutout + AUTO + DONE): БЕЗ коробки — прозрачный контейнер, силуэт `contain`
 *    прямо на бумаге экрана, лёгкий наклон + «земля» (тень-эллипс) под нижним краем;
 *  - original / PENDING / ORIGINAL-режим: «полароид» — surface-карточка с hairline-рамкой.
 * Переход PENDING→DONE — церемония dur.d3: скелетон размонтируется, силуэт проявляется (appear)
 * и оседает −8→0, земля проявляется, в финале haptics.arrive. Reduced-motion: мгновенный свап +
 * arrive. (До 2026-09-04 ожидание было полароидом, и церемония растворяла его рамку.)
 * A garment the owner GAVE away is washed with an «Отдана» band (wardrobe.md §7.4) — but stays
 * visible as a look reference. */
export function WardrobeTile({ item, onPress, overrideUri }: Props) {
  const showingCutout =
    item != null && item.has_cutout && item.display_mode === 'AUTO' && item.bg_status === 'DONE';
  const pending = item == null || item.bg_status === 'PENDING';
  // Вещь создана и ждёт только фон — скелетон вместо фото (см. BREATH_*). Заглушка партии
  // (item == null) остаётся на локальном кадре: показать свои фото сразу — решение owner'а
  // 2026-08-14, и его не отменяли.
  const cutting = item != null && item.bg_status === 'PENDING';
  const tilt = TILTS[(item?.id ?? 0) % 4] ?? TILTS[0];
  const reduceMotion = useReducedMotion();

  /**
   * ОДИН текстовый слой на ячейку. В сетке из трёх колонок плитка ~115pt, и два подписанных
   * объекта на ней (бэнд + название, пилюля + название) читаются как сор, а не как информация.
   * Приоритет: статус вещи > её происхождение > имя. Имя — самое ценное из трёх, но и самое
   * восстановимое: оно есть в шторке, а «Отдана» и «Избранное» больше нигде не видны.
   *
   * Сам `<Text>` при этом НЕ снимается, а гасится: он держит высоту ячейки (иначе ряды поедут
   * разной высотой) — озвучку несёт `accessibilityLabel` на самой плитке.
   */
  // D-142: два состояния, один приём — диагональная плашка (владелец 2026-09-09). Отбор в
  // `tileMarker`, здесь только отрисовка: правило «доступна / нет» одно на плитку и на шторку.
  const marker = item != null ? tileMarker(item) : null;
  const showGoneBand = marker != null;
  // Приоритет прежний: состояние важнее происхождения. Иначе на 115pt оказались бы две плашки и
  // подпись — сор.
  //
  // D-0.47: пилюль происхождения теперь две («Избранное» и «Из магазина»), но слой по-прежнему
  // ОДИН — отбор в `originPill`, здесь только отрисовка. Заводить товару свой угол и свой тон
  // значило бы решать один вопрос («эта вещь не моя») двумя разными приёмами.
  const origin = marker == null && item != null ? originPill(item) : null;
  // Название есть и у вещи с пилюлей — owner 2026-09-08: «нужно добавить подпись как у
  // остальных». Гасится только под диагональной плашкой, где ему физически нет места.
  const showTitle = !showGoneBand;

  // reveal: 0 = полароид, 1 = свободный силуэт. Крутит сразу рамку, наклон и землю.
  const reveal = useSharedValue(showingCutout ? 1 : 0);
  // settle: разовый «осадок» силуэта при церемонии (−8 → 0); в покое всегда 0.
  const settle = useSharedValue(0);
  // appear: проявление силуэта из скелетона (0 → 1) при церемонии; в покое всегда 1. Раньше
  // церемония растворяла полароид (reveal 0→1), но из скелетона полароида нет, и рамке
  // мелькать незачем — силуэт просто проступает и оседает.
  const appear = useSharedValue(1);
  const pressed = useSharedValue(0);
  const prevBg = useRef(item?.bg_status);

  // useLayoutEffect, не useEffect: значения шерд-вэлью для церемонии обязаны лечь ДО кадра.
  // С useEffect между рендером DONE и эффектом успевал отрисоваться один кадр с reveal=0 и
  // appear=1 — ненаклонённый силуэт на полной непрозрачности, потом резко в ноль и проявление;
  // на слабом Android под поллингом это 2–3 кадра «вспышки» (ревью 2026-09-04).
  useLayoutEffect(() => {
    const was = prevBg.current;
    prevBg.current = item?.bg_status;
    // Только item?.-доступы: с голым `item` в deps эффект перезапускался бы на каждом рефетче
    // поллинга (новая ссылка при тех же значениях).
    const cutoutNow =
      !!item?.has_cutout && item?.display_mode === 'AUTO' && item?.bg_status === 'DONE';
    if (was === 'PENDING' && cutoutNow) {
      // Церемония: фон убран прямо на глазах у владельца. Reduced-motion — структурная ветка:
      // без transforms, мгновенный свап материала, но arrive остаётся (это событие, не декор).
      // Рамки полароида в церемонии больше нет (ожидание — скелетон), поэтому reveal ставится
      // в 1 сразу, а движение — это проявление (appear) и осадок (settle) самого силуэта.
      reveal.value = 1;
      if (reduceMotion) {
        appear.value = 1;
        settle.value = 0;
        haptics.arrive();
      } else {
        settle.value = -8;
        settle.value = withTiming(0, CEREMONY);
        appear.value = 0;
        appear.value = withTiming(1, CEREMONY, (finished) => {
          if (finished) runOnJS(haptics.arrive)();
        });
      }
      return;
    }
    // Пересинхронизация без церемонии (recycle в списке, тумблер «Оригинал», FAILED) — без motion.
    reveal.value = cutoutNow ? 1 : 0;
    settle.value = 0;
    appear.value = 1;
  }, [item?.bg_status, item?.has_cutout, item?.display_mode, reduceMotion, reveal, settle, appear]);

  // PRESS: вещь чуть «снимается с вешалки» — scale 1.04 + подъём −3, земля поджимается.
  // Reduced-motion: только приглушение opacity, никаких transforms.
  const handlePressIn = () => {
    haptics.tick();
    pressed.value = withTiming(1, PRESS_IN);
  };
  const handlePressOut = () => {
    pressed.value = withTiming(0, PRESS_OUT);
  };

  const pressStyle = useAnimatedStyle(() => {
    if (reduceMotion) return { opacity: 1 - pressed.value * 0.15 };
    return {
      transform: [{ scale: 1 + pressed.value * 0.04 }, { translateY: pressed.value * -3 }],
    };
  });

  // Дыхание ожидания — то же, что у заглушки партии: переход стаб → плитка не меняет картинку.
  const breath = useSharedValue(1);
  useEffect(() => {
    // `cutting` — под скелетоном фото не смонтировано, и крутить дыхание было бы холостой
    // работой воркл ета на все 20–30 с ожидания (ревью 2026-09-04).
    if (!pending || cutting) {
      cancelAnimation(breath);
      breath.value = 1;
      return;
    }
    if (reduceMotion) {
      breath.value = 0.7;
      return;
    }
    breath.value = BREATH_LO;
    breath.value = withRepeat(withTiming(BREATH_HI, { duration: BREATH_MS, easing: EASING }), -1, true);
    return () => cancelAnimation(breath);
  }, [pending, cutting, reduceMotion, breath]);

  // Свободный силуэт «отданной» вещи моем не прямоугольной плашкой (коробки больше нет),
  // а притушив сам силуэт до 0.45 — плашка осталась бы коробкой и сломала материал.
  const wash = showingCutout && item?.given_away ? 0.45 : 1;
  const photoStyle = useAnimatedStyle(() => {
    const o = pending ? breath.value : wash * appear.value;
    if (reduceMotion) return { opacity: o };
    return {
      opacity: o,
      transform: [{ rotate: `${reveal.value * tilt}deg` }, { translateY: settle.value }],
    };
  });

  return (
    <AnimatedPressable
      style={[styles.tile, pressStyle]}
      onPress={onPress}
      onPressIn={handlePressIn}
      onPressOut={handlePressOut}
      disabled={item == null}
      accessibilityRole="button"
      // D-142: состояние озвучивается ВМЕСТЕ с названием. Метка нарисована на снимке и для
      // скринридера невидима, а «Забронирована» — единственное, что отличает эту вещь от другой.
      // D-0.47: пилюля происхождения озвучивается по тому же доводу — на слух товар магазина
      // иначе неотличим от своей вещи, а решения по сетке принимают именно по этому различию.
      accessibilityLabel={[
        item?.title ?? 'Вещь в гардеробе',
        (marker ?? origin)?.label.toLowerCase(),
      ]
        .filter((s) => s != null && s !== '')
        .join(', ')}
    >
      {/* Полароидный материал ОБРЕЗАЕТСЯ по карточке (photoAreaClip): без обрезки фото и чип
          выходили за рамку (owner 2026-08-14). Свободный силуэт НЕ обрезается намеренно —
          наклон и земля выглядывают за bounds, это материал «Ателье». */}
      <View style={[styles.photoArea, showingCutout ? null : styles.photoAreaClip]}>
        {cutting ? (
          // Ожидание фона: спокойный скелетон на месте кадра, без подписи и без самого фото,
          // с кружком по центру — чтобы читалось как «идёт работа», а не как пустая ячейка
          // (owner 2026-09-04). Скелетон — тот же примитив, что у остальных плейсхолдеров.
          <>
            <Skeleton width="100%" height="100%" rounded={radius.lg} style={styles.skeleton} />
            <View style={styles.spinner} pointerEvents="none">
              <ActivityIndicator color={color.muted} />
            </View>
          </>
        ) : (
          <>
            {/* Полароидный материал (заливка снизу + hairline-кант сверху) — только у НЕ выреза.
                Раньше он растворялся анимацией reveal; теперь церемония идёт из скелетона, reveal
                ставится в 1 сразу, и рамке анимироваться нечего — рендерим по условию, чтобы на
                первом кадре DONE не мелькала белая карточка (ревью 2026-09-04). */}
            {showingCutout ? null : <View style={styles.frameFill} pointerEvents="none" />}
            {/* «Земли» (тени-эллипса под вещью) больше нет — owner 2026-09-08: «убрать тени у всех
                шмоток». Силуэт стоит на голой бумаге. */}
            {/* Коробка (воздух 6 со всех сторон + радиус меньше рамочного) — у ВСЕГО полароидного
                материала, не только у пендинга: готовый «оригинал» вылезал из рамки точно так же
                (owner 2026-08-15). Свободный силуэт остаётся на старой геометрии. */}
            <Animated.View
              style={[styles.photoLayer, !showingCutout && styles.photoLayerBoxed, photoStyle]}
            >
              <Img
                // Локальный кадр (overrideUri) — только в полароидных состояниях; в PENDING сюда
                // не заходят, там скелетон (см. шапку пропсов).
                uri={pending && overrideUri ? overrideUri : item?.photo}
                style={StyleSheet.absoluteFill}
                contentFit={showingCutout ? 'contain' : 'cover'}
                // Вырез «стоит» на земле-эллипсе, а не плавает по центру плитки.
                contentPosition={showingCutout ? 'bottom center' : undefined}
                // Ключ БЕЗ item.id: на переходе «слот → вещь» id появляется, и смена recyclingKey
                // сбрасывала бы картинку (кадр тот же, uri не меняется — менять нечего).
                recyclingKey={`wardrobe-${pending && overrideUri ? overrideUri : item?.photo}`}
              />
            </Animated.View>
            {showingCutout ? null : <View style={styles.frameEdge} pointerEvents="none" />}
            {marker != null ? (
              <View
                style={[styles.gone, showingCutout ? null : styles.goneWash]}
                pointerEvents="none"
              >
                <View style={styles.goneBand}>
                  <Text
                    style={styles.goneText}
                    numberOfLines={1}
                    maxFontSizeMultiplier={1.2}
                  >
                    {marker.label}
                  </Text>
                </View>
              </View>
            ) : null}
            {/* «Витрина» §5: чужая вещь из «Сохранённого» помечена прямо на плитке — она годится
                для образов и НЕ годится для отдачи, а по вырезанному силуэту это неотличимо.
                39% медианного шкафа — такие снимки (D-108), то есть метка не про край.
                Рисуется ПОСЛЕ бэнда «Отдана» и в другом углу: у отданной вещи метка тоже верна
                (её отдавали через ленту), и две плашки не должны спорить за одно место.
                D-0.47: тем же слоем помечается товар магазина — его у человека нет физически. */}
            {origin != null ? (
              <View style={styles.savedPill} pointerEvents="none">
                <Text style={styles.savedPillText} numberOfLines={1}>
                  {origin.label}
                </Text>
              </View>
            ) : null}
          </>
        )}
      </View>
      {/* Название придерживается до готовности: детект приносит его в середине пути, и его
          появление выдавало внутренние стадии (owner 2026-08-15). Призрак держит высоту ячейки. */}
      {pending || !showTitle || !item?.title ? (
        <Text style={[styles.title, styles.titleGhost]} numberOfLines={1}>
          {' '}
        </Text>
      ) : (
        <Text style={styles.title} numberOfLines={1}>
          {item.title}
        </Text>
      )}
    </AnimatedPressable>
  );
}

const styles = StyleSheet.create({
  // Ширину задаёт ячейка-обёртка в гриде (tileCell, там же кап нечётного последнего ряда).
  // Собственный maxWidth здесь считался бы от ПОЛОВИНЫ ряда → плитки в четверть экрана (баг).
  tile: { width: '100%', gap: 6 },
  // БЕЗ overflow:hidden — наклонённый силуэт и земля выглядывают за bounds намеренно.
  // Квадрат (не 0.8): меньше вертикального воздуха → ряды плотнее, сетка читается ровной.
  photoArea: { width: '100%', aspectRatio: 1 },
  // Полароид (пендинг/оригинал) режется по карточке: фото и чип не выходят за рамку.
  photoAreaClip: { borderRadius: radius.lg, overflow: 'hidden' },
  // «Полароид»: surface-заливка ПОД фото + hairline-кант НАД ним (иначе cover-фото съест рамку).
  frameFill: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: color.surface,
    borderRadius: radius.lg,
  },
  frameEdge: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    borderRadius: radius.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
  },
  photoLayer: {
    position: 'absolute',
    top: 6,
    left: 6,
    right: 6,
    bottom: 0,
    borderRadius: radius.lg,
    overflow: 'hidden',
  },
  // Полароид: фото с воздухом СО ВСЕХ сторон и радиусом заметно меньше рамки — «выползание из
  // белого контейнера» (owner) шло от совпадающего радиуса при прижатом низе: кривая фото
  // визуально перекрывала кривую рамки, и белый кант читался нулевым.
  photoLayerBoxed: { top: 8, left: 8, right: 8, bottom: 8, borderRadius: radius.sm },
  // «Земля»: сплюснутый эллипс-тень под нижним краем силуэта (тон = shadow-роза #7c3350).
  ground: {
    position: 'absolute',
    bottom: -2,
    alignSelf: 'center',
    width: '70%',
    height: 10,
    borderRadius: radius.pill,
    backgroundColor: 'rgba(124,51,80,0.14)',
  },
  // «Отдана»: на полароиде — серый wash + диагональная плашка как раньше; на свободном силуэте
  // wash-слоя нет (см. photoStyle), остаётся только плашка поверх.
  gone: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
    justifyContent: 'center',
  },
  goneWash: { backgroundColor: 'rgba(39,33,40,0.42)', borderRadius: radius.lg },
  goneBand: {
    backgroundColor: 'rgba(39,33,40,0.82)',
    paddingVertical: 4,
    paddingHorizontal: 12,
    borderRadius: radius.sm,
    transform: [{ rotate: '-16deg' }],
  },
  goneText: {
    color: color.white,
    fontFamily: font.semibold,
    fontSize: 12,
    letterSpacing: 0.5,
  },
  // Метка импорта: тихая пилюля в ВЕРХНЕМ ЛЕВОМ углу — диагональ от «Отдана» (та по центру) и
  // от подписи внизу. Роза-tint с accentDeep-текстом — та же пара, что у take-элементов
  // (B-44: белый текст только на залитых primaryDeep, здесь фон светлый).
  savedPill: {
    position: 'absolute',
    top: 4,
    left: 4,
    maxWidth: '86%',
    paddingVertical: 2,
    paddingHorizontal: 7,
    borderRadius: radius.pill,
    backgroundColor: color.accentTint,
  },
  savedPillText: { fontFamily: font.semibold, fontSize: 10, color: color.accentDeep },
  // По центру под вещью — левое выравнивание при разноширинных силуэтах давало рваный край.
  // 12px: в 3-колоночном гриде плитка ~115pt, 13px резал подписи слишком жадно.
  // Название приглушено до `muted`: в сетке главный объект — сама вещь, а подпись под ней
  // служебная. Полным ink'ом двенадцать подписей подряд спорили с вырезками за внимание.
  title: {
    fontFamily: font.medium,
    fontSize: 12,
    color: color.muted,
    paddingHorizontal: 2,
    textAlign: 'center',
  },
  titleGhost: { opacity: 0 },
  // Скелетон ожидания фона занимает всю область кадра — та же геометрия, что у полароида,
  // чтобы сетка не дёргалась на смене материала.
  skeleton: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 },
  spinner: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
