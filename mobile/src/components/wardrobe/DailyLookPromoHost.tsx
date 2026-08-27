import { Ionicons } from '@expo/vector-icons';
import { Image as ExpoImage } from 'expo-image';
import { StatusBar } from 'expo-status-bar';
import { useEffect, useState } from 'react';
import { AccessibilityInfo, Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, {
  Easing,
  ReduceMotion,
  useAnimatedStyle,
  useSharedValue,
  withDelay,
  withTiming,
} from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { haptics } from '../../lib/haptics';
import { track } from '../../lib/telemetry';
import { BUCKET_LABEL } from '../../lib/wardrobe';
import type { WardrobeBucket } from '../../lib/wardrobe';
import { navigationRef } from '../../navigation/ref';
import { useDailyLookPromo } from '../../store/dailyLookPromo';
import { color, dur, easeOut, font, radius, shadow, space } from '../../theme';

const CROQUIS = require('../../assets/mannequin.png');

/**
 * D-125: полноэкранный анонс «образ дня» тем, у кого в гардеробе ноль вещей.
 *
 * ПЯТЫЙ СОСЕД ЦЕРЕМОНИИ, а не её вид. Технику делим с `SignatureMomentHost` и остальными: RN
 * `<Modal>` поверх табов, safe-area, reduce-motion, показ только на переднем плане. Грамматику
 * праздника не делим ни в чём: человек ничего не совершил, мы сами постучались. Отсюда
 * `haptics.arrive()` вместо `moment()` (тот закреплён за двумя социальными пиками воронки,
 * см. `lib/haptics.ts`), никакого Lottie со всплеском, никаких восклицаний в тексте.
 *
 * ───────────────────────────────────────────────────────────────────────────────────────────
 * ГЛАВНАЯ ТРУДНОСТЬ И ЧТО С НЕЙ СДЕЛАНО.
 *
 * Владелец просил красивый экран. А показать нечего: у адресата ноль вещей, и вся красота
 * соседнего `DailyLookHost` держится ровно на том, что там ЕГО собственный комплект на фигуре.
 * Ux-гейт отдельно и справедливо запретил сток-фигуру в чужой одежде: человеку с пустым шкафом
 * это читается рекламой чужой жизни, а не приглашением.
 *
 * Что показываем вместо этого: ЛЕКАЛО С ВЫНОСКАМИ. Контурный croquis (`mannequin.png`, D-119 —
 * тот же рисунок, который лежит под настоящими вещами в `LookStage`, так что позже человек узнает
 * свою сцену), и три подписи на нём: верх, низ, обувь. Ни одной вещи на экране нет вовсе, ни
 * своей, ни чужой, и врать поэтому нечем. Это чертёж того, из чего складывается образ, а не
 * картинка чужого образа.
 *
 * ПОЧЕМУ НЕ ПУСТЫЕ СЛОТЫ, которые предлагал гейт. Обе редакции были собраны и отрисованы:
 * пунктирные прямоугольники на местах вещей (и с заливкой, и без) превращают карточку в анкету с
 * тремя полями, а фигура под ними тонет. Слово «заглушка» возникает само. Выноски же — родной
 * язык ателье (лекало с подписями), фигура остаётся главной, и экран читается рисунком, а не
 * недоделанным макетом. Раздел в приложении так и называется — «Ателье».
 *
 * ТОЧКИ ВЫНОСОК — ПРОСТЫЕ ТОЧКИ, а не «плюсы в кружке». Плюс сюда напрашивается («добавь сюда»),
 * но кружок с плюсом на мобильном читается кнопкой, а на плите ничего не нажимается. Три ложных
 * аффорданса ради намёка — плохая сделка, тем более что настоящая кнопка на экране одна и стоит
 * там, где её ищут.
 *
 * ЧИСЛА НЕ ОБЕЩАЕМ. Порог разнообразия на практике это три-четыре вещи, и точное число зависит от
 * того, как они лягут по группам. Счётчик, который потом не сойдётся, убивает доверие быстрее
 * пустого экрана. Зато три ПОДПИСАННЫЕ выноски говорят без цифры то, чего словами не сказать:
 * нужны РАЗНЫЕ вещи, а не три футболки. Слова взяты из `BUCKET_LABEL`, то есть ровно те, которые
 * человек встретит в пикере добавления через один тап.
 * ───────────────────────────────────────────────────────────────────────────────────────────
 *
 * КНОПКА — «ПОПРОБОВАТЬ», И ВЕДЁТ ОНА В ГАРДЕРОБ (решение владельца 27.08). Первая редакция
 * обещала «Добавить вещь» и пыталась открыть шторку добавления сразу, через флаг-намерение: тап,
 * потерянный на промежуточном экране, стоит столько же, сколько не показанный анонс. Не сработало
 * — эффект, поднимавший шторку, синхронно гасил собственный кадр, и человек оказывался просто на
 * пустом табе. Владелец выбрал не чинить, а сменить обещание, и это чище починки: «попробовать»
 * обещает привести туда, где живёт фича, а не открыть конкретную форму, — значит промежуточного
 * экрана нет вовсе, и весь механизм с внешним намерением оказался не нужен и удалён.
 *
 * Числитель к серверному `daily_look_promo_shown` из-за этого едет своим событием
 * (`client:tap` c `daily_look_promo_add`), а не через `wardrobe_add_open` шторки: общий
 * `wardrobe_add_open` шлёт ЛЮБОЙ вход в добавление вещи, и нажатие анонса в нём растворялось бы
 * (D-125, поправка 27.08).
 *
 * Кто и когда его видит — решают сервер (`daily_look_promo_due`) и `store/dailyLookPromo.ts`
 * (момент). Здесь только показ — и отметка о нём, см. эффект в `PromoBody`.
 */
export function DailyLookPromoHost() {
  const visible = useDailyLookPromo((s) => s.visible);
  const dismiss = useDailyLookPromo((s) => s.dismiss);
  if (!visible) return null;
  // Тело монтируется вместе с модалкой — так вход проигрывается с нуля без сброса состояния в
  // эффекте (тот же приём, что у `DailyLookHost`).
  return (
    <Modal visible animationType="fade" transparent statusBarTranslucent onRequestClose={dismiss}>
      <PromoBody onClose={dismiss} />
    </Modal>
  );
}

const T = { duration: dur.d2, easing: Easing.bezier(...easeOut), reduceMotion: ReduceMotion.System };

/** Порядок и задержки входа. Плита ложится первой, выноски приходят сверху вниз, подпись и кнопка
 *  замыкают. Это не украшение: сверху вниз читается и сама фигура, и порядок, в котором одеваются,
 *  так что движение проговаривает механику раньше, чем человек дочитает заголовок. */
const D_PLATE = 60;
const D_LABEL = 560;

interface Callout {
  bucket: WardrobeBucket;
  /** Высота точки в долях плиты. Лекало занимает 4…96% её высоты, так что 25% приходится на линию
   *  груди, 55% на середину бедра, 90% на ступни. */
  top: `${number}%`;
  /** Горизонт точки в долях плиты (лекало сдвинуто влево, см. `croquis`). */
  left: `${number}%`;
  delay: number;
}

const CALLOUTS: readonly Callout[] = [
  { bucket: 'TOPS', top: '25%', left: '44%', delay: 240 },
  { bucket: 'BOTTOMS', top: '55%', left: '43%', delay: 340 },
  // Точка на ПРАВОЙ ступне, а не между ног: у croquis ноги перекрещены и ступни разведены, так что
  // выноска из середины тянулась бы поверх второй ступни.
  { bucket: 'FOOTWEAR', top: '90%', left: '50%', delay: 440 },
];

function PromoBody({ onClose }: { onClose: () => void }) {
  const insets = useSafeAreaInsets();
  const shown = useDailyLookPromo((s) => s.shown);
  const [reduceMotion, setReduceMotion] = useState(false);
  const plate = useSharedValue(0);
  const label = useSharedValue(0);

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
    // Отметка «показали» уходит ОТСЮДА, из эффекта уже смонтированного тела, а не из решения
    // показать. Разница не косметическая: показ разовый на всю жизнь аккаунта и отмечается на
    // сервере, так что отметка, поставленная до кадра, сжигает единственную возможность — если до
    // кадра дело не дошло, второго раза не будет. Тот же порядок и по той же причине у соседнего
    // `DailyLookHost` (D-120).
    shown();
    haptics.arrive(); // ambient «пришло», НЕ `moment()` — тот закреплён за двумя пиками воронки
    plate.value = withDelay(D_PLATE, withTiming(1, T));
    label.value = withDelay(D_LABEL, withTiming(1, T));
  }, [shown, plate, label]);

  const plateStyle = useAnimatedStyle(() => ({
    opacity: plate.value,
    // Плита не выезжает, а ЛОЖИТСЯ: приподнимается и оседает в масштабе. Тот же жест, что у кадра
    // в `DailyLookHost` — экран должен узнаваться как то же самое место.
    transform: reduceMotion
      ? []
      : [{ translateY: (1 - plate.value) * 20 }, { scale: 0.95 + plate.value * 0.05 }],
  }));

  const labelStyle = useAnimatedStyle(() => ({
    opacity: label.value,
    transform: reduceMotion ? [] : [{ translateY: (1 - label.value) * 10 }],
  }));

  // Свет сцены. Диск, а не градиент: зависимостей на градиенты и блюр в проекте нет, и все
  // соседние моменты решают ту же задачу тем же способом. Прозрачность держим в анимированном
  // стиле — статическая из StyleSheet была бы перекрыта им и молча стала бы единицей.
  const glowStyle = useAnimatedStyle(() => ({ opacity: plate.value * 0.13 }));

  const onTry = () => {
    haptics.tick();
    // Своё событие, отличимое от общего `wardrobe_add_open`: только по нему собирается числитель
    // к серверному `daily_look_promo_shown` (в агрегате, без `user_id` — политика ПД, D-125).
    track('client:tap', { target: 'daily_look_promo_add' });
    onClose(); // модалка уходит первой, иначе переход таба поедет под ней
    if (navigationRef.isReady()) navigationRef.navigate('Tabs', { screen: 'Wardrobe' });
  };

  return (
    <View style={styles.root} accessibilityViewIsModal>
      {/* Тёмная сцена требует светлых часов и батареи. Компонент стековый — на закрытии модалки
          стиль вернётся сам. */}
      <StatusBar style="light" />

      <View style={[styles.topBar, { paddingTop: insets.top + space.xs }]}>
        <Pressable
          onPress={onClose}
          style={styles.iconBtn}
          hitSlop={8}
          accessibilityRole="button"
          accessibilityLabel="Закрыть"
        >
          <Ionicons name="close" size={24} color={color.onDeep} />
        </Pressable>
      </View>

      <View style={styles.stage}>
        <Animated.View style={[styles.glow, glowStyle]} pointerEvents="none" />
        <Animated.View
          style={[styles.plate, plateStyle]}
          accessible
          // Формулировка начинается с того, ЧТО это: озвучка идёт в порядке экрана, то есть плита
          // читается раньше заголовка, и «фигура с подписями» без контекста звучала бы загадкой.
          accessibilityLabel="Рисунок фигуры: из чего складывается образ. Верх, низ и обувь"
        >
          <ExpoImage
            source={CROQUIS}
            style={styles.croquis}
            contentFit="contain"
            tintColor={color.primary}
          />
          {CALLOUTS.map((c) => (
            <CalloutRow key={c.bucket} spec={c} reduceMotion={reduceMotion} />
          ))}
        </Animated.View>
      </View>

      <Animated.View style={[styles.copy, labelStyle]}>
        <Text style={styles.title} maxFontSizeMultiplier={1.2}>
          Покажем, что надеть сегодня
        </Text>
        {/* Две отдельные строки, а не одна с переносом по месту: первая объясняет механику, вторая
            снимает главный барьер. Он не в незнании, а в труде — самый дешёвый контекстный призыв
            в ленте гардероба даёт около восьми процентов, и делать вид, что дело было в
            неосведомлённости, этот экран не имеет права (довод обоих гейтов). */}
        <Text style={[styles.sub, styles.subFirst]} maxFontSizeMultiplier={1.3}>
          Добавь в гардероб несколько вещей, и мы соберём из них образ.
        </Text>
        <Text style={styles.sub} maxFontSizeMultiplier={1.3}>
          Начни с тех, что носишь чаще всего.
        </Text>
      </Animated.View>

      <Animated.View
        style={[styles.actions, { paddingBottom: Math.max(insets.bottom, space.md) }, labelStyle]}
      >
        {/* Белая пилюля на тёмном — приём всей семьи полноэкранных моментов. Графитовая кнопка
            проекта растворилась бы в фоне сцены, бренд-роза увела бы экран в семантику «беру». */}
        <Pressable
          onPress={onTry}
          style={({ pressed }) => [styles.cta, pressed ? styles.ctaPressed : null]}
          accessibilityRole="button"
          // Метка = ровно то, что написано на кнопке: голосовое управление ищет её по надписи.
          // Всё остальное — в подсказку.
          accessibilityLabel="Попробовать"
          accessibilityHint="Откроет гардероб"
        >
          <Text style={styles.ctaText} maxFontSizeMultiplier={1.2}>
            Попробовать
          </Text>
        </Pressable>
      </Animated.View>
    </View>
  );
}

/** Точка на фигуре, волосок до колонки подписей, подпись. Колонку держит фиксированная ширина
 *  последнего блока: без неё подписи разной длины начинались бы каждая со своего места, и три
 *  выноски читались бы тремя случайностями вместо ряда. */
function CalloutRow({ spec, reduceMotion }: { spec: Callout; reduceMotion: boolean }) {
  const v = useSharedValue(0);
  useEffect(() => {
    v.value = withDelay(spec.delay, withTiming(1, T));
  }, [v, spec.delay]);
  const style = useAnimatedStyle(() => ({
    opacity: v.value,
    // Подпись подъезжает к своему месту слева: короткий сдвиг читается как «выноска дотянулась».
    transform: reduceMotion ? [] : [{ translateX: (1 - v.value) * -8 }],
  }));
  return (
    <Animated.View
      pointerEvents="none"
      style={[styles.callout, { top: spec.top, left: spec.left }, style]}
    >
      <View style={styles.dot} />
      <View style={styles.leader} />
      <View style={styles.calloutLabelBox}>
        <Text style={styles.calloutLabel} numberOfLines={1} maxFontSizeMultiplier={1.2}>
          {BUCKET_LABEL[spec.bucket]}
        </Text>
      </View>
    </Animated.View>
  );
}

const GLOW = 720;
/** Пропорция сцены образа — ровно `LookStage.COMPACT_BASE`. Пустая сцена обязана быть той же
 *  формы, что полная, иначе узнавания не случится. Пропорцию кадра примерки (768×1376) сюда брать
 *  нельзя: тот кадр бывает не у всех и не всегда, а обещать надо то, что точно придёт. */
const FRAME_RATIO = 226 / 284;

const styles = StyleSheet.create({
  // Сцена, а не бумага: графит — единственный тёмный в палитре без семантики (роза занята «беру»,
  // зелёный «отдаю»). Тот же выбор и по тем же причинам, что у `DailyLookHost`.
  root: { flex: 1, backgroundColor: color.btnBg },
  topBar: { flexDirection: 'row', justifyContent: 'flex-end', paddingHorizontal: space.sm },
  iconBtn: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  stage: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingTop: space.xs },
  glow: {
    position: 'absolute',
    top: '50%',
    left: '50%',
    width: GLOW,
    height: GLOW,
    marginTop: -GLOW / 2,
    marginLeft: -GLOW / 2,
    borderRadius: GLOW / 2,
    backgroundColor: color.primarySoft,
  },
  plate: {
    flex: 1,
    aspectRatio: FRAME_RATIO,
    maxWidth: '84%',
    borderRadius: radius.lg,
    backgroundColor: color.surface,
    ...shadow.float,
  },
  // Те же 92% высоты и `contain`, что у лекала в `LookStage`. Правые 12% плиты отданы колонке
  // подписей, поэтому фигура центрируется в оставшемся куске и оказывается левее середины —
  // отрицательные проценты для сдвига не нужны, а композиция уравновешивается сама.
  croquis: { position: 'absolute', top: '4%', left: 0, right: '12%', height: '92%', opacity: 0.82 },
  callout: { position: 'absolute', right: '6%', flexDirection: 'row', alignItems: 'center' },
  // Точка помечает МЕСТО, то есть несёт смысл: отсюда брендовая роза (5,2:1 на плите), а не
  // светлый `primarySoft`, которым нарисован волосок.
  dot: { width: 7, height: 7, borderRadius: 4, backgroundColor: color.primary },
  leader: { flex: 1, height: StyleSheet.hairlineWidth * 2, backgroundColor: color.primarySoft },
  calloutLabelBox: { width: 58, paddingLeft: 8 },
  calloutLabel: { fontFamily: font.semibold, fontSize: 13, lineHeight: 16, color: color.muted },
  copy: { alignItems: 'center', paddingHorizontal: space.gutter, paddingTop: space.md, gap: 8 },
  title: {
    fontFamily: font.display,
    fontSize: 26,
    lineHeight: 32,
    letterSpacing: -0.8,
    color: color.onDeep,
    textAlign: 'center',
  },
  sub: {
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 21,
    color: color.onDeepMuted,
    textAlign: 'center',
    maxWidth: 320,
  },
  // Две подписи читаются как один абзац, а не как два блока (тот же приём, что в `ItemSentHost`):
  // gap отвечает за отбивку от заголовка, а внутри абзаца его надо забрать обратно.
  subFirst: { marginBottom: -5 },
  actions: { paddingHorizontal: space.gutter, paddingTop: space.lg },
  cta: {
    minHeight: 56,
    borderRadius: radius.pill,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: color.white,
    ...shadow.card,
  },
  ctaPressed: { backgroundColor: color.onDeep },
  ctaText: { fontFamily: font.bold, fontSize: 16, color: color.btnBg },
});
