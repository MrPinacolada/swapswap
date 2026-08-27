import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import { Ionicons } from '@expo/vector-icons';

import { haptics } from '../../lib/haptics';
import { color, radius, space, type } from '../../theme';
import { Img } from '../ui/Img';

/** Кадры 677×1200 из публичного бакета. Слот держит РОВНО эту пропорцию: обрезка съела бы ступни
 *  у «так» и обрезанные ступни у «не так» — то есть ровно то, что каждая картинка и показывает. */
const EXAMPLE_RATIO = 677 / 1200;

/**
 * §3.3: как сфотографироваться для постоянной модели примерки.
 *
 * **Почему отдельная поверхность, а не строка-подсказка.** У разовой примерки подсказка одна
 * строкой — и этого хватало, потому что кадр одноразовый: не вышло, снял заново. Здесь снимок
 * ОДИН и живёт дальше: по нему человек будет видеть все свои образы, и неудачный кадр отравит
 * всю фичу, а не одну примерку.
 *
 * **Пара «так / не так» вместо списка требований.** Один взгляд заменяет пять пунктов, а пункты
 * в этом месте не читают: человек уже собрался фотографироваться и хочет закончить.
 *
 * **Две кнопки, и обе равноправные.** До этого во всём приложении путь был только через галерею,
 * но фотографии по такой инструкции (ровный фон, облегающее, в полный рост) там взяться неоткуда:
 * единственным реальным путём стало бы выйти в системную камеру и вернуться (гейт UX).
 *
 * Третьей кнопки «взять готовую фигуру» здесь больше нет (owner 2026-08-25). Она и не работала:
 * колбэк в `WardrobeScreen` был заглушкой `() => undefined`, так что кнопка обещала увести к
 * фигурам, а закрывала шторку и высаживала в гардероб. Возврат к фигурам теперь делает крестик,
 * и это честнее: инструкция стала шагом ВНУТРИ выбора, а не развилкой рядом с ним.
 *
 * ⚠️ Слова «точно» про посадку здесь нет и быть не должно НИ ПРИ КАКОМ качестве фото: примерка —
 * интерпретация, а не наложение (у двух прогонов одной вещи разная длина рукава). Обещание
 * точности стало бы ложью независимо от снимка.
 */

export interface ModelPhotoGuideProps {
  /** Пара «так / не так» из публичного бакета (`guide/`, §3.3). Ссылками, а не бандлом: сток
   *  инструкции должен меняться заливкой, без пересборки приложения (owner 2026-08-25).
   *  Отсутствуют — блок примеров просто не рисуется: старый бэк без `photo_guide` и незалитые
   *  картинки не имеют права уронить экран, ради которого человек сюда пришёл. */
  exampleGoodUri?: string;
  exampleBadUri?: string;
  /** Нижняя безопасная зона хоста. Без неё последняя кнопка ложится под индикатор домой: экран
   *  теперь помещается целиком, и прокрутка больше не спасает то, что уехало под край. */
  bottomInset?: number;
  onShoot: () => void;
  onPickFromGallery: () => void;
  busy?: boolean;
}

/** Одна строка вместо пяти. Пара «так / не так» показывает позу, кадр целиком, ровный фон и
 *  облегающую одежду: остальные пункты пересказывали картинку словами и уводили кнопки под
 *  нижний край экрана. Свет — единственное, чего кадр показать не может: окна за спиной нет ни
 *  на одном из двух примеров, значит про него надо сказать. */
const CHECKLIST = ['Свет пусть падает спереди, а не из окна за спиной'] as const;

export function ModelPhotoGuide({
  exampleGoodUri,
  exampleBadUri,
  bottomInset = 0,
  onShoot,
  onPickFromGallery,
  busy = false,
}: ModelPhotoGuideProps) {
  return (
    <ScrollView
      contentContainerStyle={[styles.wrap, { paddingBottom: bottomInset + space.md }]}
      showsVerticalScrollIndicator={false}
    >
      <Text style={styles.title}>Как сфотографироваться</Text>
      {/* Два факта, которые снимают главную тревогу этого момента: снимок ОДИН, и он не уходит
          никуда, кроме примерки. Про сохранение сказано прямо — без этого согласие не
          информированное, даже когда в документах всё верно (гейт legal). */}
      <Text style={styles.sub}>
        Снимок один, на нём и будешь примерять. Он хранится у нас, видишь его только ты, а
        заменить или вернуться к готовой фигуре можно когда угодно.
      </Text>

      {exampleGoodUri && exampleBadUri ? (
        <View style={styles.examples}>
          <View style={styles.example}>
            <Img
              uri={exampleGoodUri}
              style={styles.exampleImg}
              accessibilityLabel="Пример подходящего кадра: человек стоит прямо лицом к камере, виден целиком от макушки до стоп, фон простой, одежда облегающая"
            />
            <View style={styles.exampleTag}>
              <Ionicons name="checkmark" size={13} color={color.giveDeep} />
              <Text style={[styles.exampleText, styles.exampleGood]}>Вот так</Text>
            </View>
          </View>
          <View style={styles.example}>
            <Img
              uri={exampleBadUri}
              style={styles.exampleImg}
              accessibilityLabel="Пример неподходящего кадра: мешковатая одежда скрывает фигуру, ступни обрезаны, вокруг тёмная комната с вещами"
            />
            <View style={styles.exampleTag}>
              <Ionicons name="close" size={13} color={color.muted} />
              <Text style={styles.exampleText}>Так не сработает</Text>
            </View>
          </View>
        </View>
      ) : null}

      <View style={styles.list}>
        {CHECKLIST.map((line) => (
          <View key={line} style={styles.row}>
            <Ionicons name="ellipse" size={5} color={color.primarySoft} style={styles.bullet} />
            <Text style={styles.rowText}>{line}</Text>
          </View>
        ))}
      </View>

      <Pressable
        onPress={() => {
          haptics.tick();
          onShoot();
        }}
        disabled={busy}
        style={({ pressed }) => [styles.primary, pressed || busy ? styles.pressed : null]}
        accessibilityRole="button"
        accessibilityLabel="Сделать фото"
      >
        {/* Загрузка на бэк идёт секунды, и без спиннера обе кнопки просто «не нажимаются» —
            выглядит как зависание, а не как работа (баг 2026-08-27). */}
        {busy ? (
          <ActivityIndicator size="small" color="#ffffff" />
        ) : (
          <Ionicons name="camera-outline" size={18} color="#ffffff" />
        )}
        <Text style={styles.primaryText}>{busy ? 'Сохраняем…' : 'Сделать фото'}</Text>
      </Pressable>

      <Pressable
        onPress={() => {
          haptics.tick();
          onPickFromGallery();
        }}
        disabled={busy}
        style={({ pressed }) => [styles.secondary, pressed || busy ? styles.pressed : null]}
        accessibilityRole="button"
        accessibilityLabel="Выбрать из галереи"
      >
        <Text style={styles.secondaryText}>Выбрать из галереи</Text>
      </Pressable>

    </ScrollView>
  );
}

const styles = StyleSheet.create({
  wrap: { padding: space.gutter, gap: 14, paddingBottom: space.xl },
  title: { ...type.h2 },
  sub: { ...type.body, fontSize: 15, lineHeight: 21, color: color.muted },
  examples: { flexDirection: 'row', gap: 12 },
  example: { flex: 1, gap: 6 },
  // Заливка + волосяная граница, без тени: экран гардероба сознательно держит зону без левитации
  // (D-100), и примеры не имеют права выбиваться из этого языка.
  exampleImg: {
    width: '100%',
    aspectRatio: EXAMPLE_RATIO,
    borderRadius: radius.md,
    backgroundColor: color.surface,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
  },
  exampleTag: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  exampleText: { ...type.label, color: color.muted },
  exampleGood: { color: color.giveDeep },
  list: { gap: 8 },
  row: { flexDirection: 'row', alignItems: 'flex-start', gap: 8 },
  bullet: { marginTop: 7 },
  rowText: { ...type.body, fontSize: 15, lineHeight: 21, flex: 1 },
  primary: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    minHeight: 52,
    borderRadius: radius.btn,
    backgroundColor: color.btnBg,
    marginTop: 4,
  },
  primaryText: { ...type.label, fontSize: 15, color: '#ffffff' },
  secondary: {
    alignItems: 'center',
    justifyContent: 'center',
    minHeight: 48,
    borderRadius: radius.btn,
    borderWidth: 1,
    borderColor: color.line,
  },
  secondaryText: { ...type.label, fontSize: 15, color: color.ink },
  escape: { alignItems: 'center', paddingVertical: 6 },
  escapeText: { ...type.micro, color: color.primaryDeep },
  pressed: { opacity: 0.6 },
});
