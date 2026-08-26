import { forwardRef, useCallback, useImperativeHandle, useState } from 'react';
import { Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Ionicons } from '@expo/vector-icons';

import { color, font, space, type } from '../../theme';
import type { ModelPreset } from '../../types/wardrobe';
import { ModelPicker } from './ModelPicker';

/**
 * §3.3: «на ком показывать вещи» — отдельный полноэкранный шаг.
 *
 * **Почему экран, а не блок в ленте (owner 2026-08-25, разворот вчерашнего решения).** Вчера
 * выбор жил прямо в ленте образов: аргумент был про воронку — шкаф завели шестеро из 74, и
 * каждый лишний экран её режет. Владелец посмотрел вживую: «не считывается вообще». Причина
 * оказалась структурной, а не в размере шрифта:
 *
 * - заголовок блока и заголовок ленты были ОДНИМ токеном `type.h2`, то есть набраны как ровня —
 *   и выбор читался как ещё одна секция ленты, а не как шаг, который надо закончить;
 * - блок лежал НИЖЕ шапки ленты (погода, «Все образы»), то есть структурно был подчинённым;
 * - фигуры шириной 84pt. Это фотографии людей в полный рост, и на 84pt телосложение не
 *   разглядеть — единственный признак, по которому идёт выбор, был не виден.
 *
 * Вывод, который стоит помнить: блок не «плохо оформили», ему было нечем заявить о себе внутри
 * чужой иерархии. Отсюда экран.
 *
 * **Строится тем же приёмом, что `ModelPhotoSheet` и `WardrobeCategoryPicker`** — RN `Modal`
 * (не bottom-sheet: жесты шторки конфликтуют со скроллом, B-13/B-55) плюс общий трёхчастный
 * `topBar`. Переиспользуемого компонента полноэкранной поверхности в проекте нет вовсе, каждая
 * скопирована с `CategoryPicker`; повторяю ту же копию сознательно, чтобы поверхность не
 * оказалась пятой по счёту и при этом единственной непохожей.
 *
 * Рифма с `ModelPhotoSheet` здесь не украшение: это следующий шаг второй дороги, и человек
 * попадает туда прямо отсюда.
 */

export interface ModelPickerHandle {
  open: () => void;
}

interface Props {
  presets: ModelPreset[];
  chosenPresetId: string | null;
  /** Своё фото, если человек его загрузил: карточка «Своё фото» показывает ЕГО, а не иконку. */
  ownPhotoUri: string | null;
  onPickPreset: (id: string) => void;
  onUseOwnPhoto: () => void;
  busy?: boolean;
}

export const ModelPickerScreen = forwardRef<ModelPickerHandle, Props>(function ModelPickerScreen(
  { presets, chosenPresetId, ownPhotoUri, onPickPreset, onUseOwnPhoto, busy = false },
  ref,
) {
  const insets = useSafeAreaInsets();
  const [visible, setVisible] = useState(false);

  useImperativeHandle(ref, () => ({ open: () => setVisible(true) }), []);

  const close = useCallback(() => setVisible(false), []);

  // Тап по фигуре — сразу выбор и закрытие, без отдельной «Продолжить». Ставка низкая, это
  // сказано прямым текстом в подзаголовке, а лишний тап на низкой ставке читается как недоверие.
  const pick = useCallback(
    (id: string) => {
      onPickPreset(id);
      close();
    },
    [onPickPreset, close],
  );

  // Своё фото ведёт в инструкцию: экран уходит, чтобы два полноэкранных Modal не стояли стопкой.
  const own = useCallback(() => {
    close();
    onUseOwnPhoto();
  }, [close, onUseOwnPhoto]);

  return (
    <Modal visible={visible} animationType="slide" onRequestClose={close}>
      <View style={[styles.root, { paddingTop: insets.top + 4 }]}>
        <View style={styles.topBar}>
          <Pressable
            onPress={close}
            style={styles.iconBtn}
            accessibilityRole="button"
            accessibilityLabel="Закрыть"
          >
            <Ionicons name="close" size={22} color={color.ink} />
          </Pressable>
          <Text style={styles.barTitle}>Примерка</Text>
          <View style={styles.iconBtn} />
        </View>

        {/* Колонка, а не вертикальный скролл. Скролл здесь давал ровно тот дефект, который видно
            на первом же прогоне: фигуры прижимались к верху, и нижняя треть экрана оставалась
            пустой — экран читался как недособранный. Свободную высоту забирает сам ряд фигур,
            а оговорка уходит вниз, где ей и место. */}
        <Text style={styles.title}>На ком показывать вещи?</Text>
        {/* «Ближе к твоей», а не «твой размер»: выбор про посадку вещей, а не про оценку себя
            (гейт UX). И сразу снимаем ставку — иначе шаг читается как приговор. */}
        <Text style={styles.sub}>
          Выбери фигуру ближе к твоей: вещи сядут достовернее. Поменять можно когда угодно.
        </Text>

        <View style={[styles.reelSlot, { paddingBottom: insets.bottom + space.md }]}>
          <ModelPicker
            presets={presets}
            chosenPresetId={chosenPresetId}
            ownPhotoUri={ownPhotoUri}
            onPickPreset={pick}
            onUseOwnPhoto={own}
            busy={busy}
            active={visible}
          />
        </View>

      </View>
    </Modal>
  );
});

const styles = StyleSheet.create({
  // Общий блок полноэкранной поверхности — побайтово тот же, что в ModelPhotoSheet и
  // WardrobeCategoryPicker. Расхождение здесь читалось бы как «другой экран другого приложения».
  root: { flex: 1, backgroundColor: color.bg },
  topBar: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: space.gutter,
    paddingBottom: space.sm,
  },
  iconBtn: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  barTitle: {
    flex: 1,
    textAlign: 'center',
    fontFamily: font.semibold,
    fontSize: 17,
    color: color.ink,
  },

  title: { ...type.screen, paddingHorizontal: space.gutter, paddingTop: space.xs },
  sub: {
    ...type.body,
    fontSize: 15,
    lineHeight: 21,
    color: color.muted,
    paddingHorizontal: space.gutter,
    paddingTop: space.sm,
  },
  // Ряд занимает всю свободную высоту и центрируется в ней: остаток превращается в поля вокруг
  // фигур, а не в дыру под ними.
  reelSlot: { flex: 1, justifyContent: 'center' },
});
