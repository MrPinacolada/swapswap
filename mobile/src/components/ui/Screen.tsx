import { Ionicons } from '@expo/vector-icons';
import type { ReactNode } from 'react';
import { Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { windowFit } from '../../lib/narrowLayout';
import { color, space, type as textStyle } from '../../theme';

interface Props {
  title?: string;
  /** Leading back affordance (drawn ‹). Pass on pushed screens, e.g. «Мои вещи». */
  onBack?: () => void;
  /** Trailing close affordance (drawn ✕). Pass on modally-presented screens, e.g. «Отдать». */
  onClose?: () => void;
  /** Trailing control in the title row (no onBack/onClose), e.g. the feed filter trigger (D-42). */
  headerRight?: ReactNode;
  /** Node rendered right AFTER the title text — e.g. the SWAP Kids wordmark (D-83 §5.2). Works
   * with and without nav affordances: айдентика слоя нужна и на «Моей одежде», а она с ‹. */
  titleAccessory?: ReactNode;
  /** Делает кластер заголовка кнопкой и дорисовывает шеврон-раскрытие. Переключение слоя живёт
   * ЗДЕСЬ, а не в шапке отдельным контролом: D-58 — сегмент в шапке владелец завернул как
   * «слишком бросается в глаза», пилюлю завернул ux-гейт. Заголовок уже есть, новых элементов
   * не появляется — растёт только его роль. */
  onTitlePress?: () => void;
  /** Подсказка экранного диктора к нажимаемому заголовку («Открывает выбор ленты»). */
  titlePressHint?: string;
  /** Full-bleed layer UNDER header + content (e.g. the Kids-mode backdrop image). */
  background?: ReactNode;
  /** Нижний отступ корня: лента отдаёт сюда высоту таб-бара (он лежит поверх экрана), чтобы
   * колода кончалась над баром, а не под ним. Остальные экраны вместо этого паддят списки. */
  bottomInset?: number;
  children: ReactNode;
}

export function Screen({
  title,
  onBack,
  onClose,
  headerRight,
  titleAccessory,
  onTitlePress,
  titlePressHint,
  background,
  bottomInset = 0,
  children,
}: Props) {
  const insets = useSafeAreaInsets();
  const hasNav = onBack != null || onClose != null;
  // M-04: в леттербокс-окне (~194 dp, Android вписывает портретный лок в повёрнутый экран) на
  // кластер заголовка оставалось 102 dp при 104 нужных — «Лента» уезжала в «Лен…». Лечится не
  // многоточием, а тем, что в узком окне поля и кегль заголовка перестают быть константами.
  // Порог ниже любого живого портрета: на 320 dp и шире шапка байт-в-байт прежняя.
  const { width } = useWindowDimensions();
  const fit = windowFit(width);
  const narrowTitle = fit.narrow
    ? { fontSize: fit.titleFontSize, lineHeight: fit.titleLineHeight }
    : null;
  const narrowGutter = fit.narrow ? { paddingHorizontal: fit.gutter } : null;
  // Кластер нужен, когда рядом с заголовком что-то живёт. Без него остаётся ровно та разметка,
  // что была: голый <Text> — чтобы десяток экранов с простым `title` ничего не заметил.
  const hasCluster = titleAccessory != null || onTitlePress != null;

  const clusterInner = (
    <>
      {/* Слова выравниваются ПО БАЗОВОЙ ЛИНИИ, а не по центру строки: заголовок и вордмарк
          набраны разным кеглем (21 и 16), и центрирование двух line-box'ов разной высоты
          ставит их буквы на разные уровни — «Отдать вещь SWAP Kids» ехало заметно. */}
      <View style={styles.titleWords}>
        {title != null ? (
          <Text
            style={[styles.title, styles.titleHug, narrowTitle]}
            numberOfLines={1}
            // Потолок системного масштаба — ТОЛЬКО в узком окне: в обычном заголовок помещается
            // и при крупном системном шрифте, а отнимать его без нужды значит ломать доступность.
            maxFontSizeMultiplier={fit.titleMaxFontScale}
          >
            {title}
          </Text>
        ) : null}
        {titleAccessory}
      </View>
      {onTitlePress != null ? (
        // Каретка — часть типографики заголовка, а не приклеенная рядом кнопка: тот же ink,
        // кегль под высоту прописной, вплотную. Владелец выбрал её из трёх снятых форм
        // (2026-08-06); залитая плашка вокруг шеврона читалась цветным пятном при заголовке.
        <Ionicons name="chevron-down" size={20} color={color.ink} style={styles.caret} />
      ) : null}
    </>
  );
  const cluster = (
    <View style={styles.titleCluster}>
      {onTitlePress != null ? (
        // Нажимаемая часть ОБНИМАЕТ содержимое, а не растягивается по строке: у растянутой
        // кнопки тап по пустому месту справа от заголовка открывал бы шит — цель невидима и
        // огромна. Растягивается внешний кластер, он же и держит вёрстку строки.
        <Pressable
          onPress={onTitlePress}
          // Кластер невысокий (26pt), вертикальные отступы принадлежат строке — без hitSlop
          // цель не дотягивает до 44pt.
          hitSlop={{ top: 14, bottom: 14, left: 8, right: 12 }}
          accessibilityRole="button"
          accessibilityHint={titlePressHint}
          style={({ pressed }) => [styles.titleTap, pressed && styles.titleTapPressed]}
        >
          {clusterInner}
        </Pressable>
      ) : (
        clusterInner
      )}
    </View>
  );

  return (
    <View style={[styles.root, { paddingTop: insets.top, paddingBottom: bottomInset }]}>
      {background}
      {hasNav ? (
        <View style={[styles.header, narrowGutter]}>
          {onBack != null ? (
            <Pressable
              onPress={onBack}
              hitSlop={{ top: 12, bottom: 12, left: 16, right: 12 }}
              style={styles.navBtnBack}
              accessibilityRole="button"
              accessibilityLabel="Назад"
            >
              <View style={styles.back} />
            </Pressable>
          ) : null}
          {title != null || hasCluster ? (
            cluster
          ) : (
            <View style={styles.titleFill} />
          )}
          {onClose != null ? (
            <Pressable
              onPress={onClose}
              hitSlop={{ top: 12, bottom: 12, left: 12, right: 16 }}
              style={styles.navBtnClose}
              accessibilityRole="button"
              accessibilityLabel="Закрыть"
            >
              <View style={[styles.closeBar, styles.closeA]} />
              <View style={[styles.closeBar, styles.closeB]} />
            </Pressable>
          ) : (
            headerRight ?? null
          )}
        </View>
      ) : title != null || hasCluster ? (
        headerRight != null || hasCluster ? (
          <View style={[styles.titleRow, narrowGutter]}>
            {cluster}
            {headerRight}
          </View>
        ) : (
          <Text style={[styles.title, narrowGutter, narrowTitle]}>{title}</Text>
        )
      ) : null}
      {children}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  title: {
    ...textStyle.screen,
    paddingHorizontal: space.gutter,
    paddingTop: space.md,
    paddingBottom: space.md,
  },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: space.gutter,
    paddingTop: space.md,
    paddingBottom: space.md,
    gap: 8,
  },
  // Title + a trailing control (e.g. the feed filter trigger). The gutter comes from the row.
  titleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: space.gutter,
    paddingTop: space.md,
    paddingBottom: space.md,
    gap: 12,
  },
  // Title hugs its text so a titleAccessory (wordmark) can sit right next to it; the cluster flexes.
  // Отступы приходят от строки (`header` / `titleRow`), поэтому здесь они обнуляются.
  titleHug: { paddingHorizontal: 0, paddingTop: 0, paddingBottom: 0, flexShrink: 1 },
  titleCluster: { flex: 1, flexDirection: 'row', alignItems: 'center', gap: 8 },
  // flexShrink — чтобы длинный заголовок ужимался внутри строки, а не выталкивал шеврон.
  titleTap: { flexDirection: 'row', alignItems: 'center', gap: 8, flexShrink: 1 },
  titleTapPressed: { opacity: 0.55 },
  // Слова заголовка: по базовой линии друг с другом; сам блок центрируется в строке. `flexGrow`
  // отдаёт аксессуару всю строку кластера: переключателю лент (D-169) нужно знать, сколько у него
  // места. Слова прижаты влево, поэтому на экранах с обычным заголовком ничего не сдвигается.
  titleWords: { flexDirection: 'row', alignItems: 'baseline', gap: 10, flexShrink: 1, flexGrow: 1 },
  // Гэп кластера (8) для каретки великоват — она должна читаться частью заголовка.
  caret: { marginLeft: -2 },
  titleFill: { flex: 1 },
  // Глифы прижаты к полям экрана, а не к центру своей коробки (owner 2026-09-16: «хедер не в
  // линию по контейнеру»): «‹» начинается ровно там же, где строки списка под ним, «✕»
  // кончается там же, где кончаются они. Коробки узкие, цель касания добирает hitSlop (≥ 48).
  navBtnBack: { width: 24, height: 32, alignItems: 'flex-start', justifyContent: 'center' },
  navBtnClose: { width: 18, height: 32, alignItems: 'center', justifyContent: 'center' },
  // ‹ — bottom+left borders on a square rotated 45° point the corner left. Левый угол
  // повёрнутого квадрата выступает за его коробку на ~2 pt: marginLeft 2 ставит его на поле.
  back: {
    width: 10,
    height: 10,
    borderBottomWidth: 2.5,
    borderLeftWidth: 2.5,
    borderColor: color.ink,
    transform: [{ rotate: '45deg' }],
    marginLeft: 2,
  },
  closeBar: { position: 'absolute', width: 18, height: 2.5, borderRadius: 2, backgroundColor: color.ink },
  closeA: { transform: [{ rotate: '45deg' }] },
  closeB: { transform: [{ rotate: '-45deg' }] },
});
