import { Ionicons } from '@expo/vector-icons';
import { useEffect, useState } from 'react';
import {
  AccessibilityInfo,
  Animated,
  Modal,
  Pressable,
  StyleSheet,
  Text,
  useWindowDimensions,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useMenu } from '../../store/menu';
import { color, font, radius, shadow } from '../../theme';

/**
 * Меню действий, всплывающее у кнопки, которая его открыла (D-114). Монтируется ОДИН раз в
 * App.tsx рядом с остальными хостами.
 *
 * RN `<Modal>`, а не шторка проекта: меню обязано встать в произвольную точку экрана — вплотную
 * к «•••», по которому только что нажали, — а лист снизу по определению стоит снизу. Тот же
 * приём уже используют церемонии и оверлей анонсов, так что второго языка окон здесь не
 * появляется: шторка отвечает за ВОПРОСЫ, меню — за выбор действия.
 *
 * Геометрия считается ДО первого кадра, а не замеряется после: высота списка полностью
 * определена нашими же стилями (ROW_H на пункт плюс поля), поэтому меню сразу рисуется на своём
 * месте. Замер по `onLayout` дал бы кадр в неверной позиции — заметный прыжок.
 */

const ROW_H = 50;
const WIDTH = 232;
const GAP = 6; // зазор между кнопкой и меню
const MARGIN = 12; // минимальный отступ от края экрана

export function AnchoredMenu() {
  const request = useMenu((s) => s.request);
  const settle = useMenu((s) => s.settle);
  const insets = useSafeAreaInsets();
  const { width: screenW, height: screenH } = useWindowDimensions();
  const [reduceMotion, setReduceMotion] = useState(false);

  const [anim] = useState(() => new Animated.Value(0));

  useEffect(() => {
    let alive = true;
    void AccessibilityInfo.isReduceMotionEnabled().then((v) => alive && setReduceMotion(v));
    const sub = AccessibilityInfo.addEventListener('reduceMotionChanged', setReduceMotion);
    return () => {
      alive = false;
      sub.remove();
    };
  }, []);

  useEffect(() => {
    if (request == null) return;
    anim.setValue(reduceMotion ? 1 : 0);
    if (reduceMotion) return;
    Animated.timing(anim, {
      toValue: 1,
      duration: 130,
      useNativeDriver: true,
    }).start();
  }, [request?.key, request, anim, reduceMotion]);

  if (request == null) return null;

  const { anchor, actions } = request;
  const height = actions.length * ROW_H;

  // Вниз от кнопки — если внизу не помещается, разворачиваемся вверх. Именно разворачиваемся, а
  // не прижимаемся к краю: меню, налезшее на собственную кнопку, скрывает то, по чему нажали.
  const below = anchor.y + anchor.height + GAP;
  const fitsBelow = below + height <= screenH - insets.bottom - MARGIN;
  const top = fitsBelow ? below : Math.max(insets.top + MARGIN, anchor.y - height - GAP);

  // По горизонтали равняем ПРАВЫЙ край меню по правому краю кнопки: «•••» почти всегда прижат
  // вправо, и меню, растущее влево от него, не вылезает за экран.
  const rawLeft = anchor.x + anchor.width - WIDTH;
  const left = Math.min(Math.max(rawLeft, MARGIN), screenW - WIDTH - MARGIN);

  // Уходит меню мгновенно, без обратной анимации: выбор пункта должен ощущаться как нажатие
  // кнопки, а не как закрытие окна. Появление, наоборот, анимировано — оттуда, где стоит «•••».
  const close = (id: string | null) => settle(id);

  return (
    <Modal transparent visible animationType="none" statusBarTranslucent onRequestClose={() => close(null)}>
      {/* Тап мимо = отмена. Подложка ЧУТЬ затемняет: без неё меню сливалось с экраном (владелец
          2026-08-21 «тултипа вообще не видно»). Затемнение лёгкое — меню не забирает экран, оно
          продолжение кнопки, и карточка под ним должна оставаться узнаваемой. */}
      <Pressable style={styles.backdrop} onPress={() => close(null)} accessibilityLabel="Закрыть меню" />
      <Animated.View
        style={[
          styles.card,
          shadow.float,
          { top, left, width: WIDTH },
          {
            opacity: anim,
            transform: [
              {
                translateY: anim.interpolate({
                  inputRange: [0, 1],
                  // Выезжает ОТ кнопки: вниз-раскрывающееся меню приходит сверху, вверх- — снизу.
                  outputRange: [fitsBelow ? -6 : 6, 0],
                }),
              },
            ],
          },
        ]}
        accessibilityViewIsModal
      >
        {actions.map((a, i) => {
          const danger = a.tone === 'danger';
          return (
            <Pressable
              key={a.id}
              onPress={() => close(a.id)}
              style={({ pressed }) => [
                styles.row,
                i > 0 && styles.rowNext,
                pressed && styles.rowPressed,
              ]}
              accessibilityRole="menuitem"
              accessibilityLabel={a.label}
            >
              {a.icon ? (
                <Ionicons
                  name={a.icon as keyof typeof Ionicons.glyphMap}
                  size={19}
                  color={danger ? color.danger : color.ink}
                />
              ) : null}
              <Text style={[styles.label, danger && styles.labelDanger]} numberOfLines={1}>
                {a.label}
              </Text>
            </Pressable>
          );
        })}
      </Animated.View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: 'rgba(31,25,30,0.16)',
  },
  card: {
    position: 'absolute',
    // ЧИСТО БЕЛЫЙ, а не `surface`. Карточка вещи — тот же `surface` (#fdf7f9), и меню поверх неё
    // не читалось вовсе; фирменная тень тут не спасает — она розовая и мягкая, то есть ровно
    // цвета страницы. Белый на пудровой бумаге — единственная поверхность, которая явно «выше».
    backgroundColor: color.white,
    borderRadius: radius.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
    // БЕЗ вертикальных полей. С ними подсветка нажатой строки — прямоугольник со своими прямыми
    // углами — вставала внутрь скруглённой карточки, да ещё с белой полоской над собой: владелец
    // 2026-08-21 «active состояние криво заливку делает». Строки идут вплотную к краям, и
    // `overflow: hidden` режет заливку ровно по радиусу карточки — как в системных меню.
    overflow: 'hidden',
  },
  row: { flexDirection: 'row', alignItems: 'center', gap: 11, height: ROW_H, paddingHorizontal: 14 },
  rowNext: { borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: color.line },
  rowPressed: { backgroundColor: color.surfaceSunk },
  label: { flex: 1, fontFamily: font.medium, fontSize: 15, color: color.ink },
  // `danger`, а не роза. Роза в приложении означает «беру» (цветовой закон), и красить ею
  // удаление значит размывать этот закон. Токен заведён ровно под деструктив и уже так работает
  // в листе действий по фото в чате (`ChatPhotoActionsSheet`).
  labelDanger: { color: color.danger },
});
