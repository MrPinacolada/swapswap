import { color } from '../theme';
import type { Deal, DealStatus } from '../types/deal';

export type DealRole = 'giver' | 'receiver';

/** Which side of the deal the current user is on (null if neither — shouldn't happen). */
export function dealRole(deal: Deal, userId: number | null): DealRole | null {
  if (userId == null) return null;
  if (deal.giver_id === userId) return 'giver';
  if (deal.receiver_id === userId) return 'receiver';
  return null;
}

/** True when the deal is waiting on THIS user's action (the «Твой ход» signal):
 * giver in AGREED («Я отдала»), receiver in GIVER_CONFIRMED («Я забрала»). */
export function isMyTurn(deal: Deal, userId: number | null): boolean {
  const role = dealRole(deal, userId);
  if (role === 'giver') return deal.status === 'AGREED';
  if (role === 'receiver') return deal.status === 'GIVER_CONFIRMED';
  return false;
}

/** Роль в строке списка — СЛОВОМ, а не только цветом: без подписи чип не читается ни скринридером,
 * ни человеком, ещё не выучившим give/accent-семантику (ux-гейт). Цвета — та же пара, что у
 * statusChip: зелёный = «отдаю» (единственная зелёная семантика в системе, DESIGN.md), роза =
 * «беру». Слова — из словаря продукта («Я отдала» / «Я забрала»), не новые термины.
 *
 * Роль рисуется КОНТУРОМ, а статус — заливкой, и это несущее различие, а не украшение: на залитой
 * пилюле «Отдаю» вставала ровно та же giveTint-плашка, что и у статуса «Передано», — два
 * неотличимых значка друг над другом с разным смыслом (видно на завершённых сделках отдающего,
 * самой частой строке истории). Форма разводит «кто я в этой сделке» и «что с ней происходит».
 * Бонусом контурный вариант держит текст на `surface`, а не на тинте: 7.0:1 против 5.9:1. */
export function roleChip(role: DealRole): { label: string; fg: string; border: string } {
  return role === 'giver'
    ? { label: 'Отдаю', fg: color.giveDeep, border: `${color.giveDeep}66` }
    : { label: 'Забираю', fg: color.accentDeep, border: `${color.accentDeep}66` };
}

/** Chat is writable while the deal is live; terminal deals are read-only history (D-25). */
export function isChatWritable(status: DealStatus): boolean {
  return status === 'AGREED' || status === 'GIVER_CONFIRMED' || status === 'DISPUTED';
}

/** Отдаёт ли сервер профиль второй стороны в этом статусе (D-40).
 *
 * Зеркало `deal_service._PARTNER_VISIBLE_STATUSES`: `GET /deals/{id}/partner` отвечает 404 в
 * REQUESTED (заявка ещё не принята — знакомить стороны рано) и в CANCELLED, и это не сбой, а
 * контракт. Клиент спрашивал ручку всегда, поэтому каждое открытие отменённой сделки стоило
 * лишнего круга по сети и оставляло 404 в проде (14 штук за 31.08–03.09) — а на настоящую
 * поломку в этом логе после такого фона уже не посмотришь.
 *
 * Строкой-источником правды остаётся бэк: при расширении набора там правится и это. */
export function dealExposesPartner(status: DealStatus): boolean {
  return (
    status === 'AGREED' ||
    status === 'GIVER_CONFIRMED' ||
    status === 'DISPUTED' ||
    status === 'COMPLETED'
  );
}

/** Can THIS user cancel now (T4a/T4b)? Any side in AGREED; receiver-only in GIVER_CONFIRMED
 * (the giver can't cancel after «Я отдала» — sequencing). */
export function canCancel(deal: Deal, role: DealRole): boolean {
  if (deal.status === 'AGREED') return true;
  if (deal.status === 'GIVER_CONFIRMED') return role === 'receiver';
  return false;
}

/** Neutral cancel-shim copy (D-14: «показатель надёжности», never «штраф»). The receiver in
 * GIVER_CONFIRMED gets a hint to open a dispute instead if the item never arrived.
 *
 * Тексты до встречи переписаны (owner 2026-08-03). Раньше здесь всем подряд стояло «Это повлияет
 * на твой показатель надёжности» — приложение само отговаривало человека честно нажать
 * «Отменить». А промолчать было ДЕШЕВЛЕ: вещь просто висела вне ленты трое суток, то есть
 * физически не могла попасть в 72-часовую метрику. Продукт платил тому, кто ведёт себя хуже.
 *
 * Формулировка «если такое случается редко» — не смягчение, а правда: на бэке действует квота
 * честных отмен, сверх неё считается как раньше. Порог СОЗНАТЕЛЬНО не назван числом и не привязан
 * к стадии: назвать его — значит научить отменять ровно за минуту до дедлайна.
 *
 * Ветки разведены по ролям: 72-часовой таймаут бьёт только по получательнице, поэтому обещать
 * хозяйке те же последствия за молчание было бы враньём. */
export function cancelCopy(deal: Deal, role: DealRole): { title: string; body: string } {
  if (deal.status === 'GIVER_CONFIRMED' && role === 'receiver') {
    // Тут мягкость была бы ложью: после «Я отдала» отмена считается всегда и штраф остаётся.
    return {
      title: 'Отменить получение?',
      body: 'Передачу уже подтвердили с той стороны. Если вещь не дошла или с ней что-то не так — открой спор, его разбирает человек. Отмена сейчас закроет сделку и отразится на твоём показателе надёжности.',
    };
  }
  const returns =
    role === 'giver'
      ? 'Вещь вернётся в ленту, а баллы — получателю.'
      : 'Баллы вернутся тебе, а вещь — обратно в ленту.';
  return {
    title: 'Отменить сделку?',
    body: `${returns} Планы меняются, это бывает — если такое случается редко, на твоём показателе надёжности это почти не скажется. Если можешь, напиши пару слов в чат: так честнее.`,
  };
}

// Accept window for a «Хочу забрать» request — mirrors backend `deal_request_timeout_hours` (D-39).
// Past it, the expiry worker cancels the request and returns the item to the feed (T1c).
export const DEAL_REQUEST_TIMEOUT_HOURS = 6;

/** Short urgency label for the accept window, off the deal's `created_at`:
 * «осталось ~4 ч» · «меньше часа» · «время истекло». Drives the badge-less, push-less reminder
 * the ux-gate asked for (D-39) — visible in the DealRow «Хотят забрать» row and the accept-card. */
export function requestCountdownLabel(createdAt: string): string {
  const ms = new Date(createdAt).getTime() + DEAL_REQUEST_TIMEOUT_HOURS * 3_600_000 - Date.now();
  if (ms <= 0) return 'время истекло';
  if (ms < 3_600_000) return 'меньше часа';
  return `осталось ~${Math.ceil(ms / 3_600_000)} ч`;
}

const AUTO_SETTLE_HOURS = 72; // T6 window (D-20)

/** Hours until the giver-favour auto-settle (T6), or null if not applicable / already past. */
export function autoSettleHoursLeft(giverConfirmedAt: string | null): number | null {
  if (!giverConfirmedAt) return null;
  const deadline = new Date(giverConfirmedAt).getTime() + AUTO_SETTLE_HOURS * 3_600_000;
  const ms = deadline - Date.now();
  return ms <= 0 ? 0 : Math.ceil(ms / 3_600_000);
}

/** Short neutral status label for a deal card (receiver/giver-agnostic). */
export function dealStatusLabel(status: DealStatus): string {
  switch (status) {
    case 'AGREED':
      return 'Договорились';
    case 'GIVER_CONFIRMED':
      return 'Ждём получателя';
    case 'DISPUTED':
      // Владелец 2026-08-03: «непонятно, что именно на рассмотрении». Голое «На рассмотрении» не
      // называло событие и вдобавок совпадало с ярлыком вещи на нейромодерации (FavoriteCard) —
      // одна фраза про две разные вещи. Слово «спор» — то самое, которым флоу зовётся везде
      // ещё («Открыть спор», «Спор на рассмотрении у модератора»); ЖАЛОБА в продукте значит
      // другое (репорт на пользователя/сообщение, D-63), путать их нельзя.
      return 'Открыт спор';
    case 'COMPLETED':
      return 'Передано';
    case 'CANCELLED':
      return 'Отменена';
    default:
      return 'Запрос';
  }
}

/** B-37: colour convention for a deal-status chip (shared by DealRow's terminal rows + the DealChat
 * header, so the two never drift). COMPLETED/GIVER_CONFIRMED = give-green «отдано» (the only green
 * semantic in the system, DESIGN.md); CANCELLED = muted neutral; DISPUTED = neutral-ink. */
export function statusChip(status: DealStatus): { bg: string; fg: string } {
  switch (status) {
    case 'GIVER_CONFIRMED':
    case 'COMPLETED':
      return { bg: color.giveTint, fg: color.giveDeep };
    case 'DISPUTED':
      return { bg: color.surfaceSunk, fg: color.ink };
    case 'CANCELLED':
      return { bg: color.surfaceSunk, fg: color.muted };
    default:
      return { bg: color.accentTint, fg: color.accentDeep };
  }
}

/** B-37: terminal deals (COMPLETED / CANCELLED) sink below the active ones in «Сделки». */
export function isTerminalDeal(status: DealStatus): boolean {
  return status === 'COMPLETED' || status === 'CANCELLED';
}
