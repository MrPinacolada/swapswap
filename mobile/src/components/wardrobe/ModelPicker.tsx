import { memo, useCallback, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, useWindowDimensions, View } from 'react-native';

import { Ionicons } from '@expo/vector-icons';

import { haptics } from '../../lib/haptics';
import { color, radius, space, type } from '../../theme';
import type { ModelPreset } from '../../types/wardrobe';
import { Img } from '../ui/Img';
import { SwipeHint } from './SwipeHint';

/**
 * §3.3: ряд фигур для выбора «на ком показывать». Живёт внутри `ModelPickerScreen`.
 *
 * **Ряд, а не сетка** (owner 2026-08-25). Сетка 2×3 давала фигуры крупнее, но ряд оставляет их в
 * одном горизонтальном сравнении: человек выбирает не «нравится», а «ближе ко мне», и это
 * сравнение соседей, а не осмотр каждой по очереди. Прокрутка вбок его сохраняет.
 *
 * **Больше половины экрана вместо прежних 84pt.** На 84pt телосложение на фотографии в полный
 * рост физически не разглядеть — то есть единственный признак, по которому идёт выбор, был не
 * виден. Крупный кадр — весь смысл переезда на отдельный экран, здесь для этого есть место.
 *
 * ⚠️ **У фигур нет видимых подписей с размером** (гейт UX). Платье размера L — нейтрально, а
 * сказать про СЕБЯ «я L», глядя на фотографию фигуры, — уже самооценка тела, и в этот момент она
 * ни к чему. Выбор — чистый тап по картинке; для скринридера порядковый номер, а не размер.
 * Внутренние идентификаторы (`xs`…`xl`, ключи хранилища) не трогаются — они уже отделены от
 * подписи на бэке.
 */

/** Кадры фигур 677×1200 — пропорцию держим точно, иначе обрежет ступни или макушку. */
const FIGURE_RATIO = 677 / 1200;

/** Чуть больше половины экрана: вторая карточка обрезается краем и этим сама зовёт листать
 *  дальше, а две фигуры рядом остаются сравнимыми. Считается от ширины устройства, а не числом:
 *  на 320pt фиксированные 200 съели бы весь экран и убили бы сравнение.
 *
 *  M-04: доля от ширины была правильной идеей с неправильным замером — `Dimensions.get('window')`
 *  на импорте модуля снимает ширину ОДИН РАЗ, в портрете при старте, и потом не меняется. В
 *  леттербокс-окне (~194 dp) фигура оставалась 218 dp шириной и вылезала за экран. Доля та же,
 *  ширина живая. */
const FIGURE_W_RATIO = 0.52;

export interface ModelPickerProps {
  presets: ModelPreset[];
  chosenPresetId: string | null;
  /** Загруженное своё фото. Есть — карточка показывает ЕГО: человек видит, на ком будут вещи,
   *  а не иконку камеры, за которой непонятно что сохранилось. */
  ownPhotoUri?: string | null;
  onPickPreset: (id: string) => void;
  onUseOwnPhoto: () => void;
  busy?: boolean;
  /** Экран открыт. RN `Modal` держит детей смонтированными и когда скрыт, поэтому подсказку
   *  привязываем к показу, а не к монтированию: иначе она отыграет в невидимом окне. */
  active?: boolean;
}

export const ModelPicker = memo(function ModelPicker({
  presets,
  chosenPresetId,
  ownPhotoUri = null,
  onPickPreset,
  onUseOwnPhoto,
  busy = false,
  active = true,
}: ModelPickerProps) {
  // Человек уже листал сам: подсказка гаснет и больше не возвращается. Здесь нужно именно
  // состояние, а не ref: от него зависит, рисовать ли значок.
  const [touched, setTouched] = useState(false);
  const onTouch = useCallback(() => setTouched(true), []);
  const figureW = Math.round(useWindowDimensions().width * FIGURE_W_RATIO);

  // Своё фото выбрано, когда оно есть, а готовая фигура не выбрана: это два взаимоисключающих
  // состояния одного поля `tryon_model_key` на бэке.
  const ownOn = ownPhotoUri != null && chosenPresetId == null;

  return (
    <>
      <ScrollView
        horizontal
        showsHorizontalScrollIndicator={false}
        // Без этого ScrollView забирает всю свободную высоту слота и выдавливает подсказку к
        // нижнему краю экрана: она отрывается от ряда и перестаёт про него говорить.
        style={styles.reelBox}
        contentContainerStyle={styles.reel}
        // Палец коснулся ряда: подсказка снимается сразу, ещё до того, как ряд поедет. Иначе
        // анимация доигрывала бы поверх жеста и отнимала управление.
        onScrollBeginDrag={onTouch}
        onTouchStart={onTouch}
      >
        {/* Своё фото — ПЕРВАЯ клетка барабана (owner 2026-08-27), той же величины, что фигуры:
          свой снимок садится точнее любой готовой фигуры, и путь к нему не должен прятаться за
          прокруткой пяти чужих. Готовые фигуры остаются рядом — на них падает вторая половина
          кадра, и сравнение «своё или ближайшая» никуда не девается. */}
        <Pressable
          disabled={busy}
          onPress={() => {
            haptics.tick();
            onUseOwnPhoto();
          }}
          style={[
            styles.figure,
            { width: figureW },
            ownPhotoUri ? null : styles.ownEmpty,
            ownOn ? styles.figureOn : null,
          ]}
          accessibilityRole="button"
          accessibilityState={{ selected: ownOn }}
          accessibilityLabel={
            ownPhotoUri ? 'Твоё фото, заменить' : 'Использовать своё фото'
          }
        >
          {ownPhotoUri ? (
            <>
              <Img uri={ownPhotoUri} style={styles.figureImg} />
              {/* Плашка поверх своего фото: карточка выглядит как фигура, и без подписи непонятно,
                что тап по ней ведёт к замене, а не к очередному выбору. */}
              <View style={styles.ownTag} pointerEvents="none">
                <Ionicons
                  name="camera-outline"
                  size={13}
                  color={color.onAccent}
                />
                <Text style={styles.ownTagText}>Твоё фото</Text>
              </View>
              {ownOn ? (
                <View style={styles.check} pointerEvents="none">
                  <Ionicons name="checkmark" size={15} color={color.onAccent} />
                </View>
              ) : null}
            </>
          ) : (
            <View style={styles.ownInner}>
              <Ionicons
                name="camera-outline"
                size={26}
                color={color.primaryDeep}
              />
              <Text style={styles.ownText}>Своё фото</Text>
            </View>
          )}
        </Pressable>

        {presets.map((p, i) => {
          const on = p.id === chosenPresetId;
          return (
            <Pressable
              key={p.id}
              disabled={busy}
              onPress={() => {
                haptics.tick();
                onPickPreset(p.id);
              }}
              // Состояния нажатия у фигуры НЕТ. Прозрачность поверх светлого фона не притемняет
              // фотографию, а выбеливает её — по тапу фигура вспыхивала белым (owner 2026-08-27).
              // Обратная связь тут и не нужна: тап закрывает экран в тот же кадр
              // (`ModelPickerScreen.pick`), а подтверждение даёт хаптика и рамка на вернувшемся
              // экране. То же и про `busy`: гасить весь ряд ради запроса, которого человек уже не
              // увидит, — это просто вспышка на прощание.
              style={[styles.figure, { width: figureW }, on ? styles.figureOn : null]}
              accessibilityRole="button"
              accessibilityState={{ selected: on }}
              accessibilityLabel={`Фигура ${i + 1} из ${presets.length}`}
            >
              <Img uri={p.url} style={styles.figureImg} />
              {on ? (
                <View style={styles.check} pointerEvents="none">
                  <Ionicons name="checkmark" size={15} color={color.onAccent} />
                </View>
              ) : null}
            </Pressable>
          );
        })}
      </ScrollView>
      <View style={styles.hintSlot}>
        <SwipeHint visible={active && !touched} />
      </View>
    </>
  );
});

const styles = StyleSheet.create({
  reelBox: { flexGrow: 0 },
  reel: { gap: 10, paddingHorizontal: space.gutter, alignItems: 'center' },
  // Высоту слот держит сам — её задаёт подсказка, которая не схлопывается, даже когда её не
  // видно (см. `SwipeHint`). Здесь только отступ.
  hintSlot: { marginTop: space.md, alignItems: 'center' },
  figure: {
    // width — из живой ширины окна (FIGURE_W_RATIO), задаётся в компоненте.
    aspectRatio: FIGURE_RATIO,
    borderRadius: radius.lg,
    overflow: 'hidden',
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
    backgroundColor: color.surface,
  },
  // Выбранная — рамкой брендовой розой, а не галочкой поверх картинки: рамка читается на
  // расстоянии и не закрывает фигуру, ради которой человек сюда смотрит.
  figureOn: { borderWidth: 2, borderColor: color.primaryDeep },
  figureImg: { width: '100%', height: '100%' },
  check: {
    position: 'absolute',
    right: 8,
    bottom: 8,
    width: 26,
    height: 26,
    borderRadius: radius.pill,
    backgroundColor: color.primaryDeep,
    alignItems: 'center',
    justifyContent: 'center',
  },
  // Пунктир — тот же язык «сюда можно положить», что у плитки «+ новый шкаф» и пустого слота.
  ownEmpty: {
    borderWidth: 1,
    borderStyle: 'dashed',
    borderColor: color.primarySoft,
    backgroundColor: 'transparent',
  },
  ownInner: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    gap: space.sm,
  },
  ownText: { ...type.label, color: color.primaryDeep, textAlign: 'center' },
  ownTag: {
    position: 'absolute',
    left: 8,
    bottom: 8,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    paddingHorizontal: space.sm,
    paddingVertical: 5,
    borderRadius: radius.pill,
    backgroundColor: color.primaryDeep,
  },
  ownTagText: { ...type.label, fontSize: 12, color: color.onAccent },
});
