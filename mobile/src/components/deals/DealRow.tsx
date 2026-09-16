import { Pressable, StyleSheet, Text, View } from 'react-native';

import {
  dealRole,
  dealStatusLabel,
  giverAgreedNudge,
  isTerminalDeal,
  requestCountdownLabel,
  roleChip,
  statusChip,
} from '../../lib/deal';
import { color, font, radius } from '../../theme';
import type { Deal } from '../../types/deal';
import { Img } from '../ui/Img';

/** A deal card in the «Сделки» segment / on the «Свопы» screen. For a pending request (B-16) the
 * giver sees «Хотят забрать» (tap → re-open accept-card), the receiver «Ждём ответа хозяйки» (no
 * chat yet → not navigable). Otherwise a status chip by the owner's table (favorites-2026-09-15
 * §4б); tap → the chat.
 *
 * Чипа «Твой ход» больше нет: он был один на два разных действия («отметь передачу» у отдающей и
 * «подтверди получение» у получательницы), и строка не говорила, какое именно. Теперь громкий чип
 * называет действие словами, а у отдающей в AGREED он появляется только через сутки после
 * принятия: первые сутки стороны договариваются, и торопить некуда. `isMyTurn` в lib/deal.ts
 * остаётся для других мест, здесь им не пользуемся. */
/** Тихая плашка для состояний ожидания: форма как у всех, вес — самый низкий в списке. */
const QUIET_CHIP = { bg: color.surfaceSunk, fg: color.muted };
/** Громкий чип «ход за тобой»: залитый primaryDeep с белым текстом (B-44). */
const LOUD_CHIP = { bg: color.primaryDeep, fg: color.onAccent };

function StatusChip({ palette, label }: { palette: { bg: string; fg: string }; label: string }) {
  return (
    <View style={[styles.statusChip, { backgroundColor: palette.bg }]}>
      <Text style={[styles.statusChipText, { color: palette.fg }]}>{label}</Text>
    </View>
  );
}

export function DealRow({
  deal,
  userId,
  showRole,
  onPress,
  onPressPhoto,
  onWithdraw,
}: {
  deal: Deal;
  userId: number | null;
  /** T1d (D-97): «Отменить заявку» на строке получателя в REQUESTED — отзыв без последствий.
   *  Подтверждение и вызов API — за экраном; строка только рисует кнопку, когда колбэк передан. */
  onWithdraw?: (deal: Deal) => void;
  /** Рисовать ли пилюлю «Отдаю»/«Забираю». Решает СПИСОК, а не строка: под заголовком секции
   *  «Отдаю» пилюля в каждой строке — повтор заголовка и лишняя обрезка названия. Нужна там, где
   *  заголовок роль не называет: «Завершённые» (обе роли вперемешку) и список без заголовков. */
  showRole: boolean;
  onPress: (deal: Deal) => void;
  // #3: tap the photo → item sheet (works regardless of `navigable`); the rest → chat/accept.
  onPressPhoto: (deal: Deal) => void;
}) {
  const requested = deal.status === 'REQUESTED';
  const role = dealRole(deal, userId);
  const giverRequested = requested && role === 'giver';
  // Отдающая в AGREED: первые сутки тихое «Договариваетесь», дальше «Отметь передачу» + давность.
  const agreedNudge =
    role === 'giver' && deal.status === 'AGREED' ? giverAgreedNudge(deal.accepted_at) : null;
  // Роль строки: до этого по «Джинсы · Твой ход» было не понять, отдать вещь или забрать —
  // giver/receiver не рендерились вообще (жалоба владельца 2026-08-03). Пилюля стоит ПЕРЕД
  // названием: слева она собирается в вертикальную колонку и читается одним взглядом на весь
  // список. Название ужимается (оно и так в одну строку, полное — в шторке вещи по тапу на фото).
  const pill = showRole && role ? roleChip(role) : null;
  // B-37: a finished deal (COMPLETED/CANCELLED) stays in the list, dimmed, with a colour chip;
  // still tappable → its read-only chat (the «receipt»).
  const terminal = isTerminalDeal(deal.status);
  // Статус в строке ВСЕГДА чип — форма у всех состояний одна, важность несёт цвет (owner
  // 2026-08-21). Раньше плашку получали только завершённые и спор, а «Договорились», «Ждём
  // получателя» и «Ждём ответа хозяина» шли простым серым текстом. Правило было «чип = событие,
  // текст = ожидание», но спор — тоже ожидание, и плашку ему выдали намеренно, чтобы не
  // потерялся. С таким исключением система снаружи читается как случайная.
  //
  // Тихая палитра живёт ЗДЕСЬ, а не в `statusChip`: ту же функцию читает шапка чата
  // (DealChatScreen), и правка там перекрасила бы заодно её.
  const chip = terminal || deal.status === 'DISPUTED' ? statusChip(deal.status, role) : QUIET_CHIP;
  // REQUESTED has no chat yet (opens at AGREED). Giver can tap to re-surface the accept-card;
  // the receiver's row is informational (just waiting).
  const navigable = !requested || giverRequested;
  return (
    <View style={styles.row}>
      {/* #3: тап по ФОТО → шторка вещи (как в избранном), всегда активен — даже на неактивной
          строке «Ждём ответа хозяйки» (посмотреть вещь безвредно). Своя press-подсветка. */}
      <Pressable
        onPress={() => onPressPhoto(deal)}
        accessibilityRole="button"
        accessibilityLabel="Посмотреть вещь"
        style={({ pressed }) => (pressed ? styles.pressed : null)}
      >
        {deal.item_photo_url ? (
          <Img
            uri={deal.item_photo_url}
            style={[styles.thumb, terminal && styles.dim]}
            recyclingKey={String(deal.id)}
          />
        ) : (
          <View style={[styles.thumb, styles.thumbEmpty, terminal && styles.dim]} />
        )}
        {/* D-110: непрочитанные ЧИСЛОМ — в отличие от точки на табе. Здесь число полезно: вернувшись
            через пару дней, человек по нему решает, в какую переписку зайти первой. Привычный по
            мессенджерам паттерн — счётчик у превью диалога. На завершённой сделке не рисуем: там
            чат уже «квитанция», звать в него нечего. */}
        {deal.unread_count > 0 && !terminal ? (
          <View style={styles.unread}>
            <Text style={styles.unreadText}>{deal.unread_count > 9 ? '9+' : deal.unread_count}</Text>
          </View>
        ) : null}
      </Pressable>
      {/* Остальная строка — как раньше: открывает чат / accept-card (или неактивна). */}
      <Pressable
        onPress={navigable ? () => onPress(deal) : undefined}
        disabled={!navigable}
        // T1d a11y: ненавигабельная строка НЕ схлопывается в один disabled-узел — иначе
        // VoiceOver/TalkBack не доберутся до вложенной кнопки «Отменить заявку» (ревью D-97).
        accessible={navigable}
        style={({ pressed }) => [styles.rest, pressed && navigable ? styles.pressed : null]}
      >
        <View style={styles.body}>
          <View style={styles.titleRow}>
            {/* Пилюля НЕ гаснет на завершённых: приглушение в этой строке носят содержимое
                (фото, название), а чипы держат полную силу — статус-чип рядом ведёт себя так же.
                Выцветший пилюля читался сбоем отрисовки, а её текст на 55% проваливал контраст. */}
            {pill ? (
              <View style={[styles.rolePill, { borderColor: pill.border }]}>
                <Text style={[styles.rolePillText, { color: pill.fg }]}>{pill.label}</Text>
              </View>
            ) : null}
            <Text style={[styles.title, terminal && styles.titleDim]} numberOfLines={1}>
              {deal.item_title ?? 'Вещь'}
            </Text>
          </View>
          {giverRequested ? (
            <View style={styles.requestedRow}>
              <StatusChip palette={LOUD_CHIP} label="Хотят забрать" />
              {deal.created_at ? (
                <Text style={styles.countdown}>{requestCountdownLabel(deal.created_at)}</Text>
              ) : null}
            </View>
          ) : agreedNudge != null ? (
            // Сутки прошли: отметка передачи живёт в чате, строка зовёт туда и говорит, сколько
            // сделка уже стоит (напоминания D-141).
            <View style={styles.requestedRow}>
              <StatusChip palette={LOUD_CHIP} label="Отметь передачу" />
              <Text style={styles.countdown} numberOfLines={1}>
                {agreedNudge}
              </Text>
            </View>
          ) : role === 'receiver' && deal.status === 'GIVER_CONFIRMED' ? (
            <StatusChip palette={LOUD_CHIP} label={dealStatusLabel(deal.status, role)} />
          ) : requested && role === 'receiver' && onWithdraw != null ? (
            // T1d: у получателя на ожидающей заявке — статус + тихая кнопка отзыва. Кнопка живёт
            // в НЕнавигабельной зоне строки (rest отключён на REQUESTED-receiver) — конфликта
            // жестов нет.
            <View style={styles.requestedRow}>
              <StatusChip palette={chip} label={dealStatusLabel(deal.status, role)} />
              <Pressable
                onPress={() => onWithdraw(deal)}
                hitSlop={8}
                accessibilityRole="button"
                accessibilityLabel="Отменить заявку"
                style={({ pressed }) => [styles.withdrawChip, pressed ? styles.pressed : null]}
              >
                <Text style={styles.withdrawText}>Отменить</Text>
              </Pressable>
            </View>
          ) : (
            // AGREED у обеих ролей в первые сутки, GIVER_CONFIRMED у отдающей, спор и завершённые:
            // подпись из таблицы, палитра тихая, кроме спора и терминальных.
            <StatusChip palette={chip} label={dealStatusLabel(deal.status, role)} />
          )}
        </View>
        {navigable ? <Text style={styles.chevron}>›</Text> : null}
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    backgroundColor: color.surface,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: color.line,
    padding: 12,
  },
  pressed: { opacity: 0.9 },
  // #3: the tappable «rest» zone (title + status + chevron) — fills the row beside the photo.
  rest: { flex: 1, flexDirection: 'row', alignItems: 'center', gap: 12 },
  thumb: { width: 52, height: 52, borderRadius: radius.sm, backgroundColor: color.surfaceSunk },
  thumbEmpty: { borderWidth: 1, borderColor: color.line },
  // Садится на угол превью, наполовину снаружи — как счётчик на аватарке в мессенджерах. Окантовка
  // полотном отделяет его и от фото, и от карточки строки.
  unread: {
    position: 'absolute',
    top: -5,
    right: -5,
    minWidth: 20,
    height: 20,
    borderRadius: 10,
    paddingHorizontal: 5,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: color.accent,
    borderWidth: 2,
    borderColor: color.surface,
  },
  unreadText: { fontFamily: font.semibold, fontSize: 11, color: color.ink },
  body: { flex: 1, gap: 5 },
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  // flexShrink (не flex) — короткое название хватается по тексту и не растягивает строку;
  // длинное ужимается под пилюлю и обрезается многоточием, а не выталкивает её за край.
  title: { fontFamily: font.semibold, fontSize: 16, color: color.ink, flexShrink: 1 },
  rolePill: { borderRadius: radius.pill, borderWidth: 1, paddingVertical: 1, paddingHorizontal: 8 },
  rolePillText: { fontFamily: font.semibold, fontSize: 12 },
  requestedRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  // T1d: тихая рамочная пилюля — действие второго плана, не конкурирует с громким чипом.
  withdrawChip: {
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: color.line,
    paddingVertical: 3,
    paddingHorizontal: 10,
  },
  withdrawText: { fontFamily: font.semibold, fontSize: 12, color: color.muted },
  // Отсчёт у «Хотят забрать» и давность у «Отметь передачу»: ужимается текст, не чип.
  countdown: { fontFamily: font.medium, fontSize: 12, color: color.muted, flexShrink: 1 },
  // B-37: terminal-deal treatment — dimmed thumb/title + a colour status chip (statusChip palette).
  dim: { opacity: 0.55 },
  titleDim: { color: color.muted },
  statusChip: { alignSelf: 'flex-start', borderRadius: radius.pill, paddingVertical: 3, paddingHorizontal: 10 },
  statusChipText: { fontFamily: font.semibold, fontSize: 12 },
  chevron: { fontFamily: font.regular, fontSize: 24, color: color.muted, marginLeft: 2 },
});
