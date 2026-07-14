import { Ionicons } from '@expo/vector-icons';
import { useState } from 'react';
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native';

import { revealLead, statusChip } from '../../lib/itemText';
import { color, font, radius, shadow } from '../../theme';
import type { HandoffChoice, Item } from '../../types/item';
import { Button } from '../ui/Button';
import { Chip } from '../ui/Chip';
import { Img } from '../ui/Img';

interface Props {
  item: Item;
  busy?: boolean; // B-53: per-card busy while a resubmit/clarify request is in flight
  onResubmit: (item: Item) => void;
  onClarify: (item: Item, label: string) => void;
  onDelete: (item: Item) => void;
  onOpenDeals: () => void;
  // D-51 §6 off-ramp: owner's reply to the charity/keep/remove offer on an unclaimed item.
  onHandoff: (item: Item, choice: HandoffChoice) => void;
  // D-44 category-mismatch recovery (select-then-commit: pick in the picker, then the CTA sends).
  onOpenCategoryPicker?: (item: Item) => void;
  onCommitCategory?: (item: Item) => void;
  pickedCategoryName?: string | null; // parent's pending pick for this item
  suggestedGroupName?: string | null; // RU label of the moderator-detected group
  // PR-3: RU name of the moderator-suggested ATOMIC («Шорты») — enables one-tap accept: the row
  // pre-fills with it and the CTA commits it without opening the picker.
  suggestedCategoryName?: string | null;
}

/**
 * B-39 (Phase 1): the card is no longer a dead end. A «•••» → delete (with confirm in the parent)
 * on any non-deal status; a prominent «Исправить и отправить снова» on REJECTED (soft nudge on
 * NEEDS_REVIEW) that re-photographs via the existing resubmit; a «смотреть в «Сделках»» link for
 * items already in a deal (no destructive action here — the deal-cancel flow owns that).
 *
 * B-53: AMBIGUOUS_MULTIPLE reject gets its own recovery — «какую вещь отдаёшь?» tap-chips
 * (select-then-commit: a resubmit attempt is non-refundable, so no instant-send on tap) + a
 * «Другая вещь…» inline input fallback; photos stay untouched. Re-shoot remains a ghost link.
 */
// PR-4 (§4.7): пер-тегные НЕ-обвиняющие подсказки съёмки для PHOTO_UNCLEAR. Ключи зеркалят
// backend PHOTO_ISSUES (whitelist сервера) — неизвестный тег просто не рендерится.
const PHOTO_ISSUE_HINTS: Record<string, string> = {
  too_dark: 'Темновато — попробуй ближе к окну',
  blurry: 'Кадр смазан — держи телефон ровнее',
  item_cropped: 'Вещь обрезана краем кадра — отойди чуть дальше',
  item_too_small: 'Вещь слишком мелкая в кадре — подойди ближе',
  cluttered: 'Вещь теряется среди других предметов — положи её отдельно',
  glare: 'Засветка скрывает вещь — измени угол съёмки',
  obstructed: 'Вещь заслонена — убери лишнее из кадра',
  item_not_visible: 'Вещь не разглядеть ни на одном кадре — сними её целиком',
};

export function MyItemCard({
  item,
  busy,
  onResubmit,
  onClarify,
  onDelete,
  onOpenDeals,
  onHandoff,
  onOpenCategoryPicker,
  onCommitCategory,
  pickedCategoryName,
  suggestedGroupName,
  suggestedCategoryName,
}: Props) {
  const chip = statusChip(item.status);
  const dimmed = item.status === 'HANDED_OVER';
  const showReveal = item.status === 'ACTIVE' && item.condition && item.price_points != null;
  const inDeal = item.status === 'PENDING_ACCEPTANCE' || item.status === 'RESERVED';
  const manageable =
    item.status === 'PENDING' ||
    item.status === 'ACTIVE' ||
    item.status === 'NEEDS_REVIEW' ||
    item.status === 'REJECTED';

  // B-53 clarify state (select-then-commit — the CTA commits, a chip tap only selects).
  const [selected, setSelected] = useState<string | null>(null);
  const [manualOpen, setManualOpen] = useState(false);
  const [manualText, setManualText] = useState('');
  const ambiguous =
    item.status === 'REJECTED' && item.rejected_reason_code === 'ambiguous_multiple';
  // D-44: category-mismatch recovery — pick a new category (select-then-commit), photos untouched.
  const mismatch =
    item.status === 'REJECTED' && item.rejected_reason_code === 'category_mismatch';
  // PR-2: текст объявления подтвердил ЗАЯВЛЕННУЮ категорию → проблема в фото, копия фото-first.
  const textBacksDeclared = mismatch && item.mismatch_kind === 'zero_match_text_backs_declared';
  // PR-4 (§4.7): PHOTO_UNCLEAR — пер-тегные подсказки + primary «Пересними фото».
  const photoUnclear =
    item.status === 'REJECTED' && item.rejected_reason_code === 'photo_unclear';
  const photoHints = photoUnclear
    ? item.photo_issues.map((t) => PHOTO_ISSUE_HINTS[t]).filter((h): h is string => !!h)
    : [];
  const chips = ambiguous ? item.clarify_options.slice(0, 3) : [];
  const outOfAttempts = (item.resubmits_left ?? 1) <= 0;
  const clarifyValue = manualOpen ? manualText.trim() : selected;

  return (
    <View style={[styles.card, dimmed ? styles.dimmed : null]}>
      <View style={styles.head}>
        {item.photos[0] ? (
          <Img uri={item.photos[0]} style={styles.thumb} recyclingKey={String(item.id)} />
        ) : (
          <View style={[styles.thumb, styles.thumbEmpty]} />
        )}
        <View style={styles.headText}>
          <Text style={styles.title} numberOfLines={2}>
            {item.title}
          </Text>
          <Chip label={chip.label} bg={chip.bg} fg={chip.fg} />
        </View>
        {manageable ? (
          <Pressable
            onPress={() => onDelete(item)}
            hitSlop={10}
            accessibilityRole="button"
            accessibilityLabel="Удалить вещь"
            style={styles.kebab}
          >
            <Ionicons name="ellipsis-horizontal" size={20} color={color.muted} />
          </Pressable>
        ) : null}
      </View>

      {showReveal && item.condition ? (
        <View style={styles.reveal}>
          <Text style={styles.revealPlus}>+{item.price_points}</Text>
          <Text style={styles.revealCopy}>{revealLead[item.condition]}</Text>
        </View>
      ) : null}

      {/* D-51 §6 off-ramp: gentle offer on an unclaimed item. Three EQUAL-weight options (ux-gate),
          offer/reversible framing, no charity named yet (legal). Owner still owns it — nothing has
          happened. Only an explicit tap acts; the worker never removes anything itself. */}
      {item.status === 'ACTIVE' && item.needs_handoff ? (
        <View style={styles.handoff}>
          <Text style={styles.handoffTitle}>
            Этой вещи пока не встретился свой человек рядом
          </Text>
          <Text style={styles.reassure}>Но она ещё может кому-то пригодиться. Как поступим?</Text>
          <Pressable
            style={styles.handoffOption}
            onPress={() => onHandoff(item, 'charity')}
            disabled={busy}
            accessibilityRole="button"
          >
            <Text style={styles.handoffOptionText}>Передать в благотворительность</Text>
          </Pressable>
          <Pressable
            style={styles.handoffOption}
            onPress={() => onHandoff(item, 'keep')}
            disabled={busy}
            accessibilityRole="button"
          >
            <Text style={styles.handoffOptionText}>Оставить ещё</Text>
          </Pressable>
          <Pressable
            style={styles.handoffOption}
            onPress={() => onHandoff(item, 'remove')}
            disabled={busy}
            accessibilityRole="button"
          >
            <Text style={styles.handoffOptionRemove}>Убрать</Text>
          </Pressable>
        </View>
      ) : null}

      {item.status === 'PENDING' ? (
        <Text style={styles.pending}>Проверяем фото, обычно меньше минуты.</Text>
      ) : null}

      {item.status === 'NEEDS_REVIEW' ? (
        <Text style={styles.pending}>Модератор смотрит вещь. Обычно в течение дня.</Text>
      ) : null}

      {item.status === 'REJECTED' && item.rejected_reason ? (
        <View style={styles.rejected}>
          <Text style={styles.reason}>{item.rejected_reason}</Text>
        </View>
      ) : null}

      {/* D-44: category-mismatch recovery — pick a new category, photos stay as they are. */}
      {mismatch && !outOfAttempts ? (
        <View style={styles.clarify}>
          <Text style={styles.clarifyLabel}>На что поменять?</Text>
          {/* PR-3: атомик точнее группы — «Похоже, это Шорты» + предзаполненная строка = one-tap.
              PR-2: text_backs_declared → фото-first (категория, похоже, верная — дело в кадре). */}
          {textBacksDeclared ? (
            <Text style={styles.reassure}>
              Судя по описанию, категория верная — но на фото вещь не разглядеть. Лучше пересними
              её крупнее.
            </Text>
          ) : suggestedCategoryName ? (
            <Text style={styles.reassure}>Похоже, это «{suggestedCategoryName}».</Text>
          ) : suggestedGroupName ? (
            <Text style={styles.reassure}>Скорее всего это раздел «{suggestedGroupName}».</Text>
          ) : null}
          {textBacksDeclared ? (
            <Button label="Пересними фото" onPress={() => onResubmit(item)} loading={busy} />
          ) : null}
          <Pressable
            style={styles.catRow}
            onPress={() => onOpenCategoryPicker?.(item)}
            disabled={busy}
            accessibilityRole="button"
            accessibilityLabel="Выбрать категорию"
          >
            <Text
              style={[
                styles.catRowText,
                !(pickedCategoryName ?? suggestedCategoryName) ? styles.catRowPlaceholder : null,
              ]}
              numberOfLines={1}
            >
              {pickedCategoryName ?? suggestedCategoryName ?? 'Выбрать категорию'}
            </Text>
            <Ionicons name="chevron-forward" size={18} color={color.muted} />
          </Pressable>
          <Button
            label="Сменить категорию и отправить"
            onPress={() => onCommitCategory?.(item)}
            disabled={!(pickedCategoryName ?? suggestedCategoryName)}
            loading={busy}
          />
          {item.resubmits_left === 1 ? (
            <Text style={styles.lastAttempt}>
              Осталась одна попытка — проверь категорию перед отправкой.
            </Text>
          ) : null}
          <Pressable onPress={() => onResubmit(item)} hitSlop={6} disabled={busy}>
            <Text style={styles.ghost}>Или пересними фото</Text>
          </Pressable>
        </View>
      ) : /* B-53: clarify flow — pick the item you're giving, photos stay as they are. */
      ambiguous && !outOfAttempts ? (
        <View style={styles.clarify}>
          <Text style={styles.clarifyLabel}>Какую вещь отдаёшь?</Text>
          <View style={styles.chipRow}>
            {chips.map((label) => {
              const on = !manualOpen && selected === label;
              return (
                <Pressable
                  key={label}
                  onPress={() => {
                    setSelected(label);
                    setManualOpen(false);
                  }}
                  disabled={busy}
                  accessibilityRole="button"
                  accessibilityState={{ selected: on }}
                  style={[styles.clarifyChip, on ? styles.clarifyChipOn : null]}
                >
                  <Text style={on ? styles.clarifyChipTextOn : styles.clarifyChipText}>
                    {label}
                  </Text>
                </Pressable>
              );
            })}
            <Pressable
              onPress={() => {
                setManualOpen(true);
                setSelected(null);
              }}
              disabled={busy}
              accessibilityRole="button"
              style={[styles.clarifyChip, styles.clarifyChipGhost]}
            >
              <Text style={styles.clarifyChipText}>Другая вещь…</Text>
            </Pressable>
          </View>
          {manualOpen ? (
            <TextInput
              style={styles.manualInput}
              value={manualText}
              onChangeText={setManualText}
              placeholder="Например: синяя блузка"
              placeholderTextColor={color.muted}
              maxLength={40}
              autoFocus
              returnKeyType="send"
              onSubmitEditing={() => {
                if (clarifyValue) onClarify(item, clarifyValue);
              }}
            />
          ) : null}
          <Button
            label="Уточнить и отправить"
            onPress={() => {
              if (clarifyValue) onClarify(item, clarifyValue);
            }}
            disabled={!clarifyValue}
            loading={busy}
          />
          <Text style={styles.reassure}>
            Фото переснимать не нужно — мы просто проверим его ещё раз с твоим уточнением.
          </Text>
          {item.resubmits_left === 1 ? (
            <Text style={styles.lastAttempt}>
              Осталась одна попытка — проверь выбор перед отправкой.
            </Text>
          ) : null}
          <Pressable onPress={() => onResubmit(item)} hitSlop={6} disabled={busy}>
            <Text style={styles.ghost}>Или пересними фото</Text>
          </Pressable>
        </View>
      ) : photoUnclear && !outOfAttempts ? (
        /* PR-4 (§4.7): PHOTO_UNCLEAR — конкретные подсказки, что поправить в кадре, + primary
           «Пересними». Не-обвиняющие формулировки; тот же resubmit-флоу (фото пересъёмка). */
        <View style={styles.clarify}>
          {photoHints.map((hint) => (
            <Text key={hint} style={styles.reassure}>
              • {hint}
            </Text>
          ))}
          <Button label="Пересними фото" onPress={() => onResubmit(item)} loading={busy} />
          {item.resubmits_left === 1 ? (
            <Text style={styles.lastAttempt}>
              Осталась одна попытка — проверь кадры перед отправкой.
            </Text>
          ) : null}
        </View>
      ) : item.status === 'REJECTED' && outOfAttempts ? (
        <Text style={styles.pending}>
          Попытки для этой вещи закончились. Загрузи её заново отдельным фото — так проверка
          пройдёт легче.
        </Text>
      ) : item.status === 'REJECTED' ? (
        <Button
          label="Исправить и отправить снова"
          onPress={() => onResubmit(item)}
          loading={busy}
        />
      ) : item.status === 'NEEDS_REVIEW' ? (
        <Pressable onPress={() => onResubmit(item)} hitSlop={6} disabled={busy}>
          <Text style={styles.ghost}>Фото неудачное? Пересними</Text>
        </Pressable>
      ) : null}

      {inDeal ? (
        <Pressable onPress={onOpenDeals} hitSlop={6} style={styles.dealLink}>
          <Text style={styles.dealLinkText} numberOfLines={1}>
            {item.status === 'PENDING_ACCEPTANCE'
              ? 'Кто-то откликнулся · смотреть в «Сделках»'
              : 'Договорились о передаче · смотреть в «Сделках»'}
          </Text>
          <Ionicons name="chevron-forward" size={16} color={color.primaryDeep} />
        </Pressable>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  card: { backgroundColor: color.surface, borderRadius: radius.xl, padding: 14, gap: 12, ...shadow.card },
  dimmed: { opacity: 0.6 },
  head: { flexDirection: 'row', gap: 12 },
  thumb: { width: 72, height: 72, borderRadius: radius.md },
  thumbEmpty: { backgroundColor: color.surfaceSunk },
  headText: { flex: 1, gap: 8, justifyContent: 'center' },
  title: { color: color.ink, fontFamily: font.semibold, fontSize: 16, lineHeight: 21 },
  kebab: { padding: 4, alignSelf: 'flex-start' },
  reveal: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    backgroundColor: color.giveTint,
    borderRadius: radius.md,
    paddingVertical: 12,
    paddingHorizontal: 14,
  },
  revealPlus: { color: color.giveDeep, fontFamily: font.display, fontSize: 26, letterSpacing: -0.5 },
  revealCopy: { flex: 1, color: color.giveDeep, fontFamily: font.medium, fontSize: 13, lineHeight: 18 },
  pending: { color: color.muted, fontFamily: font.regular, fontSize: 14, lineHeight: 20 },
  rejected: { backgroundColor: color.surfaceSunk, borderRadius: radius.md, paddingVertical: 10, paddingHorizontal: 14 },
  reason: { color: color.ink, fontFamily: font.regular, fontSize: 14, lineHeight: 20 },
  ghost: { color: color.primaryDeep, fontFamily: font.medium, fontSize: 14, paddingVertical: 2 },
  dealLink: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  dealLinkText: { flex: 1, color: color.primaryDeep, fontFamily: font.medium, fontSize: 14 },
  // ── B-53 clarify block ──
  clarify: { gap: 10 },
  clarifyLabel: { color: color.ink, fontFamily: font.semibold, fontSize: 15 },
  chipRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  clarifyChip: {
    minHeight: 44, // touch target (mobile-design)
    justifyContent: 'center',
    paddingHorizontal: 14,
    borderRadius: radius.pill,
    backgroundColor: color.surfaceSunk,
    borderWidth: 1,
    borderColor: color.line,
  },
  clarifyChipOn: { backgroundColor: color.primaryDeep, borderColor: color.primaryDeep },
  clarifyChipGhost: { backgroundColor: color.surface },
  clarifyChipText: { color: color.ink, fontFamily: font.medium, fontSize: 14 },
  clarifyChipTextOn: { color: color.white, fontFamily: font.semibold, fontSize: 14 },
  manualInput: {
    backgroundColor: color.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 14,
    paddingVertical: 10,
    fontSize: 15,
    fontFamily: font.regular,
    letterSpacing: 0,
    color: color.ink,
  },
  reassure: { color: color.muted, fontFamily: font.regular, fontSize: 13, lineHeight: 18 },
  lastAttempt: { color: color.accentDeep, fontFamily: font.medium, fontSize: 13, lineHeight: 18 },
  // ── D-51 §6 off-ramp offer (three equal-weight options) ──
  handoff: { gap: 10 },
  handoffTitle: { color: color.ink, fontFamily: font.semibold, fontSize: 15, lineHeight: 20 },
  handoffOption: {
    minHeight: 48, // touch target
    justifyContent: 'center',
    alignItems: 'center',
    paddingHorizontal: 14,
    borderRadius: radius.md,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
  },
  handoffOptionText: { color: color.ink, fontFamily: font.semibold, fontSize: 15 },
  handoffOptionRemove: { color: color.muted, fontFamily: font.medium, fontSize: 15 },
  // D-44 category-mismatch field-row (opens the shared picker).
  catRow: {
    minHeight: 48,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 14,
    borderRadius: radius.md,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
  },
  catRowText: { flex: 1, color: color.ink, fontFamily: font.medium, fontSize: 15 },
  catRowPlaceholder: { color: color.muted, fontFamily: font.regular },
});
