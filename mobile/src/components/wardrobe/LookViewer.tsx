import { forwardRef, useCallback, useImperativeHandle, useState } from 'react';
import { Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Ionicons } from '@expo/vector-icons';

import { haptics } from '../../lib/haptics';
import { offWeatherLine } from '../../lib/weather';
import { color, font, radius, space, type } from '../../theme';
import type { WeatherBadge } from '../../types/wardrobe';
import type { LookHint } from './TodayStrip';
import { Img } from '../ui/Img';
import { PinchZoom } from '../ui/PinchZoom';

/**
 * §3.3: образ дня во весь экран.
 *
 * **Зачем отдельная поверхность.** Тап по карточке вёл прямо в конструктор — а там отрисованного
 * образа нет вовсе, только слоты с вырезками. То есть человек нажимал на картинку и попадал туда,
 * где картинки не было: единственное, ради чего он нажал, исчезало (owner 2026-08-25).
 *
 * Здесь картинка и есть содержимое, а переход в конструктор — действие рядом с ней. Порядок
 * обратный прежнему и правильный: сначала показать то, на что нажали, потом предложить, что с этим
 * делать.
 *
 * Зум тем же `PinchZoom`, что в шторке примерки: результат разглядывают одинаково, где бы он ни
 * открылся, и второй жест для того же действия был бы разнобоем.
 */

export interface LookViewerHandle {
  open: (lookId: number, url: string, hint?: LookHint) => void;
}

/**
 * Значок погодного вердикта. РАНЬШЕ ЗДЕСЬ БЫЛ ЦВЕТ: синяя пилюля на «прохладно», оранжевая на
 * «жарко». Снято на полировке, и причина в самой поверхности.
 *
 * Экран чёрный ровно затем, чтобы не подкрашивать вещь: человек смотрит на кадр и решает, идёт ли
 * ему этот мятный. Цветная пилюля под кадром — единственное другое цветное пятно на экране, и она
 * тянет восприятие цвета на себя, то есть мешает ровно тому, ради чего сюда зашли. Значка и слова
 * для четырёх состояний достаточно: смысл несёт текст, значок ускоряет чтение, цвет не нужен ни
 * одному из них. Заодно уходит синий с оранжевым — цвета, которых в палитре бренда нет вовсе.
 */
const BADGE_ICON: Record<WeatherBadge['tone'], keyof typeof Ionicons.glyphMap | null> = {
  ok: null, // подтверждению значок не нужен: сказать «всё в порядке» дважды нечем
  cold: 'snow-outline',
  hot: 'sunny-outline',
  wet: 'umbrella-outline',
};

interface Props {
  /** Перейти в конструктор с этим образом. */
  onOpenComposer: (lookId: number) => void;
  /** Положить образ дня в «Мои образы». Показывается только у образов дня: у собранного вручную
   *  он уже там, и кнопка была бы обещанием без действия. */
  onSaveDaily?: (lookId: number) => Promise<void>;
  /** D-121: убрать это предложение из ленты. Тоже только у образов дня — свои образы человек
   *  удаляет в конструкторе, и второй способ убрать то же самое с глаз плодил бы два похожих
   *  действия рядом. Отмена живёт в тосте, поэтому здесь без подтверждения. */
  onHideDaily?: (lookId: number) => void;
}

export const LookViewer = forwardRef<LookViewerHandle, Props>(function LookViewer(
  { onOpenComposer, onSaveDaily, onHideDaily },
  ref,
) {
  const insets = useSafeAreaInsets();
  // Содержимое и видимость — РАЗДЕЛЬНО, и это не аккуратность ради аккуратности. Пока они были
  // одним состоянием, закрытие гасило картинку мгновенно, а окно ещё уезжало: кадр исчезал, под
  // ним не оставалось ничего, и кнопка на глазах взлетала вверх по опустевшей раскладке.
  // Теперь закрытие только прячет окно, а содержимое остаётся смонтированным — раскладка не
  // меняется, пока анимация идёт. Чистить его незачем: следующее открытие перезапишет.
  const [state, setState] = useState<{ lookId: number; url: string; hint?: LookHint } | null>(
    null,
  );
  const [visible, setVisible] = useState(false);
  // Сохранение живёт ЗДЕСЬ, а не за переходом в конструктор (owner 2026-08-26). Человек смотрит на
  // готовый образ и хочет забрать именно его; вести его для этого на экран правки значит просить
  // пройти мимо цели. `saved` гасит кнопку после успеха: второй тап создал бы вторую копию.
  const [savingDaily, setSavingDaily] = useState(false);
  const [saved, setSaved] = useState(false);

  useImperativeHandle(
    ref,
    () => ({
      open: (lookId: number, url: string, hint?: LookHint) => {
        setState({ lookId, url, hint });
        setSaved(false);
        setVisible(true);
      },
    }),
    [],
  );

  const close = useCallback(() => setVisible(false), []);

  return (
    <Modal visible={visible} animationType="fade" transparent onRequestClose={close}>
      {/* Тёмная подложка, а не бумага: во весь экран смотрят на КАРТИНКУ, и светлый фон вокруг
          неё съедал бы контраст рендера, ради которого всё и затевалось. */}
      <GestureHandlerRootView style={[styles.root, { paddingTop: insets.top + 4 }]}>
        <View style={styles.topBar}>
          <Pressable
            onPress={close}
            style={styles.iconBtn}
            accessibilityRole="button"
            accessibilityLabel="Закрыть"
          >
            <Ionicons name="close" size={24} color={color.white} />
          </Pressable>
        </View>

        {state ? (
          <View style={styles.frameWrap}>
            {/* ОДНА рамка и один радиус. Сначала здесь была светлая «паспарту» вокруг кадра —
                внешняя скруглённая плита с отступом и картинка внутри. Скругления двух вложенных
                поверхностей на iOS не сошлись: родитель обрезает квадратный угол дочернего по
                своей дуге, и белая полоса на углу выглядела толще, чем по краям. Радиус на
                дочернем не помог ни на обёртке жеста, ни на самой картинке.
                Границы тоже нет: даже волосяная давала видимые белые полосы по краям кадра.
                Светлый снимок на тёмной подложке отделяется сам, обводить его нечем и незачем. */}
            <View style={styles.frame}>
              <PinchZoom style={styles.zoom}>
                <Img uri={state.url} style={styles.photo} contentFit="contain" />
              </PinchZoom>
            </View>

          </View>
        ) : null}

        <View style={[styles.bottom, { paddingBottom: Math.max(insets.bottom, space.md) }]}>
          {/* Чип живёт в НИЖНЕМ блоке, хотя описывает кадр. Пробовал вложить его в обёртку кадра,
              чтобы связать близостью, — и получил наложение на кнопку: кадр занимает там всю
              высоту, вдвоём они в неё не влезают и переполняют контейнер. Связь держится не
              вложенностью, а отступами: 20 сверху (нижнее поле обёртки кадра) и 20 снизу, заданные
              ЯВНО. Через `gap` их не выразить: он одинаков для всех детей блока, а кнопкам между
              собой нужно меньше. */}
          {state?.hint?.badge ? (
            <View style={styles.badge}>
              {BADGE_ICON[state.hint.badge.tone] ? (
                <Ionicons
                  name={BADGE_ICON[state.hint.badge.tone] as keyof typeof Ionicons.glyphMap}
                  size={14}
                  color={color.white}
                />
              ) : null}
              {/* «Сейчас» впереди (owner 2026-08-26) — без него строка начиналась с голого
                  числа и читалась как характеристика образа, а не как погода за окном прямо
                  в эту минуту. А именно минута здесь и есть весь смысл: образ подобран один раз
                  за сутки, а эта строка пересчитывается на каждом открытии. */}
              {state.hint.weather ? (
                <Text style={styles.badgeWeather}>Сейчас {state.hint.weather} · </Text>
              ) : null}
              <Text style={styles.badgeText}>{state.hint.badge.text}</Text>
            </View>
          ) : null}
          {/* B-77 этап 2: честная строка off_weather-образа — НЕЗАВИСИМО от чипа выше: бадж
              пересчитывается по текущей погоде и у образа, собранного мимо неё, может честно
              молчать «в этом норм» — тогда говорить обязана эта строка. Копия утверждена
              UX-гейтом 2026-08-28 (offWeatherLine). */}
          {state?.hint?.offWeather ? (
            <Text style={styles.offWeather}>{offWeatherLine(state.hint.comfortBand)}</Text>
          ) : null}
          {/* ⚠️ Здесь стояла подпись «это примерка, не фото». Снята владельцем 2026-08-26. Она была
              не украшением: во весь экран сгенерированный кадр убедительнее всего, и именно здесь
              его легче всего принять за настоящую фотографию. Другого места, где об этом сказано
              словом, в приложении НЕТ. */}
          {state?.hint?.daily && onSaveDaily ? (
            <Pressable
              onPress={() => {
                if (savingDaily || saved) return;
                haptics.tick();
                const id = state.lookId;
                setSavingDaily(true);
                void onSaveDaily(id)
                  .then(() => {
                    setSaved(true);
                    close();
                  })
                  .finally(() => setSavingDaily(false));
              }}
              disabled={savingDaily || saved}
              style={({ pressed }) => [
                styles.cta,
                pressed && !savingDaily ? styles.pressed : null,
                savingDaily || saved ? styles.ctaBusy : null,
              ]}
              accessibilityRole="button"
              accessibilityLabel="Сохранить в мои образы"
            >
              <Ionicons name="bookmark-outline" size={17} color={color.ink} />
              <Text style={styles.ctaText}>
                {savingDaily ? 'Сохраняю…' : 'Сохранить в мои образы'}
              </Text>
            </Pressable>
          ) : null}
          <Pressable
            onPress={() => {
              haptics.tick();
              const id = state?.lookId;
              close();
              if (id != null) onOpenComposer(id);
            }}
            style={({ pressed }) => [
              styles.cta,
              // Есть главное действие — это становится ТЕКСТОВЫМ, без заливки и без рамки.
              // Обведённая пилюля рядом с белой плитой давала две одинаковые по форме кнопки, и
              // выбор читался как равный, хотя он не равный. А ещё её контур рифмовался с
              // пилюлей баджа — два разных по смыслу элемента выглядели роднёй.
              state?.hint?.daily && onSaveDaily ? styles.ctaQuiet : null,
              pressed ? styles.pressed : null,
            ]}
            accessibilityRole="button"
            accessibilityLabel="Перейти в образ"
          >
            <Text
              style={[
                styles.ctaText,
                state?.hint?.daily && onSaveDaily ? styles.ctaQuietText : null,
              ]}
            >
              Перейти в образ
            </Text>
            {/* Стрелки здесь нет (owner 2026-08-26). У текстовой кнопки без заливки она читалась
                как отдельный значок рядом со словами, а не как их продолжение, и тянула взгляд к
                вторичному действию. Белая плита выше и так главнее по весу — подсказывать
                направление нечем и незачем. */}
          </Pressable>
          {/* D-121, owner: «главное, чтобы юзер мог убрать из ленты образ, который сделал не он».
              Третьим по весу и самым тихим: это выход, а не предложение. Подтверждения нет
              намеренно — отмена ждёт в тосте четыре с половиной секунды, и модальное окно на
              каждое «не понравилось» отвадило бы ровно от того действия, ради которого фича и
              заведена. */}
          {state?.hint?.daily && onHideDaily ? (
            <Pressable
              onPress={() => {
                haptics.tick();
                const id = state.lookId;
                close();
                if (id != null) onHideDaily(id);
              }}
              style={({ pressed }) => [styles.hide, pressed ? styles.pressed : null]}
              accessibilityRole="button"
              accessibilityLabel="Скрыть из ленты"
            >
              <Text style={styles.hideText}>Скрыть из ленты</Text>
            </Pressable>
          ) : null}
        </View>
      </GestureHandlerRootView>
    </Modal>
  );
});

const styles = StyleSheet.create({
  hide: { alignSelf: 'center', paddingVertical: 10, paddingHorizontal: space.md },
  hideText: { ...type.micro, color: 'rgba(255,255,255,0.6)' },
  badge: {
    flexDirection: 'row',
    alignItems: 'center',
    alignSelf: 'center',
    gap: 5,
    // Отступы вокруг чипа РАВНЫЕ (owner 2026-08-26). Ставил разные, чтобы близостью привязать чип
    // к кадру; вживую разница читается как сбитая вёрстка, а не как замысел. Сверху зазор даёт
    // нижнее поле обёртки кадра, снизу — этот margin, и числа обязаны совпадать.
    marginBottom: space.gutter,
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: radius.pill,
    // Стекло, а не цвет: тон вердикта несут значок и слово (см. BADGE_ICON).
    backgroundColor: 'rgba(255,255,255,0.14)',
  },
  badgeWeather: { ...type.label, fontFamily: font.regular, color: 'rgba(255,255,255,0.72)' },
  badgeText: { ...type.label, fontFamily: font.semibold, color: color.white },
  // B-77: строка без чипа — это оговорка, а не вердикт; стекло чипа сделало бы её вторым баджем.
  offWeather: {
    ...type.label,
    fontFamily: font.regular,
    color: 'rgba(255,255,255,0.72)',
    alignSelf: 'center',
    textAlign: 'center',
    marginBottom: space.gutter,
  },
  // ⚠️ НЕ `color.photoBackdrop`. На полировке фон был переведён на этот токен: он заведён для
  // полноэкранных фото-поверхностей и аргументирует себя тем, что тонированный фон подкрашивает
  // восприятие цвета вещи. Владелец забраковал сразу же: «глухой бэкдроп не нравится».
  //
  // Разница в том, ЧТО ЭТО ЗА ПОВЕРХНОСТЬ. Кроппер аватара и просмотр кадра из чата — отдельные
  // экраны, там гасить всё вокруг правильно. Здесь модалка лежит ПОВЕРХ ленты гардероба, и
  // просвечивающий фон говорит, что ты никуда не ушёл и закроешь её одним движением. Глухой чёрный
  // это сообщение стирает: экран читается как новый, а не как слой.
  root: { flex: 1, backgroundColor: 'rgba(24,20,24,0.96)' },
  topBar: { flexDirection: 'row', paddingHorizontal: space.sm },
  iconBtn: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  frameWrap: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: space.gutter },
  frame: {
    width: '100%',
    aspectRatio: 768 / 1376,
    maxHeight: '100%',
    borderRadius: radius.lg,
    overflow: 'hidden',
    backgroundColor: color.surface,
  },
  zoom: { flex: 1 },
  photo: { width: '100%', height: '100%' },
  // gap по шкале (было 10 — мимо неё). Блок теперь держит ТОЛЬКО действия: подпись к кадру уехала
  // к кадру, и группировать её с кнопками больше нечем.
  // Без `gap`: он одинаков для всех детей, а зазоры здесь разные — 20 после чипа и 8 между
  // кнопками. Каждый задан на своём элементе, поэтому и виден рядом с ним.
  bottom: { paddingHorizontal: space.gutter, alignItems: 'center' },
  cta: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    alignSelf: 'stretch',
    minHeight: 52,
    borderRadius: radius.btn,
    backgroundColor: color.white,
  },
  ctaText: { ...type.label, fontFamily: font.semibold, fontSize: 15, color: color.ink },
  ctaBusy: { opacity: 0.6 },
  // marginTop живёт ЗДЕСЬ, а не в блоке: этот стиль включается только когда выше есть главная
  // кнопка. Одинокая кнопка (образ собран вручную, сохранять нечего) отступа не получает.
  ctaQuiet: { backgroundColor: 'transparent', minHeight: 44, marginTop: space.sm },
  ctaQuietText: { color: color.white },
  pressed: { opacity: 0.75 },
});
