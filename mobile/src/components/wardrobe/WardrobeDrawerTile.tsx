import { Ionicons } from '@expo/vector-icons';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { colorwayOf, type DrawerColorway } from '../../lib/drawerColorways';
import { haptics } from '../../lib/haptics';
import { color, font, radius } from '../../theme';

interface Props {
  label: string;
  /** null = ящик-действие «+» (создать полку) — без счётчика. */
  count: number | null;
  /** D-95: ящик «выдвинут» — его вещи разложены в гриде сразу за ним. */
  open?: boolean;
  onPress: () => void;
  /** D-95 edit mode: лонгтап включает режим перестановки комода. */
  onLongPress?: () => void;
  /** D-99: расцветка ящика (id из палитры). Неизвестный/пустой → «Пыльная роза» — ровно то,
   * что рисовалось до расцветок. */
  colorway?: string | null;
  /** D-99: в режиме редактирования счётчик прячется — там расставляют мебель, а не считают вещи,
   * и его угол занимает крестик удаления (UX-гейт: посчитанный оверлап). */
  editing?: boolean;
}

/**
 * D-95 «Комод»: один ящик — та же ячейка, что плитка вещи. Рисунок — ТУМБА в 3/4 по owner-
 * референсам (2026-08-16): столешница со свесом (skewX-параллелограмм), правая боковая грань
 * (skewY), два фасада с фрезерованными рамками и круглыми ручками-кнопками, ножки, «земля».
 * Открытый: на месте верхнего фасада тёмный проём, сам фасад выдвинут «на зрителя» (ниже-левее,
 * борт лотка над ним). Палитра — розовые нейтралы Ателье, без новых токенов. Слоёные View
 * осознанно: react-native-svg в сборке нет (нативная зависимость сломала бы OTA); owner-SVG
 * позже поедут через expo-image. count=null — вариант-действие «+»: пунктирный кант.
 */
export function WardrobeDrawerTile({
  label,
  count,
  open = false,
  onPress,
  onLongPress,
  colorway,
  editing = false,
}: Props) {
  const create = count == null;
  const cw = colorwayOf(colorway);
  return (
    <Pressable
      onPress={() => {
        haptics.tick();
        onPress();
      }}
      onLongPress={
        onLongPress
          ? () => {
              haptics.tick();
              onLongPress();
            }
          : undefined
      }
      style={({ pressed }) => [styles.tile, pressed ? styles.pressed : null]}
      accessibilityRole="button"
      accessibilityState={create ? undefined : { expanded: open }}
      accessibilityLabel={create ? 'Свой шкаф' : `${label}, вещей: ${count}`}
    >
      {create ? (
        <View style={[styles.face, styles.faceCreate]}>
          <Ionicons name="add" size={30} color={color.primaryDeep} />
        </View>
      ) : (
        // Сцена-подложка (accentTint) держит бейдж и отделяет ячейки; сама тумба — слоёный
        // рисунок на «земле». Перекраска 2026-08-16 (owner: «детские»): контраст светлотой,
        // не насыщенностью — мовный корпус, бумажные фасады, тёмные ручки.
        <View style={[styles.face, { backgroundColor: cw.scene }]}>
          {open ? <DrawerOpenArt cw={cw} /> : <DrawerClosedArt cw={cw} />}
          {/* Каунтер — на самом ящике (owner 2026-08-16), тихой пилюлей, не акцентом. Он же
              единственное, что НЕ красится расцветкой: это интерфейс на объекте, а не объект. */}
          {editing ? null : (
            <View style={styles.badge}>
              <Text style={styles.badgeText}>{count}</Text>
            </View>
          )}
        </View>
      )}
      <Text style={styles.caption} numberOfLines={1}>
        {create ? 'Свой шкаф' : label}
      </Text>
    </Pressable>
  );
}

/** Тумба в 3/4 (owner-референсы 2026-08-16): столешница со свесом (skew-параллелограмм), боковая
 *  грань, два фасада с рамками и круглыми ручками, ножки, «земля». */
function DrawerClosedArt({ cw }: { cw: DrawerColorway }) {
  return (
    <View style={art.fill} pointerEvents="none">
      <View style={[art.ground, { backgroundColor: cw.ground }]} />
      <View style={[art.side, { backgroundColor: cw.side }]} />
      <View style={art.top} />
      <View style={[art.body, { backgroundColor: cw.body }]}>
        <View style={[art.drawerFace, { backgroundColor: cw.face }]}>
          <View style={[art.faceFrame, { borderColor: cw.frame }]} />
          <View style={[art.knob, { backgroundColor: cw.knob }]} />
        </View>
        <View style={[art.drawerFace, art.drawerFaceLow, { backgroundColor: cw.face }]}>
          <View style={[art.faceFrame, { borderColor: cw.frame }]} />
          <View style={[art.knob, { backgroundColor: cw.knob }]} />
        </View>
      </View>
      <View style={[art.foot, art.footLeft, { backgroundColor: cw.legs }]} />
      <View style={[art.foot, art.footRight, { backgroundColor: cw.legs }]} />
    </View>
  );
}

/** Открытый: верхний ящик выдвинут «на нас» — на его месте тёмный проём, фасад ниже и левее с
 *  светлым бортом лотка над ним; нижний ящик на месте. */
function DrawerOpenArt({ cw }: { cw: DrawerColorway }) {
  return (
    <View style={art.fill} pointerEvents="none">
      <View style={[art.ground, { backgroundColor: cw.ground }]} />
      <View style={[art.side, { backgroundColor: cw.side }]} />
      <View style={art.top} />
      <View style={[art.body, { backgroundColor: cw.body }]}>
        <View style={[art.cavityOpen, { backgroundColor: cw.cavity }]} />
        <View style={[art.drawerFace, art.drawerFaceLow, { backgroundColor: cw.face }]}>
          <View style={[art.faceFrame, { borderColor: cw.frame }]} />
          <View style={[art.knob, { backgroundColor: cw.knob }]} />
        </View>
      </View>
      <View style={art.pulledTray} />
      {/* pulledFace/pulledTray легко забыть при перекраске — тогда открытый ящик остался бы
          частично розовым (риск из спеки). Лоток — свет (surface), фасад — расцветка. */}
      <View style={[art.pulledFace, { backgroundColor: cw.face }]}>
        <View style={[art.faceFrame, { borderColor: cw.frame }]} />
        <View style={[art.knob, { backgroundColor: cw.knob }]} />
      </View>
      <View style={[art.foot, art.footLeft, { backgroundColor: cw.legs }]} />
      <View style={[art.foot, art.footRight, { backgroundColor: cw.legs }]} />
    </View>
  );
}

const styles = StyleSheet.create({
  tile: { width: '100%', gap: 6 },
  pressed: { opacity: 0.7 },
  // Сцена ячейки: мягкая роза — фон, на котором стоит тумба (и якорь для бейджа-каунтера).
  face: {
    width: '100%',
    aspectRatio: 1,
    borderRadius: radius.lg,
    backgroundColor: color.accentTint,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
    alignItems: 'center',
    justifyContent: 'center',
    overflow: 'hidden',
  },
  faceCreate: {
    backgroundColor: 'transparent',
    borderWidth: 1,
    borderStyle: 'dashed',
  },
  // Каунтер на ящике: тихая пилюля (surface + ink), верхний правый угол.
  badge: {
    position: 'absolute',
    top: '8%',
    right: '3%',
    minWidth: 22,
    height: 22,
    borderRadius: radius.pill,
    paddingHorizontal: 6,
    backgroundColor: color.surface,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
    alignItems: 'center',
    justifyContent: 'center',
  },
  badgeText: { fontFamily: font.semibold, fontSize: 11, color: color.ink },
  // Подпись — тем же голосом, что подпись вещи в гриде (12pt, по центру).
  caption: {
    fontFamily: font.medium,
    fontSize: 12,
    color: color.ink,
    paddingHorizontal: 2,
    textAlign: 'center',
  },
});

// D-99: цвет слоёв приходит расцветкой (lib/drawerColorways) — в статических стилях осталась
// только ГЕОМЕТРИЯ. Раньше всё строилось на одной rgba-базе с альфами, и другой тон был
// физически невыразим: поверх розовой сцены он композитился обратно в розовый.

const art = StyleSheet.create({
  fill: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 },
  // «Земля» — как у силуэтов вещей (Ателье).
  ground: {
    position: 'absolute',
    bottom: 0,
    alignSelf: 'center',
    width: '72%',
    height: 10,
    borderRadius: radius.pill,
  },
  // Боковая грань (правая): вертикальный параллелограмм — верх «уходит» назад-вверх.
  side: {
    position: 'absolute',
    top: '22%',
    left: '71.5%',
    width: '15%',
    bottom: '11%',
    borderTopRightRadius: 3,
    transform: [{ skewY: '-11deg' }],
  },
  // Столешница со свесом: горизонтальный параллелограмм (skewX), светлее всего — свет сверху.
  top: {
    position: 'absolute',
    top: '14%',
    left: '12%',
    width: '68%',
    height: 12,
    backgroundColor: color.surface,
    borderRadius: 3,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
    transform: [{ skewX: '-32deg' }],
  },
  // Корпус (фронт): розовое «дерево», в нём два фасада.
  body: {
    position: 'absolute',
    top: '19%',
    left: '10%',
    width: '62%',
    bottom: '8%',
    borderBottomLeftRadius: 4,
    borderBottomRightRadius: 4,
    borderTopLeftRadius: 3,
  },
  // Фасад ящика: светлая плита с фрезерованной рамкой и круглой ручкой.
  drawerFace: {
    position: 'absolute',
    top: '7%',
    left: '7%',
    right: '7%',
    height: '41%',
    borderRadius: 3,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
  },
  drawerFaceLow: { top: '52%' },
  faceFrame: {
    position: 'absolute',
    top: 5,
    left: 5,
    right: 5,
    bottom: 5,
    borderRadius: 2,
    borderWidth: 1,
  },
  // Круглая ручка-кнопка («латунь» → наша роза), по центру верхней трети фасада.
  knob: {
    position: 'absolute',
    top: '20%',
    alignSelf: 'center',
    width: 7,
    height: 7,
    borderRadius: radius.pill,
  },
  foot: {
    position: 'absolute',
    bottom: '4%',
    width: '9%',
    height: '5%',
    borderRadius: 2,
  },
  footLeft: { left: '13%' },
  footRight: { left: '63%' },
  // ---- открытый: верхний ящик выдвинут ----
  // Тёмный проём на месте верхнего ящика.
  cavityOpen: {
    position: 'absolute',
    top: '7%',
    left: '7%',
    right: '7%',
    height: '41%',
    borderRadius: 3,
  },
  // Светлый борт выдвинутого лотка — над съехавшим фасадом.
  pulledTray: {
    position: 'absolute',
    top: '44%',
    left: '6%',
    width: '58%',
    height: '6%',
    backgroundColor: color.surface,
    borderTopLeftRadius: 3,
    borderTopRightRadius: 3,
    borderWidth: StyleSheet.hairlineWidth,
    borderBottomWidth: 0,
    borderColor: color.line,
  },
  // Выдвинутый фасад: ниже и левее корпуса («на зрителя»), чуть крупнее.
  pulledFace: {
    position: 'absolute',
    top: '50%',
    left: '4%',
    width: '64%',
    height: '26%',
    borderRadius: 3,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
  },
});