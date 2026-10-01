import { Ionicons } from '@expo/vector-icons';
import {
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
} from 'react-native';

import { Img } from '../ui/Img';
import type { ChatReceipt } from '../../lib/deal';
import { color, font, radius } from '../../theme';
import type { ChatMessage } from '../../types/deal';

function time(iso: string): string {
  const d = new Date(iso);
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

/** Ширина фото-плитки. Сознательно уже текстового пузыря (82%): кадр в чате — это реплика,
 *  а не витрина, и во всю ширину он читается как «фото прислали на весь экран».
 *
 *  Считается от ширины экрана, а не фиксирована: при жёстких 232 кадр вылезал за пузырь на
 *  узких экранах и даже на обычных — рамка (1) и внутренние поля (4) съедают 10pt, которые
 *  фиксированная ширина не учитывала. `GUTTERS` = отступы ленты (16×2) + ряда (4×2) + поля и
 *  рамка пузыря (5×2) + запас, чтобы кадр не касался края. */
const TILE_MAX = 232;
const GUTTERS = 56;

function tileHeight(width: number, w: number | null, h: number | null): number {
  if (!w || !h) return width; // размеры не пришли — квадрат, лента не прыгнет
  const ratio = h / w;
  return Math.round(width * Math.min(Math.max(ratio, 0.62), 1.5)); // от панорамы до портрета
}

interface Props {
  msg: ChatMessage;
  mine: boolean;
  /** Кадр раскрыт. Первое входящее фото в сделке приходит свёрнутым — см. DealChatScreen. */
  revealed: boolean;
  /** Человек сам убрал этот кадр с глаз («Скрыть фото»). Локально, односторонне. */
  locallyHidden: boolean;
  onReveal: () => void;
  onUnhide: (msg: ChatMessage) => void;
  onOpen: (msg: ChatMessage) => void;
  onLongPress: (msg: ChatMessage) => void;
  onRetry: (msg: ChatMessage) => void;
  /** D-174: галка у своего сообщения; null — не рисуем (см. `chatReceipt`). */
  receipt?: ChatReceipt | null;
}

/** Галки прочтения (D-174, «как в Telegram»). Ionicons-глифы квадратные: одна и две галки
 *  занимают один и тот же бокс, поэтому время не сдвигается, когда галка становится двойной.
 *  Различие несёт ФОРМА, цвет только подкрепляет: muted и accentDeep почти равны по яркости
 *  (impeccable/ux-гейт), а поверх кадра обе белые. */
function ReceiptMark({ receipt, onPhoto }: { receipt: ChatReceipt; onPhoto?: boolean }) {
  const tint = onPhoto ? color.white : receipt === 'read' ? color.accentDeep : color.muted;
  return (
    <Ionicons
      name={receipt === 'read' ? 'checkmark-done' : 'checkmark'}
      size={RECEIPT_SIZE}
      color={tint}
    />
  );
}

function metaLabel(iso: string, receipt: ChatReceipt | null | undefined): string | undefined {
  if (!receipt) return undefined;
  return `${receipt === 'read' ? 'Прочитано' : 'Отправлено'}, ${time(iso)}`;
}

/** 14 при времени 11pt: меньше — галка слипается в пятно, больше — спорит с текстом. */
const RECEIPT_SIZE = 14;

/** One chat row. System messages (sender_id null) render as a centered muted chip, never a
 * user bubble (D-25). Own messages sit right (rose tint); the counterparty sits left.
 *
 * D-80 — фото. Кадр НИКОГДА не открывается на весь экран сам: в ленте он живёт плиткой, на
 * весь экран уходит только по явному тапу. Первое входящее фото в сделке к тому же приходит
 * свёрнутым: показываем один blurhash и не качаем сам файл, пока человек не решил его открыть.
 * Это сильнее, чем блюр поверх загруженной картинки, — до тапа настоящих пикселей на устройстве
 * просто нет.
 */
export function ChatBubble({
  msg,
  mine,
  revealed,
  locallyHidden,
  onReveal,
  onUnhide,
  onOpen,
  onLongPress,
  onRetry,
  receipt,
}: Props) {
  const { width: winWidth } = useWindowDimensions();
  if (msg.sender_id == null) {
    return (
      <View style={styles.systemRow}>
        <Text style={styles.system}>{msg.text}</Text>
      </View>
    );
  }

  const hasPhoto = msg.image_status !== 'none' || msg.pending != null;
  const tileW = Math.min(TILE_MAX, winWidth - GUTTERS);
  const h = tileHeight(tileW, msg.image_w, msg.image_h);

  return (
    <View style={[styles.row, mine ? styles.rowMine : styles.rowTheirs]}>
      <View
        style={[
          styles.bubble,
          mine ? styles.mine : styles.theirs,
          hasPhoto ? [styles.bubblePhoto, { width: tileW }] : null,
        ]}
      >
        {hasPhoto ? (
          <PhotoBody
            msg={msg}
            mine={mine}
            width={tileW}
            height={h}
            hasCaption={msg.text != null}
            revealed={revealed}
            locallyHidden={locallyHidden}
            onReveal={onReveal}
            onUnhide={onUnhide}
            onOpen={onOpen}
            onLongPress={onLongPress}
            onRetry={onRetry}
            receipt={receipt}
          />
        ) : null}

        {msg.text ? (
          <Text style={[styles.text, hasPhoto ? styles.caption : null]}>{msg.text}</Text>
        ) : null}

        {/* У кадра без подписи время садится ПОВЕРХ нижнего края на мягкой подложке: отдельная
            строка под фото добавила бы пустую полосу и сломала плотность ленты. */}
        {hasPhoto && !msg.text ? null : (
          <View
            style={[styles.meta, hasPhoto ? styles.metaPhoto : null]}
            accessible={receipt != null}
            accessibilityLabel={metaLabel(msg.created_at, receipt)}
          >
            <Text style={styles.time}>{time(msg.created_at)}</Text>
            {receipt ? <ReceiptMark receipt={receipt} /> : null}
          </View>
        )}
      </View>
    </View>
  );
}

function PhotoBody({
  msg,
  mine,
  width,
  height,
  hasCaption,
  revealed,
  locallyHidden,
  onReveal,
  onUnhide,
  onOpen,
  onLongPress,
  onRetry,
  receipt,
}: Props & { width: number; height: number; hasCaption: boolean }) {
  // Скругления кадру задаём ЯВНО, а не надеемся на overflow родителя: на iOS вложенный
  // overflow не докатывает радиус пузыря до дочерней плитки, и у сообщения с подписью углы
  // выходили квадратными (owner, 2026-08-01). Снизу кадр скруглён только когда подписи нет —
  // иначе он продолжается текстовым блоком.
  const corners = {
    borderTopLeftRadius: radius.lg,
    borderTopRightRadius: radius.lg,
    borderBottomLeftRadius: hasCaption ? 0 : mine ? radius.lg : 6,
    borderBottomRightRadius: hasCaption ? 0 : mine ? 6 : radius.lg,
  };
  // Оптимистичный пузырь: локальный файл виден мгновенно, до ответа сервера.
  if (msg.pending) {
    const failed = msg.pending.failed;
    return (
      <Pressable
        onPress={failed ? () => onRetry(msg) : undefined}
        // Долгое нажатие на неотправленном — убрать. Иначе неудавшийся кадр висит в ленте до
        // перезахода на экран, и с ним ничего нельзя сделать.
        onLongPress={failed ? () => onLongPress(msg) : undefined}
        style={[styles.tile, corners, { width, height }]}
        accessibilityRole={failed ? 'button' : 'image'}
        accessibilityLabel={failed ? 'Фото не отправилось, нажми чтобы повторить' : 'Отправляю фото'}
      >
        <Img uri={msg.pending.uri} style={styles.fill} />
        <View style={[styles.veil, failed ? styles.veilFailed : null]}>
          {failed ? (
            <>
              <Ionicons name="refresh" size={18} color={color.white} />
              <Text style={styles.veilText}>Не отправилось. Нажми, чтобы повторить.</Text>
            </>
          ) : (
            <>
              <ActivityIndicator color={color.white} />
              <Text style={styles.veilText}>Отправляю…</Text>
            </>
          )}
        </View>
      </Pressable>
    );
  }

  if (msg.image_status === 'removed') {
    return (
      <View style={[styles.plaque, corners, { width, height }]}>
        <Ionicons name="image-outline" size={20} color={color.muted} />
        <Text style={styles.plaqueText}>Изображение больше недоступно</Text>
      </View>
    );
  }

  if (msg.image_status === 'hidden') {
    return (
      <View style={[styles.plaque, corners, { width, height }]}>
        <Ionicons name="eye-off-outline" size={20} color={color.muted} />
        <Text style={styles.plaqueText}>Фото скрыто, пока модератор смотрит жалобу</Text>
      </View>
    );
  }

  // Убрано с глаз самим человеком. В отличие от свёрнутого состояния кадр НЕ возвращается одним
  // касанием: он спрятан осознанно, и «Показать» — это отдельное решение, а не случайный тап.
  if (locallyHidden) {
    return (
      <View style={[styles.plaque, corners, { width, height }]}>
        <Ionicons name="eye-off-outline" size={20} color={color.muted} />
        <Text style={styles.plaqueText}>Фото скрыто</Text>
        <Pressable onPress={() => onUnhide(msg)} hitSlop={10} accessibilityRole="button">
          <Text style={styles.plaqueAction}>Показать</Text>
        </Pressable>
      </View>
    );
  }

  // Свёрнутое состояние: рисуем ТОЛЬКО blurhash-заглушку, файл не качаем.
  if (!revealed && !mine) {
    return (
      <Pressable
        onPress={onReveal}
        onLongPress={() => onLongPress(msg)}
        style={[styles.tile, corners, { width, height }]}
        accessibilityRole="button"
        accessibilityLabel="Фото. Нажми, чтобы посмотреть"
      >
        <Img uri={null} blurhash={msg.image_blurhash} style={styles.fill} />
        <View style={styles.veil}>
          <Ionicons name="eye-outline" size={20} color={color.white} />
          <Text style={styles.veilText}>Нажми, чтобы посмотреть</Text>
        </View>
      </Pressable>
    );
  }

  return (
    <Pressable
      onPress={() => onOpen(msg)}
      onLongPress={() => onLongPress(msg)}
      style={[styles.tile, corners, { width, height }]}
      accessibilityRole="imagebutton"
      accessibilityLabel="Фото в чате. Нажми, чтобы открыть"
    >
      <Img
        uri={msg.image_url}
        blurhash={msg.image_blurhash}
        style={styles.fill}
        recyclingKey={`chat-${msg.id}`}
      />
      {/* Время на самом кадре — только когда подписи нет (иначе оно уже стоит под текстом). */}
      {msg.text ? null : (
        <View
          style={styles.stamp}
          accessible={receipt != null}
          accessibilityLabel={metaLabel(msg.created_at, receipt)}
        >
          <Text style={styles.stampText}>{time(msg.created_at)}</Text>
          {receipt ? <ReceiptMark receipt={receipt} onPhoto /> : null}
        </View>
      )}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  row: { width: '100%', marginVertical: 3, paddingHorizontal: 4 },
  rowMine: { alignItems: 'flex-end' },
  rowTheirs: { alignItems: 'flex-start' },
  bubble: { maxWidth: '82%', borderRadius: radius.lg, paddingVertical: 9, paddingHorizontal: 13 },
  // У фото-пузыря поля съезжают на сам кадр: рамка вокруг картинки читается как «фото в рамке».
  // Кадр стоит ВСТЫК к пузырю, без внутренней рамки. С рамкой подпись оказывалась отбита от
  // края на 13, а фото — на 4, и левые края не сходились (owner, 2026-08-01). Заодно исчезает
  // «фото в рамочке»: скругление даёт сам пузырь, поэтому overflow.
  // Пузырь с фото РОВНО по ширине кадра. Без этого он растягивался по длине подписи (базовый
  // maxWidth 82%), а плитка оставалась своей ширины — справа от фото зияла полоса фона
  // (owner, 2026-08-01). Теперь подпись переносится по ширине кадра, как в любом мессенджере.
  //
  // Зануляем именно paddingVertical/Horizontal, а не общий padding: в RN это РАЗНЫЕ свойства,
  // и `padding: 0` из более позднего стиля не перебивает `paddingHorizontal` из более раннего.
  // Рамку тоже снимаем: у кадра встык она лишняя, а с ней ширина уехала бы на 2pt (в RN
  // width — это border-box, и плитка снова вылезла бы за пузырь).
  bubblePhoto: {
    paddingVertical: 0,
    paddingHorizontal: 0,
    overflow: 'hidden',
    borderWidth: 0,
  },
  mine: { backgroundColor: color.accentTint, borderBottomRightRadius: 6 },
  theirs: {
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    borderBottomLeftRadius: 6,
  },
  text: { fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.ink },
  caption: { paddingHorizontal: 13, paddingTop: 9 },
  // Время и галка — одна строка справа снизу (D-174). Отступы прежние, их держала строка времени.
  meta: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 3,
    alignSelf: 'flex-end',
    marginTop: 2,
    paddingRight: 5,
  },
  // У фото-пузыря своих полей нет, поэтому время отбивается само — иначе липнет к углу кадра.
  metaPhoto: { paddingRight: 13, paddingBottom: 9, marginTop: 1 },
  time: { fontFamily: font.regular, fontSize: 11, color: color.muted },
  tile: { overflow: 'hidden', backgroundColor: color.surfaceSunk },
  fill: { width: '100%', height: '100%' },
  // Подложка поверх кадра — для «отправляю», «не отправилось» и свёрнутого состояния. Тёмная,
  // чтобы белый текст читался поверх любой картинки (на светлой плитке серый провалился бы).
  // Цвета собраны из токенов через альфа-суффикс (#RRGGBBAA), а не набраны литералами: правка
  // ink/danger в теме должна доезжать и сюда.
  veil: {
    position: 'absolute',
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    paddingHorizontal: 16,
    backgroundColor: `${color.ink}70`, // 44%
  },
  veilFailed: { backgroundColor: `${color.danger}9E` }, // 62%
  veilText: {
    fontFamily: font.medium,
    fontSize: 13,
    lineHeight: 18,
    color: color.white,
    textAlign: 'center',
  },
  // Плашка вместо кадра (скрыт / удалён): та же геометрия, чтобы лента не прыгала.
  plaque: {
    backgroundColor: color.surfaceSunk,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 7,
    paddingHorizontal: 18,
  },
  plaqueText: {
    fontFamily: font.medium,
    fontSize: 13,
    lineHeight: 18,
    color: color.muted,
    textAlign: 'center',
  },
  plaqueAction: { fontFamily: font.semibold, fontSize: 14, color: color.accentDeep, marginTop: 2 },
  stamp: {
    position: 'absolute',
    right: 6,
    bottom: 6,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 3,
    borderRadius: radius.pill,
    paddingHorizontal: 8,
    paddingVertical: 3,
    backgroundColor: `${color.ink}80`, // 50%
  },
  stampText: { fontFamily: font.medium, fontSize: 11, color: color.white },
  systemRow: { alignItems: 'center', marginVertical: 8, paddingHorizontal: 24 },
  system: {
    fontFamily: font.medium,
    fontSize: 13,
    lineHeight: 18,
    color: color.muted,
    textAlign: 'center',
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.pill,
    paddingVertical: 7,
    paddingHorizontal: 14,
    overflow: 'hidden',
  },
});
